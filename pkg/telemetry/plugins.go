package telemetry

import (
	"context"
	"crypto/tls"
	"encoding/json"
	"io"
	"math"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"time"
)

// PluginManifest is the declarative open-source plugin format loaded from
// /etc/openmeerkat/plugins.d/*.json (or OPENMEERKAT_PLUGINS_DIR).
type PluginManifest struct {
	Slug        string            `json:"slug"`
	Name        string            `json:"name,omitempty"`
	IntervalSec int               `json:"interval_sec,omitempty"`
	Enabled     *bool             `json:"enabled,omitempty"`
	Config      map[string]string `json:"config,omitempty"`
	Collector   PluginCollector   `json:"collector"`
}

// PluginCollector specifies how the Edge Agent gathers numeric metrics for a plugin.
type PluginCollector struct {
	Type       string            `json:"type"` // "http_json" | "tcp_tls" | "exec"
	URL        string            `json:"url,omitempty"`
	Headers    map[string]string `json:"headers,omitempty"`
	Extract    map[string]string `json:"extract,omitempty"`
	Address    string            `json:"address,omitempty"`
	TLS        bool              `json:"tls,omitempty"`
	ServerName string            `json:"server_name,omitempty"`
	Command    []string          `json:"command,omitempty"`
	TimeoutSec int               `json:"timeout_sec,omitempty"`
}

type pluginCacheEntry struct {
	collectedAt time.Time
	metrics     map[string]float64
}

// PluginRunner discovers and executes installed open-source collector plugins.
type PluginRunner struct {
	dir   string
	mu    sync.Mutex
	cache map[string]pluginCacheEntry
}

// DefaultPluginsDir returns the platform-appropriate plugins.d directory.
func DefaultPluginsDir() string {
	if env := strings.TrimSpace(os.Getenv("OPENMEERKAT_PLUGINS_DIR")); env != "" {
		return env
	}
	if runtime.GOOS == "windows" {
		programData := os.Getenv("ProgramData")
		if programData == "" {
			programData = `C:\ProgramData`
		}
		return filepath.Join(programData, "OpenMeerkat", "plugins.d")
	}
	return "/etc/openmeerkat/plugins.d"
}

// NewPluginRunner initializes a runner pointed at dir (or DefaultPluginsDir if empty).
func NewPluginRunner(dir string) *PluginRunner {
	if strings.TrimSpace(dir) == "" {
		dir = DefaultPluginsDir()
	}
	return &PluginRunner{
		dir:   dir,
		cache: make(map[string]pluginCacheEntry),
	}
}

// Collect reads enabled *.json manifests in the plugins directory, runs any
// whose interval has elapsed, and returns namespaced metrics ("plugin.<slug>.<key>").
func (r *PluginRunner) Collect(now time.Time) map[string]float64 {
	if r == nil || r.dir == "" {
		return nil
	}
	entries, err := os.ReadDir(r.dir)
	if err != nil {
		return nil
	}

	out := make(map[string]float64)
	for _, entry := range entries {
		if entry.IsDir() || !strings.HasSuffix(strings.ToLower(entry.Name()), ".json") {
			continue
		}
		raw, err := os.ReadFile(filepath.Join(r.dir, entry.Name()))
		if err != nil {
			continue
		}
		var manifest PluginManifest
		if err := json.Unmarshal(raw, &manifest); err != nil {
			continue
		}
		if manifest.Enabled != nil && !*manifest.Enabled {
			continue
		}
		slug := sanitizePluginSlug(manifest.Slug)
		if slug == "" {
			slug = sanitizePluginSlug(strings.TrimSuffix(entry.Name(), filepath.Ext(entry.Name())))
		}
		if slug == "" {
			continue
		}
		interval := time.Duration(manifest.IntervalSec) * time.Second
		if interval < 5*time.Second {
			interval = 30 * time.Second
		}

		r.mu.Lock()
		cached, ok := r.cache[slug]
		r.mu.Unlock()

		var vals map[string]float64
		if ok && now.Sub(cached.collectedAt) < interval {
			vals = cached.metrics
		} else {
			vals = runPluginCollector(&manifest)
			r.mu.Lock()
			r.cache[slug] = pluginCacheEntry{collectedAt: now, metrics: vals}
			r.mu.Unlock()
		}

		for k, v := range vals {
			if math.IsNaN(v) || math.IsInf(v, 0) {
				continue
			}
			cleanKey := sanitizeMetricSegment(k)
			if cleanKey == "" {
				continue
			}
			out["plugin."+slug+"."+cleanKey] = v
		}
	}
	return out
}

