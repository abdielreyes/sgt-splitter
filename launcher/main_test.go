package main

import (
	"path/filepath"
	"strings"
	"testing"
)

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

func TestDetectLinux(t *testing.T) {
	for vendor, want := range map[string]string{"0x1002": "rocm", "0x10de": "", "0x8086": ""} {
		root := t.TempDir()
		for path, text := range map[string]string{"sys/class/drm/card0/device/vendor": vendor + "\n", "dev/kfd": ""} {
			if err := writeFile(filepath.Join(root, path), strings.NewReader(text), 0o644); err != nil {
				t.Fatal(err)
			}
		}
		if got, err := detectLinux(root); got != want || (err == nil) != (want != "") {
			t.Errorf("%s: got %q, %v", vendor, got, err)
		}
	}
}
