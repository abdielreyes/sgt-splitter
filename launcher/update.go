package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"time"
)

// Replaced in tests.
var latestURL = "https://api.github.com/repos/abdielreyes/sgt-splitter/releases/latest"

// Release file for each platform, and the program inside it when it is an archive.
var releaseFiles = map[string]struct{ file, program string }{
	"windows/amd64": {"Sgt-Splitter-Windows.exe", ""},
	"darwin/arm64":  {"Sgt-Splitter-Mac.zip", "Sgt-Splitter"},
	"linux/amd64":   {"Sgt-Splitter-Linux.tar.gz", "Sgt-Splitter"},
}

func parseVersion(v string) (n [3]int, ok bool) {
	parts := strings.Split(strings.TrimPrefix(v, "v"), ".")
	if len(parts) != 3 {
		return n, false
	}
	for i, p := range parts {
		var err error
		if n[i], err = strconv.Atoi(p); err != nil {
			return n, false
		}
	}
	return n, true
}

func newer(latest, current string) bool {
	a, okA := parseVersion(latest)
	b, okB := parseVersion(current)
	if !okA || !okB {
		return false // test builds never update themselves
	}
	for i := range a {
		if a[i] != b[i] {
			return a[i] > b[i]
		}
	}
	return false
}

func updatesWanted(home string) bool {
	if os.Getenv("SGT_SPLITTER_NO_UPDATE") != "" {
		return false
	}
	data, err := os.ReadFile(filepath.Join(home, "settings.json"))
	settings := struct {
		Auto *bool `json:"auto_update"`
	}{}
	return err != nil || json.Unmarshal(data, &settings) != nil || settings.Auto == nil || *settings.Auto
}

func fetch(url string, timeout time.Duration) ([]byte, error) {
	ctx, cancel := context.WithTimeout(context.Background(), timeout)
	defer cancel()
	q, err := http.NewRequestWithContext(ctx, "GET", url, nil)
	if err != nil {
		return nil, err
	}
	q.Header.Set("User-Agent", "sgt-splitter")
	r, err := http.DefaultClient.Do(q)
	if err != nil {
		return nil, err
	}
	defer r.Body.Close()
	if r.StatusCode != 200 {
		return nil, fmt.Errorf("the download answered %s", r.Status)
	}
	return io.ReadAll(io.LimitReader(r.Body, 200<<20))
}

// downloadUpdate returns the newest program, or nil if this one is up to date.
func downloadUpdate(platform string) (program []byte, tag string, err error) {
	data, err := fetch(latestURL, 5*time.Second) // short, so being offline hardly delays the start
	if err != nil {
		return nil, "", err
	}
	var release struct {
		Tag    string `json:"tag_name"`
		Assets []struct {
			Name string `json:"name"`
			URL  string `json:"browser_download_url"`
		} `json:"assets"`
	}
	if err := json.Unmarshal(data, &release); err != nil {
		return nil, "", err
	}
	if !newer(release.Tag, version) {
		return nil, "", nil
	}
	urls := map[string]string{}
	for _, a := range release.Assets {
		urls[a.Name] = a.URL
	}
	want := releaseFiles[platform]
	if urls[want.file] == "" || urls["SHA256SUMS.txt"] == "" {
		return nil, "", fmt.Errorf("version %s has no file for this computer", release.Tag)
	}
	fmt.Println("Updating to", release.Tag)
	sums, err := fetch(urls["SHA256SUMS.txt"], 20*time.Second)
	if err != nil {
		return nil, "", err
	}
	if data, err = fetch(urls[want.file], 5*time.Minute); err != nil {
		return nil, "", err
	}
	sum := sha256.Sum256(data)
	expected := ""
	for _, line := range strings.Split(string(sums), "\n") {
		if f := strings.Fields(line); len(f) == 2 && strings.TrimPrefix(f[1], "*") == want.file {
			expected = f[0]
		}
	}
	if expected != hex.EncodeToString(sum[:]) {
		return nil, "", errors.New("the downloaded update is damaged")
	}
	if want.program != "" {
		if data, err = extract(data, want.file, want.program); err != nil {
			return nil, "", err
		}
	}
	return data, release.Tag, nil
}

// replaceProgram puts the new program where the running one is. The old one stays as a
// backup until the next start: Windows can rename a running program but not delete it.
func replaceProgram(exe string, program []byte, tag string) error {
	next, old := exe+".new", exe+".old"
	if runtime.GOOS == "windows" {
		next = strings.TrimSuffix(exe, ".exe") + ".new.exe" // Windows only runs files named .exe
	}
	defer os.Remove(next)
	if err := writeFile(next, bytes.NewReader(program), 0o755); err != nil {
		return err
	}
	// Prove that it runs on this computer before relying on it.
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	out, err := exec.CommandContext(ctx, next, "--version").Output()
	if err != nil || strings.TrimSpace(string(out)) != tag {
		return fmt.Errorf("the new version does not start on this computer (%v)", err)
	}
	os.Remove(old)
	if err := os.Rename(exe, old); err != nil {
		return err
	}
	if err := os.Rename(next, exe); err != nil {
		return errors.Join(err, os.Rename(old, exe))
	}
	return nil
}

// update installs a newer version, if there is one, and runs it. It reports whether that
// happened. Any problem leaves this version running.
func update(home string) (bool, error) {
	exe, err := os.Executable()
	if err == nil {
		exe, err = filepath.EvalSymlinks(exe)
	}
	if err != nil {
		return false, err
	}
	os.Remove(exe + ".old")
	if !updatesWanted(home) {
		return false, nil
	}
	if _, ok := parseVersion(version); !ok {
		return false, nil
	}
	program, tag, err := downloadUpdate(runtime.GOOS + "/" + runtime.GOARCH)
	if err == nil && program != nil {
		err = replaceProgram(exe, program, tag)
	}
	if err != nil {
		fmt.Println("Could not update, so this version goes on:", err)
		return false, nil
	}
	if program == nil {
		return false, nil
	}
	cmd := exec.Command(exe, os.Args[1:]...)
	cmd.Env = append(os.Environ(), "SGT_SPLITTER_NO_UPDATE=1") // never loops
	cmd.Stdin, cmd.Stdout, cmd.Stderr = os.Stdin, os.Stdout, os.Stderr
	return true, cmd.Run()
}
