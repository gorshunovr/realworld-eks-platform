// Package testdb provides the SQLite database used by unit tests. Only test
// files import it, so SQLite is not part of the released binary.
package testdb

import (
	"fmt"
	"os"
	"path/filepath"

	"github.com/gothinkster/golang-gin-realworld-example-app/common"
	"gorm.io/driver/sqlite"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

// Path returns the test database path from environment or default.
func Path() string {
	if p := os.Getenv("TEST_DB_PATH"); p != "" {
		return p
	}
	return "./data/gorm_test.db"
}

// Init creates a temporary database and makes it the one common.GetDB returns.
func Init() *gorm.DB {
	path := Path()
	if err := os.MkdirAll(filepath.Dir(path), 0750); err != nil {
		fmt.Println("db err: (testdb.Init - create dir) ", err)
	}
	db, err := gorm.Open(sqlite.Open(path), &gorm.Config{
		Logger:         logger.Default.LogMode(logger.Info),
		TranslateError: true,
	})
	if err != nil {
		fmt.Println("db err: (testdb.Init) ", err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		fmt.Println("db err: (testdb.Init - get sql.DB) ", err)
	} else {
		sqlDB.SetMaxIdleConns(3)
	}
	common.DB = db
	return db
}

// Free closes and deletes the database.
func Free(db *gorm.DB) error {
	sqlDB, err := db.DB()
	if err != nil {
		return err
	}
	if err := sqlDB.Close(); err != nil {
		return err
	}
	return os.Remove(Path())
}
