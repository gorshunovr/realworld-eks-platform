package common

import (
	"context"
	"testing"
	"time"

	"github.com/stretchr/testify/assert"
)

func setDBEnv(t *testing.T) {
	for k, v := range map[string]string{
		"DB_HOST": "127.0.0.1", "DB_PORT": "1", "DB_NAME": "app",
		"DB_USER": "u", "DB_PASSWORD": "p@ss:/?# word", "DB_SSLMODE": "",
	} {
		t.Setenv(k, v)
	}
}

func TestDSN(t *testing.T) {
	asserts := assert.New(t)
	setDBEnv(t)

	dsn, err := DSN()
	asserts.NoError(err)
	asserts.Equal("postgres://u:p%40ss%3A%2F%3F%23%20word@127.0.0.1:1/app?connect_timeout=5&sslmode=require", dsn)

	t.Setenv("DB_HOST", "")
	_, err = DSN()
	asserts.ErrorContains(err, "DB_HOST")
}

func TestInitGivesUpWithContext(t *testing.T) {
	setDBEnv(t)
	ctx, cancel := context.WithTimeout(context.Background(), 100*time.Millisecond)
	defer cancel()

	_, err := Init(ctx)
	assert.ErrorContains(t, err, "connect to database")
}
