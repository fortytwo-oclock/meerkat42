package meshagent

import (
	"archive/zip"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestValidateInstallParams(t *testing.T) {
	validHex := "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
	u, hex, err := ValidateInstallParams("https://remote.openmeerkat.com/", validHex)
	if err != nil {
		t.Fatalf("expected valid params, got error: %v", err)
	}
	if u != "https://remote.openmeerkat.com" {
		t.Fatalf("unexpected url: %q", u)
	}
	if hex != "0123456789ABCDEF0123456789ABCDEF0123456789ABCDEF0123456789ABCDEF" {
		t.Fatalf("unexpected uppercase hex: %q", hex)
	}

	if _, _, err := ValidateInstallParams("http://evil.example.com", validHex); err == nil {
		t.Fatal("expected non-HTTPS remote URL to be rejected")
	}
	if _, _, err := ValidateInstallParams("https://remote.openmeerkat.com", "not-valid-hex;rm -rf /"); err == nil {
		t.Fatal("expected malformed mesh_id_hex to be rejected")
	}
}

func TestParseNodeIDOutput(t *testing.T) {
	got := ParseNodeIDOutput("  abcDEF123456@$xyz_== \n")
	if got != "node//abcDEF123456@$xyz_==" {
		t.Fatalf("unexpected parsed node ID: %q", got)
	}
	got2 := ParseNodeIDOutput("node//AlreadyPrefixed12345")
	if got2 != "node//AlreadyPrefixed12345" {
		t.Fatalf("unexpected already-prefixed node ID: %q", got2)
	}
	// 48 bytes (96 hex chars) with bytes that produce '+' and '/' in standard base64
	hex96 := "fbfbffff" + "00112233445566778899aabbccddeeff" + "00112233445566778899aabbccddeeff" + "00112233445566778899aabb"
	gotHex := ParseNodeIDOutput(hex96 + "\n")
	if len(gotHex) != len("node//")+64 {
		t.Fatalf("expected canonical 64-char base64 suffix, got %q (len=%d)", gotHex, len(gotHex))
	}
	if gotHex[6:10] != "@$v$" {
		t.Fatalf("expected modified base64 (@/$) prefix, got %q", gotHex)
	}
	if got3 := ParseNodeIDOutput("error: invalid output with spaces"); got3 != "" {
		t.Fatalf("expected empty on invalid output, got %q", got3)
	}
}

func TestLinuxAgentID(t *testing.T) {
	id, err := LinuxAgentID("amd64")
	if err != nil || id != 6 {
		t.Fatalf("expected amd64 -> 6, got %d (%v)", id, err)
	}
	id, err = LinuxAgentID("arm64")
	if err != nil || id != 26 {
		t.Fatalf("expected arm64 -> 26, got %d (%v)", id, err)
	}
	if _, err := LinuxAgentID("mips64"); err == nil {
		t.Fatal("expected unsupported arch error")
	}
}

func TestWindowsAgentID(t *testing.T) {
	id, err := WindowsAgentID("amd64")
	if err != nil || id != 4 {
		t.Fatalf("expected amd64 -> 4, got %d (%v)", id, err)
	}
	id, err = WindowsAgentID("arm64")
	if err != nil || id != 43 {
		t.Fatalf("expected arm64 -> 43, got %d (%v)", id, err)
	}
	id, err = WindowsAgentID("386")
	if err != nil || id != 3 {
		t.Fatalf("expected 386 -> 3, got %d (%v)", id, err)
	}
	if _, err := WindowsAgentID("riscv64"); err == nil {
		t.Fatal("expected unsupported windows arch error")
	}
}

func TestSideBySideCandidatePathsExcludeStockMeshAgent(t *testing.T) {
	for _, goos := range []string{"windows", "darwin", "linux"} {
		paths := candidatePathsForOS(goos)
		if len(paths) == 0 {
			t.Fatalf("expected non-empty candidate paths for %s", goos)
		}
		for _, p := range paths {
			if !strings.Contains(p, CompanyName) || !strings.Contains(p, ServiceName) {
				t.Fatalf("candidate path %q for %s must stay scoped to %s/%s", p, goos, CompanyName, ServiceName)
			}
			if strings.Contains(p, `Program Files\Mesh Agent`) || strings.Contains(p, "/usr/local/mesh_services/meshagent/") {
				t.Fatalf("candidate path %q for %s collides with stock MeshAgent", p, goos)
			}
		}
	}
}

func TestSideBySideInstallAndUninstallArgs(t *testing.T) {
	winArgs := strings.Join(installArgs("windows"), " ")
	for _, want := range []string{"-fullinstall", "--meshServiceName=" + ServiceName, "--companyName=" + CompanyName, "--displayName=" + DisplayName} {
		if !strings.Contains(winArgs, want) {
			t.Fatalf("windows installArgs missing %q: %s", want, winArgs)
		}
	}

	linArgs := strings.Join(installArgs("linux"), " ")
	if !strings.Contains(linArgs, "--copy-msh=1") || !strings.Contains(linArgs, "--meshServiceName="+ServiceName) {
		t.Fatalf("linux installArgs unexpected: %s", linArgs)
	}

	unArgs := strings.Join(uninstallArgs(), " ")
	if !strings.Contains(unArgs, "-fulluninstall") || !strings.Contains(unArgs, "--meshServiceName="+ServiceName) {
		t.Fatalf("uninstallArgs unexpected: %s", unArgs)
	}
}

func TestResolveMacOSPkgHandlesRawAndZip(t *testing.T) {
	tmp := t.TempDir()

	rawPkg := filepath.Join(tmp, "direct.pkg")
	if err := os.WriteFile(rawPkg, []byte("xar!dummy-pkg"), 0o644); err != nil {
		t.Fatal(err)
	}
	gotRaw, err := resolveMacOSPkg(rawPkg, tmp)
	if err != nil || gotRaw != rawPkg {
		t.Fatalf("expected raw pkg path %q, got %q (err=%v)", rawPkg, gotRaw, err)
	}

	zipPath := filepath.Join(tmp, "bundle.zip")
	zf, err := os.Create(zipPath)
	if err != nil {
		t.Fatal(err)
	}
	zw := zip.NewWriter(zf)
	w1, _ := zw.Create("Uninstall.command")
	_, _ = w1.Write([]byte("#!/bin/sh\n"))
	w2, _ := zw.Create("openmeerkat-mesh.pkg")
	_, _ = w2.Write([]byte("xar!extracted-pkg"))
	if err := zw.Close(); err != nil {
		t.Fatal(err)
	}
	zf.Close()

	gotZip, err := resolveMacOSPkg(zipPath, tmp)
	if err != nil {
		t.Fatalf("resolveMacOSPkg zip failed: %v", err)
	}
	if filepath.Base(gotZip) != "openmeerkat-mesh.pkg" {
		t.Fatalf("expected extracted pkg name openmeerkat-mesh.pkg, got %q", gotZip)
	}
	data, err := os.ReadFile(gotZip)
	if err != nil || string(data) != "xar!extracted-pkg" {
		t.Fatalf("unexpected extracted pkg contents: %q (%v)", string(data), err)
	}
}
