package main

import (
	"io"
	"log/slog"
	"net/http"
	"runtime/debug"
	"strconv"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/prometheus/client_golang/prometheus"
)

var (
	httpRequests = prometheus.NewCounterVec(
		prometheus.CounterOpts{Name: "http_requests_total", Help: "HTTP requests served."},
		[]string{"method", "route", "status"})
	httpDuration = prometheus.NewHistogramVec(
		prometheus.HistogramOpts{Name: "http_request_duration_seconds", Help: "HTTP request duration."},
		[]string{"method", "route"})
)

func init() { prometheus.MustRegister(httpRequests, httpDuration) }

// observe writes one access log line and the metrics for each request. It uses
// the route template, never the raw path or query, which keeps the label set
// small and tokens out of the logs.
func observe() gin.HandlerFunc {
	return func(g *gin.Context) {
		start := time.Now()
		g.Next()
		elapsed := time.Since(start)

		route := g.FullPath()
		if route == "" {
			route = "unmatched"
		}
		method := g.Request.Method
		switch method {
		case http.MethodGet, http.MethodHead, http.MethodPost, http.MethodPut,
			http.MethodPatch, http.MethodDelete, http.MethodOptions:
		default:
			method = "other"
		}
		status := g.Writer.Status()
		httpRequests.WithLabelValues(method, route, strconv.Itoa(status)).Inc()
		httpDuration.WithLabelValues(method, route).Observe(elapsed.Seconds())
		slog.Info("request",
			"request_id", g.GetHeader("X-Amzn-Trace-Id"),
			"method", method,
			"route", route,
			"status", status,
			"duration_ms", float64(elapsed.Microseconds())/1000)
	}
}

// recovery turns a panic into a 500 and a JSON log line without request data.
func recovery() gin.HandlerFunc {
	return gin.CustomRecoveryWithWriter(io.Discard, func(g *gin.Context, err any) {
		slog.Error("panic", "error", err, "stack", string(debug.Stack()))
		g.AbortWithStatus(http.StatusInternalServerError)
	})
}
