// Package cache is a read-through cache for anonymous GET responses, kept in
// Valkey. It is best effort: every error or timeout falls through to the
// database.
//
// Invalidation: keys contain a generation number that is incremented after
// every database write, so older entries are never read again and simply
// expire.
package cache

import (
	"bytes"
	"context"
	"crypto/sha256"
	"crypto/tls"
	"encoding/hex"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/prometheus/client_golang/prometheus"
	"github.com/redis/go-redis/v9"
	"github.com/redis/go-redis/v9/maintnotifications"
	"gorm.io/gorm"
)

const (
	ttl       = 30 * time.Second
	opTimeout = 100 * time.Millisecond
	genKey    = "rw:generation"
)

var requests = prometheus.NewCounterVec(
	prometheus.CounterOpts{Name: "cache_requests_total", Help: "Cache lookups by result."},
	[]string{"result"})

// go-redis logs connection failures in plain text unless told otherwise.
type logger struct{}

func (logger) Printf(_ context.Context, format string, v ...any) {
	slog.Warn("valkey", "detail", fmt.Sprintf(format, v...))
}

func init() {
	prometheus.MustRegister(requests)
	redis.SetLogger(logger{})
}

// Cache is disabled when nil.
type Cache struct{ rdb *redis.Client }

// New returns nil, a disabled cache, when addr is empty. It does not connect.
func New(addr, password string, useTLS bool) *Cache {
	if addr == "" {
		return nil
	}
	opts := &redis.Options{
		Addr:                  addr,
		Password:              password,
		DialTimeout:           opTimeout,
		ReadTimeout:           opTimeout,
		WriteTimeout:          opTimeout,
		PoolTimeout:           opTimeout,
		ContextTimeoutEnabled: true,
		MaxRetries:            -1,
		DialerRetries:         1,
		// A managed-Redis feature that Valkey does not have.
		MaintNotificationsConfig: &maintnotifications.Config{Mode: maintnotifications.ModeDisabled},
	}
	if useTLS {
		opts.TLSConfig = &tls.Config{MinVersion: tls.VersionTLS12}
	}
	return &Cache{rdb: redis.NewClient(opts)}
}

// Invalidate drops all cached responses.
func (c *Cache) Invalidate() {
	ctx, cancel := context.WithTimeout(context.Background(), opTimeout)
	defer cancel()
	// On failure entries live at most ttl.
	_ = c.rdb.Incr(ctx, genKey).Err()
}

// InvalidateOnWrite calls Invalidate after every committed write. It runs
// before the handler sends its response, so a client reads its own writes.
func (c *Cache) InvalidateOnWrite(db *gorm.DB) error {
	if c == nil {
		return nil
	}
	hook := func(tx *gorm.DB) {
		if tx.Error == nil && tx.RowsAffected > 0 {
			c.Invalidate()
		}
	}
	const after = "gorm:commit_or_rollback_transaction"
	return errors.Join(
		db.Callback().Create().After(after).Register("cache:create", hook),
		db.Callback().Update().After(after).Register("cache:update", hook),
		db.Callback().Delete().After(after).Register("cache:delete", hook),
	)
}

// key reads the generation before the handler queries the database: a write
// that lands in between bumps it, so the stale result is never served.
func (c *Cache) key(ctx context.Context, u *url.URL) (string, error) {
	gen, err := c.rdb.Get(ctx, genKey).Result()
	if err != nil && !errors.Is(err, redis.Nil) {
		return "", err
	}
	// Only parameters that change the response, so others cannot bust the cache.
	query, params := u.Query(), url.Values{}
	for _, name := range []string{"tag", "author", "favorited", "limit", "offset"} {
		if v := query.Get(name); v != "" {
			params.Set(name, v)
		}
	}
	sum := sha256.Sum256([]byte(u.Path + "?" + params.Encode()))
	return "rw:" + gen + ":" + hex.EncodeToString(sum[:]), nil
}

type recorder struct {
	gin.ResponseWriter
	body bytes.Buffer
}

func (r *recorder) Write(b []byte) (int, error) {
	r.body.Write(b)
	return r.ResponseWriter.Write(b)
}

func (r *recorder) WriteString(s string) (int, error) {
	r.body.WriteString(s)
	return r.ResponseWriter.WriteString(s)
}

// Middleware serves anonymous GET requests from the cache. It must run after
// the auth middleware, which sets my_user_id. Comments are not cached.
func (c *Cache) Middleware() gin.HandlerFunc {
	return func(g *gin.Context) {
		if c == nil || g.Request.Method != http.MethodGet || g.GetUint("my_user_id") != 0 ||
			strings.HasSuffix(g.FullPath(), "/comments") {
			return
		}
		ctx, cancel := context.WithTimeout(g.Request.Context(), opTimeout)
		key, err := c.key(ctx, g.Request.URL)
		var cached []byte
		if err == nil {
			cached, err = c.rdb.Get(ctx, key).Bytes()
		}
		cancel()
		switch {
		case err == nil:
			requests.WithLabelValues("hit").Inc()
			g.Data(http.StatusOK, "application/json; charset=utf-8", cached)
			g.Abort()
			return
		case errors.Is(err, redis.Nil):
			requests.WithLabelValues("miss").Inc()
		default:
			requests.WithLabelValues("error").Inc()
			return
		}

		rec := &recorder{ResponseWriter: g.Writer}
		g.Writer = rec
		g.Next()
		g.Writer = rec.ResponseWriter
		if rec.Status() == http.StatusOK {
			ctx, cancel := context.WithTimeout(context.Background(), opTimeout)
			defer cancel()
			_ = c.rdb.Set(ctx, key, rec.body.Bytes(), ttl).Err()
		}
	}
}
