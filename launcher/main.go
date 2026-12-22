// Single-file launcher for Sgt. Splitter.
//
// The app's source is embedded. On first start this downloads uv, which then
// installs Python, the GPU build of PyTorch and everything else into one private
// folder, while a local page shows progress. Later starts go straight to the app.
package main

import (
	"archive/tar"
	"archive/zip"
	"bytes"
	"compress/gzip"
	"context"
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"time"
)

//go:embed payload.zip
var payload []byte

//go:embed setup.html
var setupPage []byte

var version = "dev"

const uvVersion = "0.14.0"

type platform struct {
	uvFile, uvHash string
	python         string // inside the virtual environment
	bin            string // folder of programs inside the virtual environment
	exe            string // suffix of programs
}

var platforms = map[string]platform{
	"windows/amd64": {
		uvFile: "uv-x86_64-pc-windows-msvc.zip",
		uvHash: "4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f",
		python: `Scripts\python.exe`, bin: "Scripts", exe: ".exe",
	},
	"darwin/arm64": {
		uvFile: "uv-aarch64-apple-darwin.tar.gz",
		uvHash: "9f29a3f22aff771cb5695eb5e3f77e359177e6d09ea0278b0aa3928ec6b63fb1",
		python: "bin/python", bin: "bin",
	},
	"linux/amd64": {
		uvFile: "uv-x86_64-unknown-linux-gnu.tar.gz",
		uvHash: "5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9",
		python: "bin/python", bin: "bin",
	},
}

// A backend is the build of PyTorch for one kind of GPU. Keep in step with setup.ps1 and setup.sh.
type backend struct {
	args        []string // packages, and where to find them
	byPip       bool     // uv rejects AMD's wheels: they declare a program called "amdclang++"
	constraints string   // file that keeps other packages from replacing this build
	mb          int64    // expected growth on disk, only used to draw the bar
}

const amd = "https://repo.radeon.com/rocm/windows/rocm-rel-7.2.1/"

// official returns one of the builds that PyTorch publishes: "cu130", "cu126", "rocm7.2".
func official(build string, mb int64) backend {
	return backend{
		args: []string{"torch==2.14.1+" + build, "torchvision==0.29.1+" + build,
			"--index", "https://download.pytorch.org/whl/" + build, "--index-strategy", "unsafe-best-match"},
		constraints: "constraints-pytorch.txt",
		mb:          mb,
	}
}

var backends = map[string]backend{
	"amd": {
		args: []string{
			amd + "rocm_sdk_core-7.2.1-py3-none-win_amd64.whl",
			amd + "rocm_sdk_devel-7.2.1-py3-none-win_amd64.whl",
			amd + "rocm_sdk_libraries_custom-7.2.1-py3-none-win_amd64.whl",
			amd + "rocm-7.2.1.tar.gz",
			amd + "torch-2.9.1%2Brocm7.2.1-cp312-cp312-win_amd64.whl",
			amd + "torchaudio-2.9.1%2Brocm7.2.1-cp312-cp312-win_amd64.whl",
			amd + "torchvision-0.24.1%2Brocm7.2.1-cp312-cp312-win_amd64.whl",
		},
		byPip: true, constraints: "constraints-windows-amd.txt", mb: 9000,
	},
	"rocm":  official("rocm7.2", 45000), // AMD on Linux. From 7.14 on it needs packages that uv rejects and far more space
	"cu130": official("cu130", 9000),
	"cu126": official("cu126", 9000),
	"apple": {args: []string{"torch>=2.13,<3"}, mb: 500},
}

const toolsMB = 1900 // expected growth from requirements.txt

// ---------- progress shown on the setup page ----------

type progress struct {
	sync.Mutex
	Step  int     `json:"step"`
	Steps int     `json:"steps"`
	Text  string  `json:"text"`
	Share float64 `json:"share"` // 0 means unknown
	Error string  `json:"error"`
}

