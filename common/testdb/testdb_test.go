package testdb

import (
	"os"
	"testing"

	"github.com/gothinkster/golang-gin-realworld-example-app/common"
	"github.com/stretchr/testify/assert"
)

func TestInitAndFree(t *testing.T) {
	asserts := assert.New(t)
	// A nested path also covers directory creation and the env override.
	path := t.TempDir() + "/nested/test.db"
	t.Setenv("TEST_DB_PATH", path)
	asserts.Equal(path, Path())

	db := Init()
	sqlDB, err := db.DB()
	asserts.NoError(err)
	asserts.NoError(sqlDB.Ping())
	asserts.Same(db, common.GetDB())
	_, err = os.Stat(path)
	asserts.NoError(err)

	asserts.NoError(Free(db))
	_, err = os.Stat(path)
	asserts.True(os.IsNotExist(err))
}
