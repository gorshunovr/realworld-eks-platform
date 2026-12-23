package main

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"os"
	"sync/atomic"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/gothinkster/golang-gin-realworld-example-app/articles"
	"github.com/gothinkster/golang-gin-realworld-example-app/cache"
	"github.com/gothinkster/golang-gin-realworld-example-app/common"
	"github.com/gothinkster/golang-gin-realworld-example-app/users"
	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/collectors"
	"github.com/prometheus/client_golang/prometheus/promhttp"
)

const (
	// After SIGTERM /readyz fails for shutdownDelay while requests are still
	// served, so load balancers stop sending new ones. Together with
	// shutdownTimeout this stays under Kubernetes' 30s grace period.
	shutdownDelay   = 10 * time.Second
	shutdownTimeout = 15 * time.Second
	maxBodyBytes    = 1 << 20
)

// newRouter builds the public API. ping reports whether the database is
// reachable.
func newRouter(c *cache.Cache, ping func(context.Context) error, draining *atomic.Bool) *gin.Engine {
	r := gin.New()
	// Disable automatic redirect for trailing slashes
	// This prevents POST body from being lost during redirects
	r.RedirectTrailingSlash = false

	// Probes come first, so they are neither logged nor counted.
	r.GET("/healthz", func(g *gin.Context) { g.JSON(http.StatusOK, gin.H{"status": "ok"}) })
	r.GET("/readyz", func(g *gin.Context) {
		ctx, cancel := context.WithTimeout(g.Request.Context(), 2*time.Second)
		defer cancel()
		if draining.Load() || ping(ctx) != nil {
			g.JSON(http.StatusServiceUnavailable, gin.H{"status": "unavailable"})
			return
		}
		g.JSON(http.StatusOK, gin.H{"status": "ok"})
	})

	r.Use(observe(), recovery(), func(g *gin.Context) {
		g.Request.Body = http.MaxBytesReader(g.Writer, g.Request.Body, maxBodyBytes)
	})

	v1 := r.Group("/api")
	users.UsersRegister(v1.Group("/users"))
	v1.Use(users.AuthMiddleware(false))
	articles.ArticlesAnonymousRegister(v1.Group("/articles", c.Middleware()))
	articles.TagsAnonymousRegister(v1.Group("/tags", c.Middleware()))
	users.ProfileRetrieveRegister(v1.Group("/profiles"))

	v1.Use(users.AuthMiddleware(true))
	users.UserRegister(v1.Group("/user"))
	users.ProfileRegister(v1.Group("/profiles"))

	articles.ArticlesRegister(v1.Group("/articles"))

	r.GET("/api/version", func(g *gin.Context) { g.JSON(http.StatusOK, gin.H{"version": version}) })
	r.GET("/api/ping/", func(g *gin.Context) { g.JSON(http.StatusOK, gin.H{"message": "pong"}) })
	return r
}

func envOr(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return fallback
}

func newServer(port string, handler http.Handler) *http.Server {
	return &http.Server{
		Addr:              ":" + port,
		Handler:           handler,
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       15 * time.Second,
		WriteTimeout:      30 * time.Second,
		// Longer than the ALB's 60s idle timeout, so the ALB closes first.
		IdleTimeout: 75 * time.Second,
	}
}

func serve(ctx context.Context) error {
	common.JWTSecret = os.Getenv("JWT_SECRET")
	if common.JWTSecret == "" {
		return errors.New("JWT_SECRET is not set")
	}
	// DRILL: the deployment does not have this setting, on purpose. See the pull request.
	if os.Getenv("PUBLIC_URL") == "" {
		return errors.New("PUBLIC_URL is not set")
	}
	if os.Getenv(gin.EnvGinMode) == "" {
		gin.SetMode(gin.ReleaseMode)
	}

	connectCtx, cancel := context.WithTimeout(ctx, time.Minute)
	defer cancel()
	db, err := common.Init(connectCtx)
	if err != nil {
		return err
	}
	sqlDB, err := db.DB()
	if err != nil {
		return err
	}
	defer sqlDB.Close()
	prometheus.MustRegister(collectors.NewDBStatsCollector(sqlDB, os.Getenv("DB_NAME")))

	c := cache.New(os.Getenv("VALKEY_ADDR"), os.Getenv("VALKEY_PASSWORD"), os.Getenv("VALKEY_TLS") == "true")
	if err := c.InvalidateOnWrite(db); err != nil {
		return err
	}

	var draining atomic.Bool
	api := newServer(envOr("PORT", "8080"), newRouter(c, sqlDB.PingContext, &draining))
	mux := http.NewServeMux()
	mux.Handle("GET /metrics", promhttp.Handler())
	metrics := newServer(envOr("METRICS_PORT", "9090"), mux)

	failed := make(chan error, 2)
	for _, s := range []*http.Server{api, metrics} {
		go func() {
			if err := s.ListenAndServe(); !errors.Is(err, http.ErrServerClosed) {
				failed <- fmt.Errorf("listen on %s: %w", s.Addr, err)
			}
		}()
	}
	slog.Info("serving", "addr", api.Addr, "metrics_addr", metrics.Addr)

	select {
	case err := <-failed:
		return err
	case <-ctx.Done():
	}

	slog.Info("shutting down")
	draining.Store(true)
	time.Sleep(shutdownDelay)
	shutdownCtx, cancelShutdown := context.WithTimeout(context.Background(), shutdownTimeout)
	defer cancelShutdown()
	return errors.Join(api.Shutdown(shutdownCtx), metrics.Shutdown(shutdownCtx))
}
