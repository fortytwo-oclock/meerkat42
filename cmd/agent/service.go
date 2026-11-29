package main

import (
	"bytes"
	"context"
	"encoding/xml"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"time"

	"control-plane/pkg/meshagent"
)

const defaultMeshServerURL = "https://remote.openmeerkat.com"

func isDir(path string) bool {
	info, err := os.Stat(path)
	return err == nil && info.IsDir()
}

func xmlEscape(s string) string {
	var buf bytes.Buffer
	_ = xml.EscapeText(&buf, []byte(s))
	return buf.String()
}

func sanitizeEnvValue(s string) string {
	return strings.NewReplacer("\r", "", "\n", "").Replace(s)
}

func renderEnvFile(hubURL, authToken, clientGroup, deviceClass, meshServerURL, meshIDHex string) string {
	var b strings.Builder
	fmt.Fprintf(&b, "HUB_URL=%s\n", sanitizeEnvValue(hubURL))
	fmt.Fprintf(&b, "AUTH_TOKEN=%s\n", sanitizeEnvValue(authToken))
	if strings.TrimSpace(clientGroup) != "" {
		fmt.Fprintf(&b, "CLIENT_GROUP=%s\n", sanitizeEnvValue(clientGroup))
	}
	fmt.Fprintf(&b, "DEVICE_CLASS=%s\n", sanitizeEnvValue(deviceClass))
	if strings.TrimSpace(meshIDHex) != "" {
		srv := strings.TrimSpace(meshServerURL)
		if srv == "" {
			srv = defaultMeshServerURL
		}
		fmt.Fprintf(&b, "MESH_SERVER_URL=%s\n", sanitizeEnvValue(srv))
		fmt.Fprintf(&b, "MESH_ID_HEX=%s\n", sanitizeEnvValue(meshIDHex))
	}
	return b.String()
}

func renderServiceDefinition(binPath, hubURL, authToken, clientGroup, deviceClass, meshServerURL, meshIDHex string) (string, string) {
	hubURL = sanitizeEnvValue(hubURL)
	authToken = sanitizeEnvValue(authToken)
	clientGroup = sanitizeEnvValue(clientGroup)
	deviceClass = sanitizeEnvValue(deviceClass)
	meshServerURL = sanitizeEnvValue(meshServerURL)
	meshIDHex = sanitizeEnvValue(meshIDHex)
	if meshIDHex != "" && meshServerURL == "" {
		meshServerURL = defaultMeshServerURL
	}

	switch runtime.GOOS {
	case "darwin":
		extraEnv := ""
		if clientGroup != "" {
			extraEnv += fmt.Sprintf("    <key>CLIENT_GROUP</key>\n    <string>%s</string>\n", xmlEscape(clientGroup))
		}
		if meshIDHex != "" {
			extraEnv += fmt.Sprintf(
				"    <key>MESH_SERVER_URL</key>\n    <string>%s</string>\n    <key>MESH_ID_HEX</key>\n    <string>%s</string>\n",
				xmlEscape(meshServerURL),
				xmlEscape(meshIDHex),
			)
		}
		plist := fmt.Sprintf(`<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.meerkat42.agent</string>
  <key>ProgramArguments</key>
  <array>
    <string>%s</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>HUB_URL</key>
    <string>%s</string>
    <key>AUTH_TOKEN</key>
    <string>%s</string>
    <key>DEVICE_CLASS</key>
    <string>%s</string>
%s  </dict>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>/var/log/meerkat42-agent.log</string>
  <key>StandardErrorPath</key>
  <string>/var/log/meerkat42-agent.err.log</string>
</dict>
</plist>
`, xmlEscape(binPath), xmlEscape(hubURL), xmlEscape(authToken), xmlEscape(deviceClass), extraEnv)
		return "/Library/LaunchDaemons/com.meerkat42.agent.plist", plist
	case "windows":
		var psLines []string
		psLines = append(psLines,
			"$RegPath = 'HKLM:\\SOFTWARE\\OpenMeerkat\\Agent'",
			"New-Item -Path $RegPath -Force | Out-Null",
			fmt.Sprintf("Set-ItemProperty -Path $RegPath -Name 'HubURL' -Value '%s'", strings.ReplaceAll(hubURL, "'", "''")),
			fmt.Sprintf("Set-ItemProperty -Path $RegPath -Name 'AuthToken' -Value '%s'", strings.ReplaceAll(authToken, "'", "''")),
			fmt.Sprintf("Set-ItemProperty -Path $RegPath -Name 'DeviceClass' -Value '%s'", strings.ReplaceAll(deviceClass, "'", "''")),
		)
		if clientGroup != "" {
			psLines = append(psLines, fmt.Sprintf("Set-ItemProperty -Path $RegPath -Name 'ClientGroup' -Value '%s'", strings.ReplaceAll(clientGroup, "'", "''")))
		}
		if meshIDHex != "" {
			psLines = append(psLines,
				fmt.Sprintf("Set-ItemProperty -Path $RegPath -Name 'MeshServerURL' -Value '%s'", strings.ReplaceAll(meshServerURL, "'", "''")),
				fmt.Sprintf("Set-ItemProperty -Path $RegPath -Name 'MeshIDHex' -Value '%s'", strings.ReplaceAll(meshIDHex, "'", "''")),
			)
		}
		psLines = append(psLines,
			fmt.Sprintf("New-Service -Name 'OpenMeerkatAgent' -BinaryPathName '\"%s\"' -DisplayName 'OpenMeerkat Edge Monitoring Agent' -StartupType Automatic", strings.ReplaceAll(binPath, "'", "''")),
			"Start-Service -Name 'OpenMeerkatAgent'",
		)
		return "OpenMeerkatAgent (Windows Service)", strings.Join(psLines, "\n") + "\n"
	default:
		// Secrets live in a separate 0600 EnvironmentFile, never in the 0644 unit file.
		unit := fmt.Sprintf(`[Unit]
Description=Meerkat42 Edge Monitoring Agent
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
EnvironmentFile=/etc/meerkat42-agent.env
ExecStart=%s
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
`, binPath)
		return "/etc/systemd/system/meerkat42-agent.service", unit
	}
}

