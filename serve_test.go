package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"

	"github.com/gin-gonic/gin"
	"github.com/stretchr/testify/assert"
)

func get(r http.Handler, target string) int {
	req := httptest.NewRequest(http.MethodGet, target, nil)
	req.Header.Set("X-Amzn-Trace-Id", "Root=1-abc")
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	return w.Code
}

func TestProbes(t *testing.T) {
	asserts := assert.New(t)
	gin.SetMode(gin.TestMode)
	var dbErr error
	var draining atomic.Bool
	r := newRouter(nil, func(context.Context) error { return dbErr }, &draining)

	asserts.Equal(http.StatusOK, get(r, "/healthz"))
	asserts.Equal(http.StatusOK, get(r, "/readyz"))
	dbErr = errors.New("down")
	asserts.Equal(http.StatusServiceUnavailable, get(r, "/readyz"))
	dbErr = nil
	draining.Store(true)
	asserts.Equal(http.StatusServiceUnavailable, get(r, "/readyz"))
	asserts.Equal(http.StatusOK, get(r, "/healthz"))
}

func TestAccessLogHasRouteTemplateAndNoQuery(t *testing.T) {
	asserts := assert.New(t)
	gin.SetMode(gin.TestMode)
	var out bytes.Buffer
	defer slog.SetDefault(slog.Default())
	slog.SetDefault(slog.New(slog.NewJSONHandler(&out, nil)))
	var draining atomic.Bool
	r := newRouter(nil, nil, &draining)

	asserts.Equal(http.StatusOK, get(r, "/api/ping/?access_token=secret"))
	asserts.NotContains(out.String(), "secret")
	var line map[string]any
	asserts.NoError(json.Unmarshal(out.Bytes(), &line))
	asserts.Equal("/api/ping/", line["route"])
	asserts.Equal("Root=1-abc", line["request_id"])
	asserts.Equal(float64(http.StatusOK), line["status"])
	for _, key := range []string{"time", "level", "msg", "duration_ms"} {
		asserts.Contains(line, key)
	}
}

func TestVersion(t *testing.T) {
	gin.SetMode(gin.TestMode)
	var draining atomic.Bool
	w := httptest.NewRecorder()
	newRouter(nil, nil, &draining).ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/api/version", nil))
	assert.JSONEq(t, `{"version":"dev"}`, w.Body.String())
}

func TestRunRejectsBadUsageAndMissingSettings(t *testing.T) {
	asserts := assert.New(t)
	asserts.Error(run(context.Background(), nil))
	asserts.Error(run(context.Background(), []string{"nope"}))
	t.Setenv("JWT_SECRET", "")
	asserts.ErrorContains(run(context.Background(), []string{"serve"}), "JWT_SECRET")
	t.Setenv("APP_DB_USER", "")
	asserts.ErrorContains(run(context.Background(), []string{"migrate"}), "APP_DB_USER")
}
