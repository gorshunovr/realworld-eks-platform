package main

import (
	"regexp"
	"testing"

	"github.com/stretchr/testify/assert"
)

func TestScramVerifierHidesPassword(t *testing.T) {
	first, err := scramVerifier("s3cret-password")
	assert.NoError(t, err)
	assert.Regexp(t, regexp.MustCompile(`^SCRAM-SHA-256\$4096:[A-Za-z0-9+/=]{24}\$[A-Za-z0-9+/=]{44}:[A-Za-z0-9+/=]{44}$`), first)
	assert.NotContains(t, first, "s3cret-password")
	second, _ := scramVerifier("s3cret-password")
	assert.NotEqual(t, first, second, "each hash needs its own salt")
}