func runServiceCommand(args []string) error {
	if len(args) == 0 {
		return fmt.Errorf("usage: agent service <render|install|uninstall>")
	}
	sub := strings.ToLower(args[0])
	exePath, err := os.Executable()
	if err != nil {
		exePath = "/usr/local/bin/meerkat42-agent"
	} else if resolved, err := filepath.EvalSymlinks(exePath); err == nil {
		exePath = resolved
	}
	hubURL := getEnv("HUB_URL", "wss://hub.example.com/api/v1/agent/stream")
	authToken := getEnv("AUTH_TOKEN", "<your-enrollment-token>")
	clientGroup := getEnv("CLIENT_GROUP", "default")
	deviceClass := getEnv("DEVICE_CLASS", "server")
	if runtime.GOOS == "darwin" || runtime.GOOS == "windows" {
		deviceClass = getEnv("DEVICE_CLASS", "workstation")
	}
	meshIDHex := strings.TrimSpace(os.Getenv("MESH_ID_HEX"))
	meshServerURL := strings.TrimSpace(os.Getenv("MESH_SERVER_URL"))
	if meshIDHex != "" && meshServerURL == "" {
		meshServerURL = defaultMeshServerURL
	}

	destPath, body := renderServiceDefinition(exePath, hubURL, authToken, clientGroup, deviceClass, meshServerURL, meshIDHex)

	switch sub {
	case "render":
		fmt.Printf("# Target: %s\n%s", destPath, body)
		if runtime.GOOS == "linux" {
			fmt.Printf("\n# EnvironmentFile (/etc/meerkat42-agent.env, mode 0600):\n%s",
				renderEnvFile(hubURL, authToken, clientGroup, deviceClass, meshServerURL, meshIDHex))
		}
		return nil
	case "install":
		switch runtime.GOOS {
		case "linux":
			const envPath = "/etc/meerkat42-agent.env"
			envContent := renderEnvFile(hubURL, authToken, clientGroup, deviceClass, meshServerURL, meshIDHex)
			if err := os.WriteFile(envPath, []byte(envContent), 0o600); err != nil {
				return fmt.Errorf("write %s (run as root): %w", envPath, err)
			}
			if _, err := exec.LookPath("systemctl"); err == nil && isDir("/run/systemd/system") {
				if err := os.WriteFile(destPath, []byte(body), 0o644); err != nil {
					return fmt.Errorf("write %s (run as root): %w", destPath, err)
				}
				_ = exec.Command("systemctl", "daemon-reload").Run()
				if err := exec.Command("systemctl", "enable", "--now", "meerkat42-agent.service").Run(); err != nil {
					return fmt.Errorf("systemctl enable failed: %w", err)
				}
				fmt.Printf("Installed systemd service %s (secrets in %s, mode 0600)\n", destPath, envPath)
			} else if _, err := exec.LookPath("rc-update"); err == nil {
				// Alpine Linux / Gentoo (OpenRC)
				const rcPath = "/etc/init.d/meerkat42-agent"
				rcScript := fmt.Sprintf(`#!/sbin/openrc-run
name="meerkat42-agent"
description="OpenMeerkat Edge Monitoring Agent"
command="%s"
command_background=true
pidfile="/run/${RC_SVCNAME}.pid"
output_log="/var/log/meerkat42-agent.log"
error_log="/var/log/meerkat42-agent.err.log"

depend() {
	need net
}

start_pre() {
	if [ -f /etc/meerkat42-agent.env ]; then
		set -a
		. /etc/meerkat42-agent.env
		set +a
	fi
}
`, exePath)
				if err := os.WriteFile(rcPath, []byte(rcScript), 0o755); err != nil {
					return fmt.Errorf("write %s (run as root): %w", rcPath, err)
				}
				_ = exec.Command("rc-update", "add", "meerkat42-agent", "default").Run()
				if err := exec.Command("rc-service", "meerkat42-agent", "restart").Run(); err != nil {
					return fmt.Errorf("rc-service start failed: %w", err)
				}
				fmt.Printf("Installed OpenRC service %s (secrets in %s, mode 0600)\n", rcPath, envPath)
			} else {
				// Generic SysVinit / container / minimal Linux fallback
				const initPath = "/etc/init.d/meerkat42-agent"
				initScript := fmt.Sprintf(`#!/bin/sh
### BEGIN INIT INFO
# Provides:          meerkat42-agent
# Required-Start:    $network $remote_fs
# Required-Stop:     $network $remote_fs
# Default-Start:     2 3 4 5
# Default-Stop:      0 1 6
# Short-Description: OpenMeerkat Edge Monitoring Agent
### END INIT INFO
set -e
[ -f /etc/meerkat42-agent.env ] && set -a && . /etc/meerkat42-agent.env && set +a
case "$1" in
  start) nohup "%s" >>/var/log/meerkat42-agent.log 2>&1 & echo $! > /var/run/meerkat42-agent.pid ;;
  stop) [ -f /var/run/meerkat42-agent.pid ] && kill "$(cat /var/run/meerkat42-agent.pid)" 2>/dev/null || true ;;
  restart) "$0" stop; sleep 1; "$0" start ;;
  *) echo "Usage: $0 {start|stop|restart}"; exit 1 ;;
esac
`, exePath)
				if err := os.WriteFile(initPath, []byte(initScript), 0o755); err != nil {
					return fmt.Errorf("write %s (run as root): %w", initPath, err)
				}
				_ = exec.Command(initPath, "restart").Run()
				fmt.Printf("Installed SysVinit script %s (secrets in %s, mode 0600)\n", initPath, envPath)
			}
			if meshIDHex != "" {
				ctx, cancel := context.WithTimeout(context.Background(), 150*time.Second)
				defer cancel()
				nodeID, installed, mErr := meshagent.EnsureInstalled(ctx, meshServerURL, meshIDHex)
				if mErr != nil {
					fmt.Fprintf(os.Stderr, "[MeshAgent] Warning: bundled MeshAgent install failed (agent will retry on startup): %v\n", mErr)
				} else if installed {
					fmt.Printf("Installed bundled MeshCentral Remote Agent (node=%s)\n", nodeID)
				} else {
					fmt.Printf("MeshCentral Remote Agent already present (node=%s)\n", nodeID)
				}
			}
			return nil
		case "darwin":
			if err := os.WriteFile(destPath, []byte(body), 0o600); err != nil {
				return fmt.Errorf("write %s (run with sudo): %w", destPath, err)
			}
			_ = exec.Command("launchctl", "unload", destPath).Run()
			if err := exec.Command("launchctl", "load", "-w", destPath).Run(); err != nil {
				return fmt.Errorf("launchctl load failed: %w", err)
			}
			fmt.Printf("Installed and loaded %s\n", destPath)
			if meshIDHex != "" {
				ctx, cancel := context.WithTimeout(context.Background(), 150*time.Second)
				defer cancel()
				nodeID, installed, mErr := meshagent.EnsureInstalled(ctx, meshServerURL, meshIDHex)
				if mErr != nil {
					fmt.Fprintf(os.Stderr, "[MeshAgent] Warning: bundled MeshAgent install failed: %v\n", mErr)
				} else if installed {
					fmt.Printf("Installed bundled MeshCentral Remote Agent (node=%s)\n", nodeID)
				}
			}
			return nil
		default:
			fmt.Printf("Run the following PowerShell snippet as Administrator:\n\n%s\n", body)
			return nil
		}
	case "uninstall":
		withMesh := false
		for _, a := range args[1:] {
			if a == "--with-meshagent" {
				withMesh = true
			}
		}
		if withMesh {
			ctx, cancel := context.WithTimeout(context.Background(), 90*time.Second)
			defer cancel()
			if _, err := meshagent.Uninstall(ctx); err != nil {
				fmt.Fprintf(os.Stderr, "[MeshAgent] Warning: uninstall failed: %v\n", err)
			} else {
				fmt.Println("Uninstalled MeshCentral Remote Agent")
			}
		}
		switch runtime.GOOS {
		case "linux":
			_ = exec.Command("systemctl", "disable", "--now", "meerkat42-agent.service").Run()
			_ = os.Remove(destPath)
			_ = exec.Command("systemctl", "daemon-reload").Run()
			fmt.Printf("Removed %s (kept /etc/meerkat42-agent.env)\n", destPath)
			return nil
		case "darwin":
			_ = exec.Command("launchctl", "unload", "-w", destPath).Run()
			_ = os.Remove(destPath)
			fmt.Printf("Removed %s\n", destPath)
			return nil
		default:
			fmt.Println(`Run as Administrator: Stop-Service OpenMeerkatAgent; sc.exe delete OpenMeerkatAgent`)
			return nil
		}
	default:
		return fmt.Errorf("unknown service subcommand %q (expected render, install, uninstall)", sub)
	}
}
