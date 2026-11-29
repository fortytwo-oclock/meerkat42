//go:build windows

package main

import (
	"log"
	"os"
	"strconv"
	"strings"

	"golang.org/x/sys/windows/registry"
)

// applyPlatformConfigDefaults reads enterprise GPO / Intune / MSI configuration
// from Windows Registry (HKLM\SOFTWARE\Policies\Meerkat42, falling back to
// HKLM\SOFTWARE\OpenMeerkat\Agent) whenever the corresponding environment
// variable is not already set.
func applyPlatformConfigDefaults() {
	keys := []string{
		`SOFTWARE\Policies\Meerkat42`,
		`SOFTWARE\OpenMeerkat\Agent`,
	}

	readStr := func(name string) string {
		for _, subkey := range keys {
			k, err := registry.OpenKey(registry.LOCAL_MACHINE, subkey, registry.QUERY_VALUE)
			if err != nil {
				continue
			}
			val, _, err := k.GetStringValue(name)
			_ = k.Close()
			if err == nil && strings.TrimSpace(val) != "" {
				return strings.TrimSpace(val)
			}
		}
		return ""
	}

	readInt := func(name string) string {
		for _, subkey := range keys {
			k, err := registry.OpenKey(registry.LOCAL_MACHINE, subkey, registry.QUERY_VALUE)
			if err != nil {
				continue
			}
			if val, _, err := k.GetIntegerValue(name); err == nil && val > 0 {
				_ = k.Close()
				return strconv.FormatUint(val, 10)
			}
			if sval, _, err := k.GetStringValue(name); err == nil && strings.TrimSpace(sval) != "" {
				_ = k.Close()
				return strings.TrimSpace(sval)
			}
			_ = k.Close()
		}
		return ""
	}

	setIfUnset := func(envKey, val string) {
		if os.Getenv(envKey) == "" && val != "" {
			_ = os.Setenv(envKey, val)
		}
	}

	hubURL := readStr("HubURL")
	setIfUnset("HUB_URL", hubURL)

	// Support either AuthToken or EnrollToken (matching the desktop app GPO schema).
	token := readStr("AuthToken")
	if token == "" {
		token = readStr("EnrollToken")
	}
	setIfUnset("AUTH_TOKEN", token)

	setIfUnset("CLIENT_GROUP", readStr("ClientGroup"))
	setIfUnset("NODE_ID", readStr("NodeID"))
	setIfUnset("PUSH_INTERVAL_SEC", readInt("PushIntervalSec"))
	setIfUnset("MESH_SERVER_URL", readStr("MeshServerURL"))
	setIfUnset("MESH_ID_HEX", readStr("MeshIDHex"))

	if hubURL != "" {
		log.Printf("[Policy] Loaded Windows Registry configuration (HubURL=%s)", hubURL)
	}
}