func (p *progress) begin(text string) {
	p.Lock()
	defer p.Unlock()
	p.Step++
	p.Text, p.Share = text, 0
	fmt.Printf("[%d/%d] %s\n", p.Step, p.Steps, text)
}

func (p *progress) set(share float64) {
	p.Lock()
	defer p.Unlock()
	p.Share = min(share, 0.99)
}

func (p *progress) fail(err error) {
	p.Lock()
	defer p.Unlock()
	p.Error = err.Error()
}

func (p *progress) handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("/setup", func(w http.ResponseWriter, _ *http.Request) {
		p.Lock()
		defer p.Unlock()
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(p)
	})
	mux.HandleFunc("/api/", func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(503) })
	mux.HandleFunc("/", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		w.Header().Set("Cache-Control", "no-store")
		w.Write(setupPage)
	})
	return mux
}

// ---------- helpers ----------

func homeDir() (string, error) {
	if h := os.Getenv("SGT_SPLITTER_HOME"); h != "" {
		return filepath.Abs(h)
	}
	if runtime.GOOS == "windows" {
		if base := os.Getenv("LOCALAPPDATA"); base != "" {
			return filepath.Join(base, "SgtSplitter"), nil
		}
	}
	if runtime.GOOS == "linux" {
		if base := os.Getenv("XDG_DATA_HOME"); filepath.IsAbs(base) {
			return filepath.Join(base, "SgtSplitter"), nil
		}
		base, err := os.UserHomeDir()
		return filepath.Join(base, ".local", "share", "SgtSplitter"), err
	}
	base, err := os.UserConfigDir() // ~/Library/Application Support on a Mac
	return filepath.Join(base, "SgtSplitter"), err
}

func openBrowser(url string) {
	if os.Getenv("SGT_SPLITTER_NO_BROWSER") != "" {
		return
	}
	switch runtime.GOOS {
	case "windows":
		exec.Command("rundll32", "url.dll,FileProtocolHandler", url).Start()
	case "darwin":
		exec.Command("open", url).Start()
	default:
		if exec.Command("xdg-open", url).Start() != nil {
			fmt.Println("Open this address in your browser:", url)
		}
	}
}

func appRunning(url string) bool {
	client := http.Client{Timeout: 2 * time.Second}
	r, err := client.Get(url + "/api/status")
	if err != nil {
		return false
	}
	defer r.Body.Close()
	var status map[string]any
	if r.StatusCode != 200 || json.NewDecoder(r.Body).Decode(&status) != nil {
		return false
	}
	_, ok := status["gpu"]
	return ok
}

func dirMB(dir string) int64 {
	var total int64
	filepath.WalkDir(dir, func(_ string, d fs.DirEntry, err error) error {
		if err == nil && !d.IsDir() {
			if info, err := d.Info(); err == nil {
				total += info.Size()
			}
		}
		return nil // files appear and vanish while uv works
	})
	return total >> 20
}

func unzip(data []byte, dest string) error {
	z, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil {
		return err
	}
	for _, f := range z.File {
		if !filepath.IsLocal(f.Name) {
			return fmt.Errorf("unsafe path %q", f.Name)
		}
		if f.FileInfo().IsDir() {
			continue
		}
		r, err := f.Open()
		if err != nil {
			return err
		}
		err = writeFile(filepath.Join(dest, f.Name), r, 0o644)
		r.Close()
		if err != nil {
			return err
		}
	}
	return nil
}

func writeFile(path string, r io.Reader, mode os.FileMode) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	f, err := os.OpenFile(path, os.O_CREATE|os.O_TRUNC|os.O_WRONLY, mode)
	if err != nil {
		return err
	}
	_, err = io.Copy(f, r)
	return errors.Join(err, f.Close())
}

// ---------- installation ----------

type installer struct {
	platform
	gpu  string // key in backends
	home string
	log  *os.File
	p    *progress
}

