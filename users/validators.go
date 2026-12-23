package users

import (
	"github.com/gin-gonic/gin"
	"github.com/gothinkster/golang-gin-realworld-example-app/common"
)

// *ModelValidator containing two parts:
// - Validator: write the form/json checking rule according to the doc https://github.com/go-playground/validator
// - DataModel: fill with data from Validator after invoking common.Bind(c, self)
// Then, you can just call model.save() after the data is ready in DataModel.
type UserModelValidator struct {
	User struct {
		Username string `form:"username" json:"username" binding:"required,min=4,max=255"`
		Email    string `form:"email" json:"email" binding:"required,email"`
		Password string `form:"password" json:"password" binding:"required,min=8,max=255"`
		Bio      string `form:"bio" json:"bio" binding:"max=1024"`
		Image    string `form:"image" json:"image" binding:"omitempty,url"`
	} `json:"user"`
	userModel UserModel `json:"-"`
}

// You can put your general binding logic here such as setting password.
func (v *UserModelValidator) Bind(c *gin.Context) error {
	err := common.Bind(c, v)
	if err != nil {
		return err
	}
	v.userModel.Username = v.User.Username
	v.userModel.Email = v.User.Email
	v.userModel.Bio = v.User.Bio
	if err := v.userModel.setPassword(v.User.Password); err != nil {
		return err
	}
	if v.User.Image != "" {
		v.userModel.Image = &v.User.Image
	}
	return nil
}

// You can put the default value of a Validator here
func NewUserModelValidator() UserModelValidator {
	userModelValidator := UserModelValidator{}
	return userModelValidator
}

// UserUpdateValidator is the schema for PUT /api/user. Nullable fields give
// tri-state semantics (absent / null / value); the binding tags apply to the
// inner value via the valuer registered in common: "omitnil" skips absent
// fields, null and "" fail "required" on identity fields, and null on the
// tag-free bio/image fields is accepted (it clears them).
type UserUpdateValidator struct {
	User struct {
		Username common.Nullable[string] `json:"username" binding:"omitnil,required,min=4,max=255"`
		Email    common.Nullable[string] `json:"email" binding:"omitnil,required,email"`
		Password common.Nullable[string] `json:"password" binding:"omitnil,required,min=8,max=255"`
		Bio      common.Nullable[string] `json:"bio" binding:"omitnil"`
		Image    common.Nullable[string] `json:"image" binding:"omitnil"`
	} `json:"user"`
}

func NewUserUpdateValidator() UserUpdateValidator {
	return UserUpdateValidator{}
}

func (v *UserUpdateValidator) Bind(c *gin.Context) error {
	return common.Bind(c, v)
}

// invalidFields lists request fields whose JSON value had the wrong type.
// The binding tags cannot see this case: the valuer collapses it to the zero
// value, which reads as blank (identity fields) or is accepted outright
// (tag-free bio/image).
func (v *UserUpdateValidator) invalidFields() []string {
	fields := []string{}
	if v.User.Username.IsInvalid() {
		fields = append(fields, "username")
	}
	if v.User.Email.IsInvalid() {
		fields = append(fields, "email")
	}
	if v.User.Password.IsInvalid() {
		fields = append(fields, "password")
	}
	if v.User.Bio.IsInvalid() {
		fields = append(fields, "bio")
	}
	if v.User.Image.IsInvalid() {
		fields = append(fields, "image")
	}
	return fields
}

type LoginValidator struct {
	User struct {
		Email    string `form:"email" json:"email" binding:"required,email"`
		Password string `form:"password" json:"password" binding:"required,min=8,max=255"`
	} `json:"user"`
	userModel UserModel `json:"-"`
}

func (v *LoginValidator) Bind(c *gin.Context) error {
	err := common.Bind(c, v)
	if err != nil {
		return err
	}

	v.userModel.Email = v.User.Email
	return nil
}

// You can put the default value of a Validator here
func NewLoginValidator() LoginValidator {
	loginValidator := LoginValidator{}
	return loginValidator
}
