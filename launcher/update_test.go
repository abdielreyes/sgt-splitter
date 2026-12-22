package main

import (
	"crypto/sha256"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestNewer(t *testing.T) {
	for _, c := range []struct {
		latest, current string
		want            bool
	}{{"v1.2.0", "v1.1.9", true}, {"v1.10.0", "v1.9.0", true}, {"v1.1.0", "v1.1.0", false},
		{"v1.0.0", "v2.0.0", false}, {"v9.0.0", "dev", false}, {"garbage", "v1.0.0", false}} {
		if newer(c.latest, c.current) != c.want {
			t.Error(c)
		}
	}
}

func TestSettingTurnsUpdatesOff(t *testing.T) {
	home := t.TempDir()
	if !updatesWanted(home) {
		t.Error("should update by default")
	}
	os.WriteFile(filepath.Join(home, "settings.json"), []byte(`{"auto_update": false}`), 0o644)
	if updatesWanted(home) {
		t.Error("ignored the setting")
	}
}

func TestDownloadChecksTheHash(t *testing.T) {
	file, sum := "new program", ""
	mux := http.NewServeMux()
	server := httptest.NewServer(mux)
	defer server.Close()
	mux.HandleFunc("/latest", func(w http.ResponseWriter, _ *http.Request) {
		fmt.Fprintf(w, `{"tag_name":"v2.0.0","assets":[{"name":"Sgt-Splitter-Windows.exe","browser_download_url":"%[1]s/file"},
			{"name":"SHA256SUMS.txt","browser_download_url":"%[1]s/sums"}]}`, server.URL)
	})
	mux.HandleFunc("/file", func(w http.ResponseWriter, _ *http.Request) { fmt.Fprint(w, file) })
	mux.HandleFunc("/sums", func(w http.ResponseWriter, _ *http.Request) { fmt.Fprintf(w, "%s  Sgt-Splitter-Windows.exe\n", sum) })
	latestURL, version = server.URL+"/latest", "v1.0.0"

	sum = fmt.Sprintf("%x", sha256.Sum256([]byte(file)))
	if data, tag, err := downloadUpdate("windows/amd64"); string(data) != file || tag != "v2.0.0" || err != nil {
		t.Error(string(data), tag, err)
	}
	sum = strings.Repeat("0", 64)
	if data, _, err := downloadUpdate("windows/amd64"); data != nil || err == nil {
		t.Error("accepted a damaged file")
	}
	if _, _, err := downloadUpdate("linux/amd64"); err == nil {
		t.Error("accepted a release without a file for this platform")
	}
	version = "v2.0.0"
	if data, _, err := downloadUpdate("windows/amd64"); data != nil || err != nil {
		t.Error("updated to the same version")
	}
}

func TestBrokenUpdateIsNotInstalled(t *testing.T) {
	exe := filepath.Join(t.TempDir(), "app.exe")
	os.WriteFile(exe, []byte("current"), 0o755)
	if replaceProgram(exe, []byte("not a program"), "v2.0.0") == nil {
		t.Error("installed a program that does not run")
	}
	if data, _ := os.ReadFile(exe); string(data) != "current" {
		t.Error("lost the current program")
	}
}