func (in *installer) path(parts ...string) string {
	return filepath.Join(append([]string{in.home}, parts...)...)
}

func (in *installer) searchPath() string {
	sep := string(os.PathListSeparator)
	return "PATH=" + in.path("bin") + sep + in.path("venv", in.bin) + sep + os.Getenv("PATH")
}

func (in *installer) env() []string {
	return append(in.appEnv(),
		"UV_CACHE_DIR="+in.path("cache"),
		"UV_PYTHON_INSTALL_DIR="+in.path("python"),
		"TMP="+in.path("cache"), "TEMP="+in.path("cache"), "TMPDIR="+in.path("cache"),
		"PIP_NO_CACHE_DIR=1", "PIP_CONFIG_FILE="+os.DevNull, "PIP_DISABLE_PIP_VERSION_CHECK=1", "PIP_PROGRESS_BAR=off",
		"UV_NO_CONFIG=1", "UV_NO_PROGRESS=1", "UV_HTTP_TIMEOUT=300",
	)
}

// appEnv leaves out the temporary folder of the installation, which is gone by then.
func (in *installer) appEnv() []string {
	return append(os.Environ(), "SGT_SPLITTER_HOME="+in.home, "SGT_SPLITTER_VERSION="+version, in.searchPath())
}

func (in *installer) run(name string, args ...string) error {
	fmt.Fprintf(in.log, "\n> %s %s\n", filepath.Base(name), strings.Join(args, " "))
	var tail bytes.Buffer
	cmd := exec.Command(name, args...)
	cmd.Dir, cmd.Env = in.path("app"), in.env()
	out := io.MultiWriter(in.log, &tail)
	cmd.Stdout, cmd.Stderr = out, out
	if err := cmd.Run(); err != nil {
		text := strings.TrimSpace(tail.String())
		if len(text) > 600 {
			text = "..." + text[len(text)-600:]
		}
		return fmt.Errorf("%w\n%s", err, text)
	}
	return nil
}

// watch runs a package installation and estimates progress from how much the
// installation folder grows, since neither tool reports a total.
func (in *installer) watch(expectedMB int64, name string, args ...string) error {
	size := func() int64 { return dirMB(in.path("cache")) + dirMB(in.path("venv")) }
	before, done := size(), make(chan struct{})
	defer close(done)
	go func() {
		for {
			select {
			case <-done:
				return
			case <-time.After(2 * time.Second):
				in.p.set(float64(size()-before) / float64(expectedMB))
			}
		}
	}()
	err := in.run(name, args...)
	fmt.Fprintf(in.log, "folder grew by %d MB, expected %d\n", size()-before, expectedMB)
	return err
}

func (in *installer) installPackages(expectedMB int64, args ...string) error {
	return in.watch(expectedMB, in.path("bin", "uv"+in.exe),
		append([]string{"pip", "install", "--python", in.path("venv", in.python)}, args...)...)
}

type counter struct {
	total, seen int64
	p           *progress
}

func (c *counter) Write(b []byte) (int, error) {
	c.seen += int64(len(b))
	if c.total > 0 {
		c.p.set(float64(c.seen) / float64(c.total))
	}
	return len(b), nil
}

func (in *installer) downloadUV() error {
	r, err := http.Get("https://github.com/astral-sh/uv/releases/download/" + uvVersion + "/" + in.uvFile)
	if err != nil {
		return err
	}
	defer r.Body.Close()
	if r.StatusCode != 200 {
		return fmt.Errorf("download answered %s", r.Status)
	}
	data, err := io.ReadAll(io.TeeReader(r.Body, &counter{total: r.ContentLength, p: in.p}))
	if err != nil {
		return err
	}
	if sum := sha256.Sum256(data); hex.EncodeToString(sum[:]) != in.uvHash {
		return errors.New("the downloaded file is damaged or not the expected one")
	}
	program, err := extract(data, in.uvFile, "uv"+in.exe)
	if err != nil {
		return err
	}
	return writeFile(in.path("bin", "uv"+in.exe), bytes.NewReader(program), 0o755)
}

