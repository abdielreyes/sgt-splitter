package main

import "testing"

func TestChooseNvidia(t *testing.T) {
	for line, want := range map[string]string{
		"581.29, 12.0": "cu130", // RTX 50
		"595.10, 8.9":  "cu130", // RTX 40
		"580.88, 6.1":  "cu126", // GTX 10
		"566.36, 8.6":  "cu126", // RTX 30 with an older driver
		"566.36, 12.0": "",      // RTX 50 needs a newer driver
		"472.12, 7.5":  "",
		"broken":       "",
	} {
		got, err := chooseNvidia(line)
		if got != want || (err == nil) != (want != "") {
			t.Errorf("%q: got %q, %v; want %q", line, got, err, want)
		}
	}
}
