package articles

import (
	"errors"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/gin-gonic/gin"
	"github.com/stretchr/testify/assert"
)

func TestDatabaseErrorHidesErrorText(t *testing.T) {
	asserts := assert.New(t)
	w := httptest.NewRecorder()
	c, _ := gin.CreateTestContext(w)
	c.Request = httptest.NewRequest(http.MethodPost, "/api/articles", nil)
	err := errors.New(`column "secret_column" of relation "article_models" does not exist`)

	c.JSON(http.StatusUnprocessableEntity, databaseError(c, err))

	asserts.Equal(http.StatusUnprocessableEntity, w.Code)
	asserts.JSONEq(`{"errors":{"database":["something went wrong, please try again"]}}`, w.Body.String())
	asserts.NotContains(w.Body.String(), "secret_column")
	asserts.NotContains(w.Body.String(), "article_models")
}