// extract returns one program from a .zip or .tar.gz archive.
func extract(data []byte, archive, program string) ([]byte, error) {
	if strings.HasSuffix(archive, ".zip") {
		z, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
		if err != nil {
			return nil, err
		}
		f, err := z.Open(program)
		if err != nil {
			return nil, err
		}
		defer f.Close()
		return io.ReadAll(f)
	}
	gz, err := gzip.NewReader(bytes.NewReader(data))
	if err != nil {
		return nil, err
	}
	for t := tar.NewReader(gz); ; {
		h, err := t.Next()
		if err != nil {
			return nil, err // includes reaching the end without finding it
		}
		if filepath.Base(h.Name) == program && h.Typeflag == tar.TypeReg {
			return io.ReadAll(t)
		}
	}
}

// chooseNvidia picks a CUDA build from one line of nvidia-smi: "driver, compute capability".
// CUDA 13 needs driver 580 and a Turing card (7.5) or newer. CUDA 12.6 covers everything
// older, but not the RTX 50 series (12.0).
func chooseNvidia(line string) (string, error) {
	var driver, capability float64
	line = strings.ReplaceAll(line, ",", " ")
	fields := strings.Fields(line)
	if len(fields) < 2 {
		return "", errors.New("could not read the NVIDIA driver version")
	}
	fmt.Sscanf(fields[0], "%f", &driver)
	fmt.Sscanf(fields[1], "%f", &capability)
	switch {
	case driver >= 580 && capability >= 7.5:
		return "cu130", nil
	case driver >= 560 && capability < 10:
		return "cu126", nil
	}
	return "", fmt.Errorf("the NVIDIA driver (%s) is too old. Update it and start again", fields[0])
}

// detect names the backend for this computer's GPU. SGT_SPLITTER_GPU overrides it.
func detect() (string, error) {
	if name := os.Getenv("SGT_SPLITTER_GPU"); name != "" {
		if _, ok := backends[name]; !ok {
			return "", fmt.Errorf("SGT_SPLITTER_GPU must be amd, rocm, cu130, cu126 or apple, not %q", name)
		}
		return name, nil
	}
	if runtime.GOOS == "darwin" {
		return "apple", nil // every Mac this build runs on has an Apple GPU
	}
	// NVIDIA first: many of those computers also have a small AMD GPU inside the processor.
	out, err := exec.Command("nvidia-smi", "--query-gpu=driver_version,compute_cap", "--format=csv,noheader").Output()
	if line, _, _ := strings.Cut(strings.TrimSpace(string(out)), "\n"); err == nil && line != "" {
		return chooseNvidia(line)
	}
	if runtime.GOOS == "linux" {
		return detectLinux("/")
	}
	out, err = exec.Command("powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_VideoController).Name").Output()
	names := strings.Join(strings.Fields(string(out)), " ")
	if err == nil && strings.Contains(names, "NVIDIA") {
		return "", errors.New("the NVIDIA driver is missing or damaged. Install it from nvidia.com and start again")
	}
	if err == nil && !strings.Contains(names, "AMD") && !strings.Contains(names, "Radeon") {
		return "", fmt.Errorf("an AMD or NVIDIA graphics card is needed, and this computer has: %s", names)
	}
	return "amd", nil
}