func renderTemplate(raw string, cfg map[string]string) string {
	result := raw
	for k, v := range cfg {
		result = strings.ReplaceAll(result, "{{"+k+"}}", v)
	}
	return result
}

func sanitizePluginSlug(raw string) string {
	var b strings.Builder
	for _, r := range strings.ToLower(strings.TrimSpace(raw)) {
		if (r >= 'a' && r <= 'z') || (r >= '0' && r <= '9') || r == '-' || r == '_' {
			b.WriteRune(r)
		}
	}
	return b.String()
}

func sanitizeMetricSegment(raw string) string {
	var b strings.Builder
	for _, r := range strings.ToLower(strings.TrimSpace(raw)) {
		if (r >= 'a' && r <= 'z') || (r >= '0' && r <= '9') || r == '_' || r == '.' || r == '-' {
			b.WriteRune(r)
		}
	}
	return strings.Trim(b.String(), ".")
}

func pluginTimeout(c *PluginCollector) time.Duration {
	if c.TimeoutSec > 0 && c.TimeoutSec <= 15 {
		return time.Duration(c.TimeoutSec) * time.Second
	}
	return 5 * time.Second
}

func runPluginCollector(m *PluginManifest) map[string]float64 {
	switch strings.ToLower(strings.TrimSpace(m.Collector.Type)) {
	case "http_json":
		return runHTTPJSONPlugin(m)
	case "tcp_tls":
		return runTCPTLSPlugin(m)
	case "exec":
		return runExecPlugin(m)
	default:
		return nil
	}
}

func runHTTPJSONPlugin(m *PluginManifest) map[string]float64 {
	targetURL := strings.TrimSpace(renderTemplate(m.Collector.URL, m.Config))
	if targetURL == "" {
		return map[string]float64{"up": 0}
	}
	client := &http.Client{Timeout: pluginTimeout(&m.Collector)}
	req, err := http.NewRequest(http.MethodGet, targetURL, nil)
	if err != nil {
		return map[string]float64{"up": 0}
	}
	for k, v := range m.Collector.Headers {
		rendered := strings.TrimSpace(renderTemplate(v, m.Config))
		if rendered != "" {
			req.Header.Set(k, rendered)
		}
	}

	start := time.Now()
	resp, err := client.Do(req)
	latencyMs := float64(time.Since(start).Microseconds()) / 1000.0
	if err != nil {
		return map[string]float64{"up": 0, "latency_ms": latencyMs}
	}
	defer resp.Body.Close()

	metrics := map[string]float64{
		"status_code": float64(resp.StatusCode),
		"latency_ms":  latencyMs,
		"up":          0,
	}
	if resp.StatusCode >= 200 && resp.StatusCode < 400 {
		metrics["up"] = 1
	}

	if len(m.Collector.Extract) == 0 {
		return metrics
	}
	body, err := io.ReadAll(io.LimitReader(resp.Body, 512*1024))
	if err != nil || len(body) == 0 {
		return metrics
	}
	var parsed interface{}
	if err := json.Unmarshal(body, &parsed); err != nil {
		return metrics
	}
	for metricKey, pathExpr := range m.Collector.Extract {
		if val, ok := extractJSONNumber(parsed, pathExpr); ok {
			metrics[metricKey] = val
		}
	}
	return metrics
}

