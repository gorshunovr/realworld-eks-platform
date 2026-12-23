package common

import (
	"context"
	"fmt"
	"log/slog"
	"net"
	"net/url"
	"os"
	"time"

	"gorm.io/driver/postgres"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

type Database struct {
	*gorm.DB
}

var DB *gorm.DB

// Pool limits are per process. Keep replicas * maxOpenConns below the server's
// max_connections.
const (
	maxOpenConns    = 10
	maxIdleConns    = 5
	connMaxLifetime = 30 * time.Minute
	connMaxIdleTime = 5 * time.Minute
)

func envOr(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return fallback
}

// DSN builds the PostgreSQL connection URL from the DB_* settings.
func DSN() (string, error) {
	for _, key := range []string{"DB_HOST", "DB_NAME", "DB_USER", "DB_PASSWORD"} {
		if os.Getenv(key) == "" {
			return "", fmt.Errorf("%s is not set", key)
		}
	}
	u := url.URL{
		Scheme: "postgres",
		User:   url.UserPassword(os.Getenv("DB_USER"), os.Getenv("DB_PASSWORD")),
		Host:   net.JoinHostPort(os.Getenv("DB_HOST"), envOr("DB_PORT", "5432")),
		Path:   "/" + os.Getenv("DB_NAME"),
		RawQuery: url.Values{
			"sslmode":         {envOr("DB_SSLMODE", "require")},
			"connect_timeout": {"5"},
		}.Encode(),
	}
	return u.String(), nil
}

type slogWriter struct{}

func (slogWriter) Printf(format string, args ...interface{}) {
	slog.Warn("database", "detail", fmt.Sprintf(format, args...))
}

// gormConfig is shared with nothing secret in mind: queries are logged without
// their parameter values.
func gormConfig() *gorm.Config {
	return &gorm.Config{
		// Map driver-specific errors (e.g. unique violations) onto gorm's
		// portable sentinels like gorm.ErrDuplicatedKey.
		TranslateError: true,
		// PostgreSQL stores microseconds; match it so that a create response
		// and a later read show the same timestamps.
		NowFunc: func() time.Time { return time.Now().Truncate(time.Microsecond) },
		Logger: logger.New(slogWriter{}, logger.Config{
			SlowThreshold:             time.Second,
			LogLevel:                  logger.Warn,
			IgnoreRecordNotFoundError: true,
			ParameterizedQueries:      true,
		}),
	}
}

// Init opens the database, retrying until ctx is done, and saves the reference.
func Init(ctx context.Context) (*gorm.DB, error) {
	dsn, err := DSN()
	if err != nil {
		return nil, err
	}
	for wait := time.Second; ; wait = min(2*wait, 10*time.Second) {
		// gorm.Open pings, so success means the server is reachable.
		db, err := gorm.Open(postgres.Open(dsn), gormConfig())
		if err == nil {
			sqlDB, err := db.DB()
			if err != nil {
				return nil, err
			}
			sqlDB.SetMaxOpenConns(maxOpenConns)
			sqlDB.SetMaxIdleConns(maxIdleConns)
			sqlDB.SetConnMaxLifetime(connMaxLifetime)
			sqlDB.SetConnMaxIdleTime(connMaxIdleTime)
			DB = db
			return DB, nil
		}
		slog.Warn("database not ready, retrying", "error", err.Error())
		select {
		case <-ctx.Done():
			return nil, fmt.Errorf("connect to database: %w", err)
		case <-time.After(wait):
		}
	}
}

// Using this function to get a connection, you can create your connection pool here.
func GetDB() *gorm.DB {
	return DB
}
