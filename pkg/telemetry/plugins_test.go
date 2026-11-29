package telemetry

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestPluginRunnerHTTPAndExec(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("X-Test-Key") != "secret-123" {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"models":[{"name":"llama3"},{"name":"qwen2.5"}],"stats":{"active":7}}`))
	}))
	defer srv.Close()

	dir := t.TempDir()

	httpPlugin := PluginManifest{
		Slug:        "ollama-ai",
		IntervalSec: 10,
		Config: map[string]string{
			"base_url": srv.URL,
			"api_key":  "secret-123",
		},
		Collector: PluginCollector{
			Type: "http_json",
			URL:  "{{base_url}}/api/ps",
			Headers: map[string]string{
				"X-Test-Key": "{{api_key}}",
			},
			Extract: map[string]string{
				"models_loaded": "models.#",
				"active_jobs":   "stats.active",
			},
		},
	}
	rawHTTP, _ := json.Marshal(httpPlugin)
	if err := os.WriteFile(filepath.Join(dir, "ollama-ai.json"), rawHTTP, 0o600); err != nil {
		t.Fatal(err)
	}

	execPlugin := PluginManifest{
		Slug:        "demo-exec",
		IntervalSec: 10,
		Collector: PluginCollector{
			Type:    "exec",
			Command: []string{"sh", "-c", `printf '{"temp_c":64.5,"util_pct":82}'`},
		},
	}
	rawExec, _ := json.Marshal(execPlugin)
	if err := os.WriteFile(filepath.Join(dir, "demo-exec.json"), rawExec, 0o600); err != nil {
		t.Fatal(err)
	}

	runner := NewPluginRunner(dir)
	metrics := runner.Collect(time.Now())

	if metrics["plugin.ollama-ai.up"] != 1 {
		t.Fatalf("expected plugin.ollama-ai.up=1, got %v", metrics["plugin.ollama-ai.up"])
	}
	if metrics["plugin.ollama-ai.models_loaded"] != 2 {
		t.Fatalf("expected plugin.ollama-ai.models_loaded=2, got %v", metrics["plugin.ollama-ai.models_loaded"])
	}
	if metrics["plugin.ollama-ai.active_jobs"] != 7 {
		t.Fatalf("expected plugin.ollama-ai.active_jobs=7, got %v", metrics["plugin.ollama-ai.active_jobs"])
	}
	if metrics["plugin.demo-exec.temp_c"] != 64.5 {
		t.Fatalf("expected plugin.demo-exec.temp_c=64.5, got %v", metrics["plugin.demo-exec.temp_c"])
	}
	if metrics["plugin.demo-exec.util_pct"] != 82 {
		t.Fatalf("expected plugin.demo-exec.util_pct=82, got %v", metrics["plugin.demo-exec.util_pct"])
	}
}
