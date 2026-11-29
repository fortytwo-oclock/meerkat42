package selfupdate

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestValidateParams(t *testing.T) {
	validSum := strings.Repeat("a", 64)
	got, err := ValidateParams(Params{
		Version:     "v2.1.0",
		DownloadURL: "https://github.com/fortytwo-oclock/meerkat42/releases/download/v2.1.0/meerkat-agent-linux-amd64",
		SHA256:      strings.ToUpper(validSum),
		Restart:     true,
	})
	if err != nil {
		t.Fatalf("expected valid params, got %v", err)
	}
	if got.SHA256 != validSum {
		t.Fatalf("expected lowercase sha256, got %q", got.SHA256)
	}

	if _, err := ValidateParams(Params{
		Version:     "v2.1.0",
		DownloadURL: "http://evil.example.com/agent",
		SHA256:      validSum,
	}); err == nil {
		t.Fatal("expected non-HTTPS download_url to be rejected")
	}

	if _, err := ValidateParams(Params{
		Version:     "v2.1.0",
		DownloadURL: "https://github.com/fortytwo-oclock/meerkat42/releases/download/v2.1.0/agent",
		SHA256:      "short",
	}); err == nil {
		t.Fatal("expected invalid sha256 to be rejected")
	}

	if _, err := ValidateParams(Params{
		Version:     "../bad;rm",
		DownloadURL: "https://github.com/fortytwo-oclock/meerkat42/releases/download/v2.1.0/agent",
		SHA256:      validSum,
	}); err == nil {
		t.Fatal("expected invalid version string to be rejected")
	}
}

func TestDownloadAndVerify(t *testing.T) {
	payload := []byte(strings.Repeat("openmeerkat-binary-content-", 100))
	sumBytes := sha256.Sum256(payload)
	goodSum := hex.EncodeToString(sumBytes[:])

	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write(payload)
	}))
	defer srv.Close()

	dir := t.TempDir()
	path, size, err := DownloadAndVerify(context.Background(), srv.URL+"/meerkat-agent", goodSum, dir)
	if err != nil {
		t.Fatalf("expected verified download to succeed, got %v", err)
	}
	if size != int64(len(payload)) {
		t.Fatalf("unexpected size: %d", size)
	}
	if filepath.Dir(path) != dir {
		t.Fatalf("expected temp file inside %s, got %s", dir, path)
	}
	_ = os.Remove(path)

	// Tampered checksum must fail and leave no leftover file
	badSum := strings.Repeat("0", 64)
	if _, _, err := DownloadAndVerify(context.Background(), srv.URL+"/meerkat-agent", badSum, dir); err == nil {
		t.Fatal("expected SHA-256 mismatch error")
	}
	entries, _ := os.ReadDir(dir)
	if len(entries) != 0 {
		t.Fatalf("expected temp dir to be cleaned up on mismatch, found %d files", len(entries))
	}
}
