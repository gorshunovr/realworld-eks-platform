package cache

import (
	"fmt"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/alicebob/miniredis/v2"
	"github.com/gin-gonic/gin"
	"github.com/stretchr/testify/assert"
	"gorm.io/driver/sqlite"
	"gorm.io/gorm"
)

type row struct {
	ID   uint
	Name string
}

func setup(t *testing.T, c *Cache) (func(target string) string, *int) {
	gin.SetMode(gin.TestMode)
	calls := new(int)
	r := gin.New()
	g := r.Group("/x", func(g *gin.Context) {
		if g.GetHeader("Authorization") != "" {
			g.Set("my_user_id", uint(1))
		}
	}, c.Middleware())
	handler := func(g *gin.Context) {
		*calls++
		g.JSON(http.StatusOK, gin.H{"n": *calls})
	}
	g.GET("", handler)
	g.GET("/:slug/comments", handler)
	return func(target string) string {
		req := httptest.NewRequest(http.MethodGet, target, nil)
		if target == "/x?auth" {
			req.Header.Set("Authorization", "Token t")
		}
		w := httptest.NewRecorder()
		r.ServeHTTP(w, req)
		assert.Equal(t, http.StatusOK, w.Code)
		return w.Body.String()
	}, calls
}

func TestReadThroughAndInvalidation(t *testing.T) {
	asserts := assert.New(t)
	c := New(miniredis.RunT(t).Addr(), "", false)
	get, calls := setup(t, c)

	asserts.Equal(`{"n":1}`, get("/x?tag=a"))
	asserts.Equal(`{"n":1}`, get("/x?tag=a&junk=1"), "unknown parameters share the entry")
	asserts.Equal(`{"n":2}`, get("/x?tag=b"))
	get("/x?auth")
	get("/x?auth")
	get("/x/s/comments")
	get("/x/s/comments")
	asserts.Equal(6, *calls, "signed-in and comment requests are not cached")

	db, err := gorm.Open(sqlite.Open(fmt.Sprintf("%s/c.db", t.TempDir())), &gorm.Config{})
	asserts.NoError(err)
	asserts.NoError(db.AutoMigrate(&row{}))
	asserts.NoError(c.InvalidateOnWrite(db))
	r := row{Name: "a"}
	for _, write := range []func() error{
		func() error { return db.Create(&r).Error },
		func() error { return db.Model(&r).Update("name", "b").Error },
		func() error { return db.Delete(&r).Error },
	} {
		before := get("/x?tag=a")
		asserts.NoError(write())
		asserts.NotEqual(before, get("/x?tag=a"), "a write must invalidate")
	}
}

func TestFallsThroughWhenDownOrDisabled(t *testing.T) {
	asserts := assert.New(t)
	server := miniredis.RunT(t)
	c := New(server.Addr(), "", false)
	server.Close()

	for _, cache := range []*Cache{c, New("", "", false)} {
		get, _ := setup(t, cache)
		asserts.Equal(`{"n":1}`, get("/x"))
		asserts.Equal(`{"n":2}`, get("/x"))
	}
	c.Invalidate() // must not panic or block
}