// detectLinux looks for a card when nvidia-smi has not answered.
func detectLinux(root string) (string, error) {
	vendors := ""
	cards, _ := filepath.Glob(filepath.Join(root, "sys/class/drm/card*/device/vendor"))
	for _, c := range cards {
		v, _ := os.ReadFile(c)
		vendors += string(v)
	}
	if strings.Contains(vendors, "0x10de") {
		return "", errors.New("the NVIDIA driver is missing or not running. Install your distribution's proprietary NVIDIA driver, restart and try again")
	}
	if !strings.Contains(vendors, "0x1002") {
		return "", errors.New("an AMD or NVIDIA graphics card is needed, and none was found")
	}
	kfd, err := os.OpenFile(filepath.Join(root, "dev/kfd"), os.O_RDWR, 0)
	if errors.Is(err, fs.ErrPermission) {
		return "", errors.New("your user may not use the AMD graphics card for computing. Run: sudo usermod -aG render,video $USER\nThen restart the computer and try again")
	}
	if err != nil {
		return "", errors.New("the AMD graphics driver does not offer computing (/dev/kfd is missing). Update your Linux kernel and try again")
	}
	kfd.Close()
	return "rocm", nil
}

func (in *installer) install() error {
	uv := in.path("bin", "uv"+in.exe)
	python := in.path("venv", in.python)
	steps := []struct {
		text string
		do   func() error
	}{
		{"Downloading the installer", func() error {
			var err error
			if in.gpu, err = detect(); err != nil {
				return err
			}
			os.Remove(in.path("installed-gpu"))
			if err := os.WriteFile(in.path("gpu"), []byte(in.gpu), 0o644); err != nil {
				return err
			}
			return in.downloadUV()
		}},
		{"Installing Python", func() error {
			if err := os.MkdirAll(in.path("cache"), 0o755); err != nil {
				return err
			}
			return in.run(uv, "venv", "--seed", "--clear", "--python", "3.12", "--managed-python", in.path("venv"))
		}},
		{"Installing GPU support (the largest download)", func() error {
			b := backends[in.gpu]
			var err error
			if b.byPip {
				err = in.watch(b.mb, python, append([]string{"-m", "pip", "install"}, b.args...)...)
			} else {
				err = in.installPackages(b.mb, b.args...)
			}
			if err != nil {
				return err
			}
			return os.WriteFile(in.path("installed-gpu"), []byte(in.gpuFingerprint()), 0o644)
		}},
		{"Installing the AI and audio tools", func() error {
			args := []string{"-r", "requirements.txt", "imageio-ffmpeg", "deno", "--overrides", "overrides.txt"}
			if c := backends[in.gpu].constraints; c != "" {
				args = append(args, "-c", c)
			}
			return in.installPackages(toolsMB, args...)
		}},
		{"Finishing", func() error {
			script := "import imageio_ffmpeg, shutil, sys; shutil.copy(imageio_ffmpeg.get_ffmpeg_exe(), sys.argv[1])"
			if err := in.run(python, "-c", script, in.path("bin", "ffmpeg"+in.exe)); err != nil {
				return err
			}
			return os.RemoveAll(in.path("cache")) // several GB that are no longer needed
		}},
	}
	if done, _ := os.ReadFile(in.path("installed-gpu")); string(done) == in.gpuFingerprint() {
		steps = steps[3:] // Python and PyTorch are already right: only the rest changed
	}
	in.p.Lock()
	in.p.Steps = len(steps)
	in.p.Unlock()
	for _, s := range steps {
		in.p.begin(s.text)
		if err := s.do(); err != nil {
			return fmt.Errorf("%s: %w", s.text, err)
		}
	}
	return nil
}

// gpuFingerprint changes when an update needs another Python or PyTorch, the large part.
func (in *installer) gpuFingerprint() string {
	h := sha256.New()
	fmt.Fprint(h, uvVersion, in.gpu, backends[in.gpu].args)
	return hex.EncodeToString(h.Sum(nil))
}

// fingerprint changes when an update needs different packages.
func (in *installer) fingerprint() string {
	h := sha256.New()
	fmt.Fprint(h, uvVersion, in.gpu, backends[in.gpu].args)
	data, _ := os.ReadFile(in.path("app", "requirements.txt"))
	h.Write(data)
	return hex.EncodeToString(h.Sum(nil))
}

