package meshagent

import (
	"context"
	"encoding/base64"
	"encoding/hex"
	"fmt"
	"io"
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
	meshHexRE = regexp.MustCompile(`^[0-9A-Fa-f]{64}$`)
	nodeHexRE = regexp.MustCompile(`^(?:0[xX])?[0-9A-Fa-f]{96}$`)
	nodeIDRE  = regexp.MustCompile(`^[A-Za-z0-9@$_=-]{8,128}$`)
)

// ValidateInstallParams enforces strict URL and MeshID validation to prevent
// command injection or pointing an agent at an arbitrary untrusted endpoint.
func ValidateInstallParams(serverURL, meshIDHex string) (string, string, error) {
	u := strings.TrimRight(strings.TrimSpace(serverURL), "/")
	if u == "" || len(u) > 256 {
		return "", "", fmt.Errorf("invalid MeshCentral server_url")
	}
	parsed, err := url.Parse(u)
	if err != nil || parsed.Host == "" {
		return "", "", fmt.Errorf("invalid MeshCentral server_url: %w", err)
	}
	isLocal := parsed.Scheme == "http" && (parsed.Hostname() == "localhost" || parsed.Hostname() == "127.0.0.1")
	if parsed.Scheme != "https" && !isLocal {
		return "", "", fmt.Errorf("server_url must use https://")
	}
	hexID := strings.ToUpper(strings.TrimSpace(meshIDHex))
	if !meshHexRE.MatchString(hexID) {
		return "", "", fmt.Errorf("mesh_id_hex must be a 64-character hex MeshID")
	}
	return u, hexID, nil
}

// BinaryPath returns the standard installed MeshAgent binary path for the current OS.
func BinaryPath() string {
	candidates := candidatePaths()
	for _, p := range candidates {
		if info, err := os.Stat(p); err == nil && !info.IsDir() {
			return p
		}
	}
	if p, err := exec.LookPath("meshagent"); err == nil {
		return p
	}
	return ""
}

func candidatePaths() []string {
	switch runtime.GOOS {
	case "windows":
		return []string{
			`C:\Program Files\Mesh Agent\MeshAgent.exe`,
			`C:\Program Files (x86)\Mesh Agent\MeshAgent.exe`,
		}
	case "darwin":
		return []string{
			"/usr/local/mesh_services/meshagent/meshagent",
			"/Library/Application Support/MeshAgent/meshagent",
		}
	default:
		return []string{
			"/usr/local/mesh_services/meshagent/meshagent",
			"/usr/local/bin/meshagent",
		}
	}
}

// DetectNodeID queries an installed MeshAgent for its MeshCentral node identifier.
// Returns empty string when MeshAgent is not installed on this device.
func DetectNodeID(ctx context.Context) string {
	bin := BinaryPath()
	if bin == "" {
		return ""
	}
	cctx, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	out, err := exec.CommandContext(cctx, bin, "-nodeid").Output()
	if err != nil {
		return ""
	}
	return ParseNodeIDOutput(string(out))
}

func normalizeNodeSuffix(s string) string {
	trimmed := strings.TrimPrefix(strings.TrimPrefix(s, "0x"), "0X")
	if len(trimmed) == 96 {
		if b, err := hex.DecodeString(trimmed); err == nil {
			b64 := base64.StdEncoding.EncodeToString(b)
			b64 = strings.ReplaceAll(b64, "+", "@")
			b64 = strings.ReplaceAll(b64, "/", "$")
			return b64
		}
	}
	return s
}

// ParseNodeIDOutput extracts a valid MeshCentral node ID from `meshagent -nodeid`
// and normalizes 96-char SHA-384 hex IDs to MeshCentral's canonical modified-base64
// (`+` -> `@`, `/` -> `$`) form.
func ParseNodeIDOutput(raw string) string {
	for _, line := range strings.Split(raw, "\n") {
		s := strings.TrimSpace(line)
		if s == "" {
			continue
		}
		if strings.HasPrefix(s, "node/") {
			parts := strings.Split(s, "/")
			if len(parts) == 3 && (nodeHexRE.MatchString(parts[2]) || nodeIDRE.MatchString(parts[2])) {
				return "node//" + normalizeNodeSuffix(parts[2])
			}
		}
		if nodeHexRE.MatchString(s) {
			return "node//" + normalizeNodeSuffix(s)
		}
		if nodeIDRE.MatchString(s) {
			return "node//" + s
		}
	}
	return ""
}

// LinuxAgentID maps Go's GOARCH to MeshCentral's official Linux binary agent ID.
func LinuxAgentID(goarch string) (int, error) {
	switch goarch {
	case "amd64":
		return 6, nil // Linux x86-64
	case "386":
		return 5, nil // Linux x86-32
	case "arm64":
		return 26, nil // Linux ARM64
	case "arm":
		return 25, nil // Linux ARMhf
	default:
		return 0, fmt.Errorf("unsupported Linux architecture for MeshAgent: %s", goarch)
	}
}

// WindowsAgentID maps Go's GOARCH to MeshCentral's official Windows binary agent ID.
func WindowsAgentID(goarch string) (int, error) {
	switch goarch {
	case "amd64":
		return 4, nil // Windows x64
	case "arm64":
		return 43, nil // Windows ARM64
	case "386":
		return 3, nil // Windows x86
	default:
		return 0, fmt.Errorf("unsupported Windows architecture for MeshAgent: %s", goarch)
	}
}

