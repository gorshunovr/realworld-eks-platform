package articles

import "testing"

func TestCapLimit(t *testing.T) {
	for in, want := range map[string]string{
		"":                      "20",
		"abc":                   "20",
		"1.5":                   "20",
		"0":                     "20",
		"-1":                    "20",
		"-99999999999999999999": "20",
		"1":                     "1",
		"20":                    "20",
		"100":                   "100",
		"101":                   "100",
		"1000000":               "100",
		"99999999999999999999":  "100",
	} {
		if got := capLimit(in); got != want {
			t.Errorf("capLimit(%q) = %q, want %q", in, got, want)
		}
	}
}
