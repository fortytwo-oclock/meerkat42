package selfupdate

import (
	"context"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/hex"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"time"
)

var (
	sha256RE  = regexp.MustCompile(`^[0-9a-fA-F]{64}$`)
	versionRE = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$`)
)

// Params describes a Hub-dispatched self-update request.
type Params struct {
	Version     string
	DownloadURL string
	SHA256      string
	Restart     bool
}

// ValidateParams enforces strict HTTPS URL, 64-hex SHA-256, and safe version tags.
func ValidateParams(p Params) (Params, error) {
	ver := strings.TrimSpace(p.Version)
	if !versionRE.MatchString(ver) {
		return Params{}, fmt.Errorf("invalid target version %q", p.Version)
	}
	rawURL := strings.TrimSpace(p.DownloadURL)
	if rawURL == "" || len(rawURL) > 512 {
		return Params{}, fmt.Errorf("invalid download_url")
	}
	parsed, err := url.Parse(rawURL)
	if err != nil || parsed.Host == "" {
		return Params{}, fmt.Errorf("invalid download_url: %w", err)
	}
	isLocal := parsed.Scheme == "http" && (parsed.Hostname() == "localhost" || parsed.Hostname() == "127.0.0.1")
	if parsed.Scheme != "https" && !isLocal {
		return Params{}, fmt.Errorf("download_url must use https://")
	}
	sum := strings.ToLower(strings.TrimSpace(p.SHA256))
	if !sha256RE.MatchString(sum) {
		return Params{}, fmt.Errorf("sha256 must be a 64-character hex digest")
	}
	return Params{
		Version:     ver,
		DownloadURL: rawURL,
		SHA256:      sum,
		Restart:     p.Restart,
	}, nil
}

// CleanupPreviousBinary removes leftover .old / .bak files created by a previous self-update.
func CleanupPreviousBinary() {
	exe, err := os.Executable()
	if err != nil {
		return
	}
	if resolved, err := filepath.EvalSymlinks(exe); err == nil {
		exe = resolved
	}
	for _, suffix := range []string{".old", ".bak"} {
		_ = os.Remove(exe + suffix)
	}
}

// DownloadAndVerify downloads a binary from rawURL into dir, verifies its SHA-256
// digest in constant time, and returns the verified temp file path.
func DownloadAndVerify(ctx context.Context, rawURL, expectedSHA256, dir string) (string, int64, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, rawURL, nil)
	if err != nil {
		return "", 0, err
	}
	initialScheme := ""
	if req.URL != nil {
		initialScheme = strings.ToLower(req.URL.Scheme)
	}
	client := &http.Client{
		Timeout: 120 * time.Second,
		CheckRedirect: func(next *http.Request, via []*http.Request) error {
			if len(via) >= 5 {
				return fmt.Errorf("stopped after 5 redirects")
			}
			if initialScheme == "https" && next.URL != nil && strings.ToLower(next.URL.Scheme) != "https" {
				return fmt.Errorf("refusing redirect downgrade from https to %s", next.URL.Scheme)
			}
			return nil
		},
	}
	resp, err := client.Do(req)
	if err != nil {
		return "", 0, fmt.Errorf("download failed: %w", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return "", 0, fmt.Errorf("download returned HTTP %d", resp.StatusCode)
	}

	tmp, err := os.CreateTemp(dir, ".meerkat-update-*")
	if err != nil {
		return "", 0, fmt.Errorf("create temp file in %s: %w", dir, err)
	}
	tmpPath := tmp.Name()
	cleanup := true
	defer func() {
		_ = tmp.Close()
		if cleanup {
			_ = os.Remove(tmpPath)
		}
	}()

	hasher := sha256.New()
	written, err := io.Copy(io.MultiWriter(tmp, hasher), io.LimitReader(resp.Body, 64*1024*1024))
	if err != nil {
		return "", 0, fmt.Errorf("write update binary: %w", err)
	}
	if written < 1024 {
		return "", 0, fmt.Errorf("downloaded artifact too small (%d bytes)", written)
	}
	if err := tmp.Sync(); err != nil {
		return "", 0, fmt.Errorf("fsync update binary: %w", err)
	}
	if err := tmp.Close(); err != nil {
		return "", 0, fmt.Errorf("close update binary: %w", err)
	}

	actual := hex.EncodeToString(hasher.Sum(nil))
	want := strings.ToLower(strings.TrimSpace(expectedSHA256))
	if subtle.ConstantTimeCompare([]byte(actual), []byte(want)) != 1 {
		return "", 0, fmt.Errorf("SHA-256 mismatch: expected %s, got %s", want, actual)
	}

	if runtime.GOOS != "windows" {
		if err := os.Chmod(tmpPath, 0o755); err != nil {
			return "", 0, fmt.Errorf("chmod +x failed: %w", err)
		}
	}
	cleanup = false
	return tmpPath, written, nil
}

// Apply downloads, verifies, sanity-checks, and atomically replaces the running
// meerkat-agent executable, then schedules a clean service restart if requested.
func Apply(ctx context.Context, currentVersion string, p Params, onRestart func()) (map[string]interface{}, error) {
	valid, err := ValidateParams(p)
	if err != nil {
		return nil, err
	}

	exePath, err := os.Executable()
	if err != nil {
		return nil, fmt.Errorf("locate current executable: %w", err)
	}
	if resolved, err := filepath.EvalSymlinks(exePath); err == nil {
		exePath = resolved
	}
	dir := filepath.Dir(exePath)

	tmpPath, sizeBytes, err := DownloadAndVerify(ctx, valid.DownloadURL, valid.SHA256, dir)
	if err != nil {
		return nil, err
	}

	// Sanity-check that the downloaded binary runs cleanly on this OS/arch before replacing.
	checkCtx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	verOut, err := exec.CommandContext(checkCtx, tmpPath, "--version").CombinedOutput()
	if err != nil {
		_ = os.Remove(tmpPath)
		return nil, fmt.Errorf("downloaded binary failed --version check: %w (%s)", err, strings.TrimSpace(string(verOut)))
	}

	if err := swapBinary(exePath, tmpPath); err != nil {
		_ = os.Remove(tmpPath)
		return nil, err
	}

	if valid.Restart {
		go func() {
			// Give the WebSocket tunnel 1.5s to flush CommandResult back to the Hub first.
			time.Sleep(1500 * time.Millisecond)
			if onRestart != nil {
				onRestart()
				return
			}
			triggerProcessRestart()
		}()
	}

	return map[string]interface{}{
		"updated":       true,
		"from_version":  currentVersion,
		"to_version":    valid.Version,
		"reported_ver":  strings.TrimSpace(string(verOut)),
		"sha256":        valid.SHA256,
		"size_bytes":    sizeBytes,
		"binary_path":   exePath,
		"restarting":    valid.Restart,
		"os":            runtime.GOOS,
		"arch":          runtime.GOARCH,
	}, nil
}

func swapBinary(exePath, newTmpPath string) error {
	if runtime.GOOS == "windows" {
		oldPath := exePath + ".old"
		_ = os.Remove(oldPath)
		if err := os.Rename(exePath, oldPath); err != nil {
			return fmt.Errorf("move running windows binary aside: %w", err)
		}
		if err := os.Rename(newTmpPath, exePath); err != nil {
			// Attempt rollback if moving the new binary fails
			_ = os.Rename(oldPath, exePath)
			return fmt.Errorf("install new windows binary: %w", err)
		}
		return nil
	}

	// On Unix (Linux / macOS), atomic rename replaces the directory entry safely
	// while the running process keeps its open inode until restart.
	if err := os.Rename(newTmpPath, exePath); err != nil {
		return fmt.Errorf("replace binary %s: %w", exePath, err)
	}
	return nil
}

func triggerProcessRestart() {
	log.Println("[SelfUpdate] Restarting OpenMeerkat Edge Agent into updated binary...")
	if runtime.GOOS == "windows" {
		// Trigger Windows SCM service restart cleanly; fallback to non-zero exit so SCM recovery restarts it.
		cmd := exec.Command("cmd.exe", "/C", "timeout /t 2 /nobreak >nul & net stop OpenMeerkatAgent >nul 2>&1 & net start OpenMeerkatAgent >nul 2>&1")
		_ = cmd.Start()
		os.Exit(1)
	}
	// Under systemd (Restart=always) and launchd (KeepAlive=true), exiting cleanly
	// causes immediate relaunch into the newly installed binary.
	os.Exit(0)
}
