package main

import (
	"context"
	"crypto/hmac"
	"crypto/pbkdf2"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"errors"
	"fmt"
	"log/slog"
	"os"
	"time"

	"github.com/gothinkster/golang-gin-realworld-example-app/articles"
	"github.com/gothinkster/golang-gin-realworld-example-app/common"
	"github.com/gothinkster/golang-gin-realworld-example-app/users"
	"gorm.io/gorm"
)

// Any constant works; it only has to be the same for every migrate run.
const migrationLock = 726_774_001

// migrate connects as the master user, updates the schema and creates the
// application's role with access to the data only. It is idempotent, and it
// does not need superuser rights (RDS does not give them).
func migrate(ctx context.Context) error {
	appUser, appPassword := os.Getenv("APP_DB_USER"), os.Getenv("APP_DB_PASSWORD")
	if appUser == "" || appPassword == "" {
		return errors.New("APP_DB_USER and APP_DB_PASSWORD must be set")
	}
	if appUser == os.Getenv("DB_USER") {
		return errors.New("APP_DB_USER must differ from DB_USER")
	}

	ctx, cancel := context.WithTimeout(ctx, 5*time.Minute)
	defer cancel()
	db, err := common.Init(ctx)
	if err != nil {
		return err
	}

	// The advisory lock belongs to a session, so everything runs on one
	// connection. It is released when the process closes the connection.
	err = db.WithContext(ctx).Connection(func(conn *gorm.DB) error {
		if err := conn.Exec("SELECT pg_advisory_lock(?)", migrationLock).Error; err != nil {
			return fmt.Errorf("lock: %w", err)
		}
		defer conn.Exec("SELECT pg_advisory_unlock(?)", migrationLock)

		if err := conn.AutoMigrate(
			&users.UserModel{}, &users.FollowModel{},
			&articles.ArticleUserModel{}, &articles.ArticleModel{}, &articles.TagModel{},
			&articles.FavoriteModel{}, &articles.CommentModel{},
		); err != nil {
			return fmt.Errorf("schema: %w", err)
		}
		return grantAppRole(conn, appUser, appPassword, os.Getenv("DB_NAME"))
	})
	if err != nil {
		return err
	}
	slog.Info("migration complete")
	return nil
}

// grantAppRole lets PostgreSQL's format() do the quoting: %I for identifiers,
// %L for literals. DDL cannot take bind parameters.
func grantAppRole(db *gorm.DB, user, password, database string) error {
	execFormat := func(format string, args ...any) error {
		placeholders := ""
		for range args {
			placeholders += ", ?::text"
		}
		var statement string
		if err := db.Raw("SELECT format(?"+placeholders+")", append([]any{format}, args...)...).Scan(&statement).Error; err != nil {
			return err
		}
		return db.Exec(statement).Error
	}

	var exists bool
	if err := db.Raw("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = ?)", user).Scan(&exists).Error; err != nil {
		return fmt.Errorf("look up role: %w", err)
	}
	verb := "CREATE"
	if exists {
		verb = "ALTER"
	}
	verifier, err := scramVerifier(password)
	if err != nil {
		return fmt.Errorf("hash password: %w", err)
	}
	if err := execFormat(verb+" ROLE %I WITH LOGIN PASSWORD %L", user, verifier); err != nil {
		return fmt.Errorf("%s role: %w", verb, err)
	}

	for _, grant := range []struct {
		format string
		args   []any
	}{
		{"GRANT CONNECT ON DATABASE %I TO %I", []any{database, user}},
		{"GRANT USAGE ON SCHEMA public TO %I", []any{user}},
		{"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO %I", []any{user}},
		{"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO %I", []any{user}},
		{"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO %I", []any{user}},
		{"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO %I", []any{user}},
	} {
		if err := execFormat(grant.format, grant.args...); err != nil {
			return fmt.Errorf("grant: %w", err)
		}
	}
	return nil
}

// scramVerifier hashes the password the way PostgreSQL stores it (RFC 5803).
// The statement that sets it can end up in a log; the password must not.
func scramVerifier(password string) (string, error) {
	const iterations = 4096
	salt := make([]byte, 16)
	if _, err := rand.Read(salt); err != nil {
		return "", err
	}
	salted, err := pbkdf2.Key(sha256.New, password, salt, iterations, sha256.Size)
	if err != nil {
		return "", err
	}
	sign := func(message string) []byte {
		mac := hmac.New(sha256.New, salted)
		mac.Write([]byte(message))
		return mac.Sum(nil)
	}
	storedKey := sha256.Sum256(sign("Client Key"))
	b64 := base64.StdEncoding.EncodeToString
	return fmt.Sprintf("SCRAM-SHA-256$%d:%s$%s:%s", iterations, b64(salt), b64(storedKey[:]), b64(sign("Server Key"))), nil
}