func downloadToFile(ctx context.Context, rawURL, dstPath string, mode os.FileMode) error {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, rawURL, nil)
	if err != nil {
		return err
	}
	client := &http.Client{Timeout: 90 * time.Second}
	resp, err := client.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("download %s failed with HTTP %d", rawURL, resp.StatusCode)
	}
	f, err := os.OpenFile(dstPath, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, mode)
	if err != nil {
		return err
	}
	defer f.Close()
	if _, err := io.Copy(f, io.LimitReader(resp.Body, 64*1024*1024)); err != nil {
		return err
	}
	return nil
}

// Install downloads the official MeshAgent binary and tenant-scoped .msh config
// from MeshCentral, installs the native background service, and returns the
// enrolled MeshCentral node ID.
func Install(ctx context.Context, serverURL, meshIDHex string) (map[string]interface{}, error) {
	base, hexID, err := ValidateInstallParams(serverURL, meshIDHex)
	if err != nil {
		return nil, err
	}

	tmpDir, err := os.MkdirTemp("", "omk-meshagent-*")
	if err != nil {
		return nil, err
	}
	defer os.RemoveAll(tmpDir)

	switch runtime.GOOS {
	case "linux":
		agentID, err := LinuxAgentID(runtime.GOARCH)
		if err != nil {
			return nil, err
		}
		binPath := filepath.Join(tmpDir, "meshagent")
		mshPath := filepath.Join(tmpDir, "meshagent.msh")
		if err := downloadToFile(ctx, fmt.Sprintf("%s/meshagents?id=%d", base, agentID), binPath, 0o755); err != nil {
			return nil, err
		}
		if err := downloadToFile(ctx, fmt.Sprintf("%s/meshsettings?id=%s", base, hexID), mshPath, 0o600); err != nil {
			return nil, err
		}
		cmd := exec.CommandContext(ctx, binPath, "-fullinstall")
		cmd.Dir = tmpDir
		out, err := cmd.CombinedOutput()
		if err != nil {
			return nil, fmt.Errorf("meshagent -fullinstall failed: %w (%s)", err, strings.TrimSpace(string(out)))
		}
	case "windows":
		agentID, err := WindowsAgentID(runtime.GOARCH)
		if err != nil {
			return nil, err
		}
		exePath := filepath.Join(tmpDir, "meshagent.exe")
		dlURL := fmt.Sprintf("%s/meshagents?id=%d&meshid=%s&installflags=0", base, agentID, hexID)
		if err := downloadToFile(ctx, dlURL, exePath, 0o755); err != nil {
			return nil, err
		}
		out, err := exec.CommandContext(ctx, exePath, "-fullinstall").CombinedOutput()
		if err != nil {
			return nil, fmt.Errorf("meshagent.exe -fullinstall failed: %w (%s)", err, strings.TrimSpace(string(out)))
		}
	case "darwin":
		pkgPath := filepath.Join(tmpDir, "meshagent.pkg")
		dlURL := fmt.Sprintf("%s/meshagents?id=10005&meshid=%s&installflags=0", base, hexID)
		if err := downloadToFile(ctx, dlURL, pkgPath, 0o644); err != nil {
			return nil, err
		}
		out, err := exec.CommandContext(ctx, "installer", "-pkg", pkgPath, "-target", "/").CombinedOutput()
		if err != nil {
			return nil, fmt.Errorf("macOS meshagent pkg install failed: %w (%s)", err, strings.TrimSpace(string(out)))
		}
	default:
		return nil, fmt.Errorf("automatic MeshAgent installation is not supported on %s", runtime.GOOS)
	}

	// Give the freshly installed service a moment to initialize its node ID
	time.Sleep(1500 * time.Millisecond)
	nodeID := DetectNodeID(ctx)
	return map[string]interface{}{
		"installed":    true,
		"server_url":   base,
		"mesh_id_hex":  hexID,
		"mesh_node_id": nodeID,
		"os":           runtime.GOOS,
		"arch":         runtime.GOARCH,
	}, nil
}

// EnsureInstalled checks whether MeshAgent is already installed on this host
// and installs it into the tenant-isolated MeshCentral group if missing.
func EnsureInstalled(ctx context.Context, serverURL, meshIDHex string) (string, bool, error) {
	if existing := DetectNodeID(ctx); existing != "" {
		return existing, false, nil
	}
	res, err := Install(ctx, serverURL, meshIDHex)
	if err != nil {
		return "", false, err
	}
	nodeID, _ := res["mesh_node_id"].(string)
	return nodeID, true, nil
}

// Uninstall cleanly removes the local MeshAgent service.
func Uninstall(ctx context.Context) (map[string]interface{}, error) {
	bin := BinaryPath()
	if bin == "" {
		return map[string]interface{}{"uninstalled": true, "was_installed": false}, nil
	}
	out, err := exec.CommandContext(ctx, bin, "-fulluninstall").CombinedOutput()
	if err != nil {
		return nil, fmt.Errorf("meshagent -fulluninstall failed: %w (%s)", err, strings.TrimSpace(string(out)))
	}
	return map[string]interface{}{
		"uninstalled":   true,
		"was_installed": true,
		"output":        strings.TrimSpace(string(out)),
	}, nil
}