func start() error {
	pl, ok := platforms[runtime.GOOS+"/"+runtime.GOARCH]
	if !ok {
		return errors.New("this computer is not supported")
	}
	port := os.Getenv("SGT_SPLITTER_PORT")
	if port == "" {
		port = "8000"
	}
	url := "http://127.0.0.1:" + port
	fmt.Println("Sgt. Splitter", version)
	if appRunning(url) {
		fmt.Println("Already running. Opening it.")
		openBrowser(url)
		return nil
	}
	listener, err := net.Listen("tcp", "127.0.0.1:"+port)
	if err != nil {
		return fmt.Errorf("port %s is used by another program. Close it, or set SGT_SPLITTER_PORT to another number", port)
	}

	home, err := homeDir()
	if err != nil {
		return err
	}
	if err := os.MkdirAll(home, 0o755); err != nil {
		return err
	}
	listener.Close() // the new version, if any, needs the port
	if updated, err := update(home); updated {
		return err
	}
	if listener, err = net.Listen("tcp", "127.0.0.1:"+port); err != nil {
		return err
	}
	in := &installer{platform: pl, home: home, p: &progress{}}
	if err := os.RemoveAll(in.path("app")); err != nil { // the program only; songs live beside it
		return err
	}
	if err := unzip(payload, in.path("app")); err != nil {
		return err
	}
	// The GPU is detected only when installing, so a driver hiccup never causes a reinstall.
	saved, _ := os.ReadFile(in.path("gpu"))
	in.gpu = string(saved)
	if forced := os.Getenv("SGT_SPLITTER_GPU"); forced != "" {
		in.gpu = forced
	}
	marker := in.path("installed")
	if done, _ := os.ReadFile(marker); string(done) != in.fingerprint() {
		os.Remove(marker)
		if in.log, err = os.Create(in.path("setup.log")); err != nil {
			return err
		}
		defer in.log.Close()
		fmt.Println("First start: installing into", home)
		server := &http.Server{Handler: in.p.handler()}
		go server.Serve(listener)
		openBrowser(url)
		if err := in.install(); err != nil {
			in.p.fail(err)
			time.Sleep(3 * time.Second) // lets the page show the error
			return fmt.Errorf("%w\n\nFull log: %s\nStart Sgt. Splitter again to retry", err, in.path("setup.log"))
		}
		if err := os.WriteFile(marker, []byte(in.fingerprint()), 0o644); err != nil {
			return err
		}
		ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
		defer cancel()
		if server.Shutdown(ctx) != nil {
			server.Close()
		}
	} else {
		// Installations from before v1.2 lack this file.
		os.WriteFile(in.path("installed-gpu"), []byte(in.gpuFingerprint()), 0o644)
		listener.Close()
		go func() {
			for i := 0; i < 120 && !appRunning(url); i++ {
				time.Sleep(500 * time.Millisecond)
			}
			openBrowser(url)
		}()
	}

	fmt.Printf("\nRunning at %s\nKeep this window open while you use the app. Close it to quit.\n\n", url)
	app := exec.Command(in.path("venv", in.python), "-m", "uvicorn", "app.main:app",
		"--host", "127.0.0.1", "--port", port, "--log-level", "warning")
	app.Dir, app.Env = in.path("app"), in.appEnv()
	app.Stdout, app.Stderr = os.Stdout, os.Stderr
	return app.Run()
}

func main() {
	if len(os.Args) > 1 && os.Args[1] == "--version" {
		fmt.Println(version)
		return
	}
	if err := start(); err != nil {
		fmt.Fprintln(os.Stderr, "\nSgt. Splitter stopped:", err)
		if os.Getenv("SGT_SPLITTER_NO_BROWSER") == "" {
			fmt.Fprint(os.Stderr, "\nPress Enter to close this window.")
			fmt.Scanln()
		}
		os.Exit(1)
	}
}
