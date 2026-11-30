package meshagent

import "testing"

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
