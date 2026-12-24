package main

import (
	"context"
	"testing"

	"github.com/gin-gonic/gin"
	"github.com/stretchr/testify/assert"
)

// PUBLIC_URL is not one of the settings in agents/CONTRACT.md, so the
// deployment does not pass it and serve must start without it.
func TestServeDoesNotRequirePublicURL(t *testing.T) {
	t.Setenv("JWT_SECRET", "test-secret")
	t.Setenv("PUBLIC_URL", "")
	t.Setenv(gin.EnvGinMode, gin.TestMode)
	// Without a database host serve stops right after its own checks.
	t.Setenv("DB_HOST", "")

	assert.ErrorContains(t, serve(context.Background()), "DB_HOST")
}