func extractJSONNumber(root interface{}, pathExpr string) (float64, bool) {
	expr := strings.TrimSpace(pathExpr)
	if expr == "" {
		return toFloat64(root)
	}
	if expr == "#" {
		if arr, ok := root.([]interface{}); ok {
			return float64(len(arr)), true
		}
		if obj, ok := root.(map[string]interface{}); ok {
			return float64(len(obj)), true
		}
		return 0, false
	}

	cur := root
	parts := strings.Split(expr, ".")
	for _, part := range parts {
		if part == "#" {
			if arr, ok := cur.([]interface{}); ok {
				return float64(len(arr)), true
			}
			if obj, ok := cur.(map[string]interface{}); ok {
				return float64(len(obj)), true
			}
			return 0, false
		}
		switch node := cur.(type) {
		case map[string]interface{}:
			next, exists := node[part]
			if !exists {
				return 0, false
			}
			cur = next
		case []interface{}:
			idx, err := strconv.Atoi(part)
			if err != nil || idx < 0 || idx >= len(node) {
				return 0, false
			}
			cur = node[idx]
		default:
			return 0, false
		}
	}
	return toFloat64(cur)
}

func toFloat64(v interface{}) (float64, bool) {
	switch val := v.(type) {
	case float64:
		return val, true
	case int:
		return float64(val), true
	case int64:
		return float64(val), true
	case bool:
		if val {
			return 1, true
		}
		return 0, true
	case string:
		n, err := strconv.ParseFloat(strings.TrimSpace(val), 64)
		if err == nil {
			return n, true
		}
	}
	return 0, false
}

func runTCPTLSPlugin(m *PluginManifest) map[string]float64 {
	addr := strings.TrimSpace(renderTemplate(m.Collector.Address, m.Config))
	if addr == "" {
		return map[string]float64{"up": 0}
	}
	timeout := pluginTimeout(&m.Collector)
	start := time.Now()
	if m.Collector.TLS {
		serverName := strings.TrimSpace(renderTemplate(m.Collector.ServerName, m.Config))
		if serverName == "" {
			if host, _, err := net.SplitHostPort(addr); err == nil {
				serverName = host
			}
		}
		dialer := &net.Dialer{Timeout: timeout}
		conn, err := tls.DialWithDialer(dialer, "tcp", addr, &tls.Config{
			ServerName: serverName,
			MinVersion: tls.VersionTLS12,
		})
		latencyMs := float64(time.Since(start).Microseconds()) / 1000.0
		if err != nil {
			return map[string]float64{"up": 0, "latency_ms": latencyMs}
		}
		defer conn.Close()
		metrics := map[string]float64{"up": 1, "latency_ms": latencyMs}
		state := conn.ConnectionState()
		if len(state.PeerCertificates) > 0 {
			notAfter := state.PeerCertificates[0].NotAfter
			days := time.Until(notAfter).Hours() / 24.0
			metrics["cert_days_remaining"] = math.Round(days*10) / 10
		}
		return metrics
	}

	conn, err := net.DialTimeout("tcp", addr, timeout)
	latencyMs := float64(time.Since(start).Microseconds()) / 1000.0
	if err != nil {
		return map[string]float64{"up": 0, "latency_ms": latencyMs}
	}
	_ = conn.Close()
	return map[string]float64{"up": 1, "latency_ms": latencyMs}
}

func runExecPlugin(m *PluginManifest) map[string]float64 {
	if len(m.Collector.Command) == 0 {
		return nil
	}
	rendered := make([]string, len(m.Collector.Command))
	for i, arg := range m.Collector.Command {
		rendered[i] = renderTemplate(arg, m.Config)
	}
	ctx, cancel := context.WithTimeout(context.Background(), pluginTimeout(&m.Collector))
	defer cancel()

	cmd := exec.CommandContext(ctx, rendered[0], rendered[1:]...)
	out, err := cmd.Output()
	if err != nil {
		return map[string]float64{"up": 0}
	}
	text := strings.TrimSpace(string(out))
	if text == "" {
		return nil
	}

	// Accept JSON object {"temp_c": 61.2, "util_pct": 42}
	var obj map[string]interface{}
	if err := json.Unmarshal([]byte(text), &obj); err == nil {
		metrics := make(map[string]float64, len(obj))
		for k, v := range obj {
			if n, ok := toFloat64(v); ok {
				metrics[k] = n
			}
		}
		return metrics
	}

	// Or accept a single numeric scalar stdout
	if n, err := strconv.ParseFloat(text, 64); err == nil {
		return map[string]float64{"value": n}
	}
	return nil
}
