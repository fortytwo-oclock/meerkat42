package meshagent

import (
	"archive/zip"
	"bytes"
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

const (
	// Dedicated side-by-side MeshAgent identity matching deploy/meshcentral/entrypoint.sh.
	// Keeps OpenMeerkat Remote isolated from any pre-existing stock MeshCentral agent
	// ("Mesh Agent" on Windows / "meshagent" on Linux & macOS).
	CompanyName = "OpenMeerkat"
	ServiceName = "openmeerkat-mesh"
	DisplayName = "OpenMeerkat Remote"
	FileName    = "openmeerkat-mesh"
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

// BinaryPath returns the installed OpenMeerkat side-by-side MeshAgent binary path
// for the current OS. It intentionally ignores stock MeshAgent installations
// ("Mesh Agent" / "meshagent") so OpenMeerkat never collides with or hijacks an
// endpoint's pre-existing MeshCentral server connection.
func BinaryPath() string {
	candidates := candidatePathsForOS(runtime.GOOS)
	for _, p := range candidates {
		if info, err := os.Stat(p); err == nil && !info.IsDir() {
			return p
		}
	}
	if p, err := exec.LookPath(FileName); err == nil {
		return p
	}
	return ""
}

func candidatePaths() []string {
	return candidatePathsForOS(runtime.GOOS)
}

func candidatePathsForOS(goos string) []string {
	switch goos {
	case "windows":
		return []string{
			`C:\Program Files\` + CompanyName + `\` + ServiceName + `\` + FileName + `.exe`,
			`C:\Program Files (x86)\` + CompanyName + `\` + ServiceName + `\` + FileName + `.exe`,
			`C:\Program Files\` + CompanyName + `\` + ServiceName + `\MeshAgent.exe`,
			`C:\Program Files (x86)\` + CompanyName + `\` + ServiceName + `\MeshAgent.exe`,
		}
	case "darwin":
		return []string{
			"/usr/local/mesh_services/" + CompanyName + "/" + ServiceName + "/" + FileName,
			"/usr/local/mesh_services/" + CompanyName + "/" + ServiceName + "/meshagent",
		}
	default:
		return []string{
			"/usr/local/mesh_services/" + CompanyName + "/" + ServiceName + "/" + FileName,
			"/usr/local/mesh_services/" + CompanyName + "/" + ServiceName + "/meshagent",
			"/usr/local/mesh_daemons/" + CompanyName + "/" + ServiceName + "/" + FileName,
			"/usr/local/mesh_daemons/" + CompanyName + "/" + ServiceName + "/meshagent",
		}
	}
}

func installArgs(goos string) []string {
	args := []string{"-fullinstall"}
	if goos == "linux" {
		args = append(args, "--copy-msh=1")
	}
	return append(args,
		"--meshServiceName="+ServiceName,
		"--companyName="+CompanyName,
		"--displayName="+DisplayName,
	)
}

func uninstallArgs() []string {
	return []string{
		"-fulluninstall",
		"--meshServiceName=" + ServiceName,
	}
}

// resolveMacOSPkg returns a path to a .pkg ready for macOS `installer -pkg`.
// Recent MeshCentral releases wrap the customized macOS .pkg (and Uninstall.command)
// in a ZIP archive; older releases serve the raw .pkg directly.
func resolveMacOSPkg(downloadPath, tmpDir string) (string, error) {
	f, err := os.Open(downloadPath)
	if err != nil {
		return "", err
	}
	magic := make([]byte, 4)
	n, _ := io.ReadFull(f, magic)
	f.Close()

	if n < 4 || !bytes.Equal(magic, []byte{'P', 'K', 0x03, 0x04}) {
		return downloadPath, nil
	}

	zr, err := zip.OpenReader(downloadPath)
	if err != nil {
		return "", fmt.Errorf("failed to open macOS MeshAgent zip archive: %w", err)
	}
	defer zr.Close()

	for _, zf := range zr.File {
		if zf.FileInfo().IsDir() || !strings.HasSuffix(strings.ToLower(zf.Name), ".pkg") {
			continue
		}
		rc, err := zf.Open()
		if err != nil {
			return "", err
		}
		outPath := filepath.Join(tmpDir, filepath.Base(zf.Name))
		outFile, err := os.OpenFile(outPath, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0o644)
		if err != nil {
			rc.Close()
			return "", err
		}
		_, copyErr := io.Copy(outFile, io.LimitReader(rc, 64*1024*1024))
		rc.Close()
		closeErr := outFile.Close()
		if copyErr != nil {
			return "", copyErr
		}
		if closeErr != nil {
			return "", closeErr
		}
		return outPath, nil
	}
	return "", fmt.Errorf("macOS MeshAgent zip archive did not contain a .pkg installer")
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
		binPath := filepath.Join(tmpDir, FileName)
		mshPath := filepath.Join(tmpDir, FileName+".msh")
		if err := downloadToFile(ctx, fmt.Sprintf("%s/meshagents?id=%d", base, agentID), binPath, 0o755); err != nil {
			return nil, err
		}
		if err := downloadToFile(ctx, fmt.Sprintf("%s/meshsettings?id=%s", base, hexID), mshPath, 0o600); err != nil {
			return nil, err
		}
		cmd := exec.CommandContext(ctx, binPath, installArgs("linux")...)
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
		exePath := filepath.Join(tmpDir, FileName+".exe")
		dlURL := fmt.Sprintf("%s/meshagents?id=%d&meshid=%s&installflags=0", base, agentID, hexID)
		if err := downloadToFile(ctx, dlURL, exePath, 0o755); err != nil {
			return nil, err
		}
		out, err := exec.CommandContext(ctx, exePath, installArgs("windows")...).CombinedOutput()
		if err != nil {
			return nil, fmt.Errorf("meshagent.exe -fullinstall failed: %w (%s)", err, strings.TrimSpace(string(out)))
		}
	case "darwin":
		dlPath := filepath.Join(tmpDir, FileName+".pkg")
		dlURL := fmt.Sprintf("%s/meshagents?id=10005&meshid=%s&installflags=0", base, hexID)
		if err := downloadToFile(ctx, dlURL, dlPath, 0o644); err != nil {
			return nil, err
		}
		pkgPath, err := resolveMacOSPkg(dlPath, tmpDir)
		if err != nil {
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
		"service_name": ServiceName,
		"server_url":   base,
		"mesh_id_hex":  hexID,
		"mesh_node_id": nodeID,
		"os":           runtime.GOOS,
		"arch":         runtime.GOARCH,
	}, nil
}

// EnsureInstalled checks whether OpenMeerkat's dedicated side-by-side MeshAgent is
// already installed on this host and installs it into the tenant-isolated MeshCentral
// group if missing. Any pre-existing stock MeshCentral agent is left untouched.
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

// Uninstall cleanly removes OpenMeerkat's dedicated side-by-side MeshAgent service
// without affecting any pre-existing stock MeshCentral agent on the host.
func Uninstall(ctx context.Context) (map[string]interface{}, error) {
	bin := BinaryPath()
	if bin == "" {
		return map[string]interface{}{"uninstalled": true, "was_installed": false, "service_name": ServiceName}, nil
	}
	out, err := exec.CommandContext(ctx, bin, uninstallArgs()...).CombinedOutput()
	if err != nil {
		return nil, fmt.Errorf("meshagent -fulluninstall failed: %w (%s)", err, strings.TrimSpace(string(out)))
	}
	return map[string]interface{}{
		"uninstalled":   true,
		"was_installed": true,
		"service_name":  ServiceName,
		"output":        strings.TrimSpace(string(out)),
	}, nil
}
