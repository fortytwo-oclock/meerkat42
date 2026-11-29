package main

import (
	"context"
	"fmt"
	"log"
	"math"
	"os"
	"runtime"
	"strconv"
	"strings"
	"time"

	"control-plane/pkg/diagnostics"
	"control-plane/pkg/dockerctl"
	"control-plane/pkg/meshagent"
	"control-plane/pkg/proxmox"
	"control-plane/pkg/selfupdate"
	"control-plane/pkg/telemetry"
	"control-plane/pkg/tunnel"
	"control-plane/pkg/vault"
)

func getEnv(key, defaultVal string) string {
	if val := os.Getenv(key); val != "" {
		return val
	}
	return defaultVal
}

// buildCommandHandler wires the downstream HubCommand actions the agent supports.
func buildCommandHandler(proxmoxClient *proxmox.Client, dockerClient *dockerctl.Client) tunnel.CommandHandler {
	return func(action string, payload map[string]interface{}) (interface{}, error) {
		switch action {
		case "request_config_backup":
			keyB64 := os.Getenv("VAULT_KEY")
			if keyB64 == "" {
				return nil, fmt.Errorf("VAULT_KEY not configured on this agent")
			}
			roots := vault.SplitPaths(getEnv("VAULT_PATHS", "/host/compose"))
			maxBytes := 5 * 1024 * 1024
			if v := os.Getenv("VAULT_MAX_BYTES"); v != "" {
				if n, err := strconv.Atoi(v); err == nil && n > 0 {
					maxBytes = n
				}
			}
			log.Printf("[Vault] Config backup requested; scanning %v", roots)
			res, err := vault.Backup(roots, keyB64, maxBytes)
			if err != nil {
				return nil, err
			}
			log.Printf("[Vault] Encrypted %d file(s) for hub storage", len(res.Files))
			return res, nil
		case "ping":
			return map[string]string{"pong": "ok"}, nil
		case "proxmox_start", "proxmox_shutdown", "proxmox_reboot":
			if proxmoxClient == nil {
				return nil, fmt.Errorf("Proxmox integration is not configured on this agent")
			}
			node, nodeOK := payload["node"].(string)
			guestType, typeOK := payload["guest_type"].(string)
			vmidRaw, vmidOK := payload["vmid"].(float64)
			if !nodeOK || !typeOK || !vmidOK || math.IsNaN(vmidRaw) || math.IsInf(vmidRaw, 0) ||
				vmidRaw < 100 || vmidRaw > 999999999 || vmidRaw != math.Trunc(vmidRaw) {
				return nil, fmt.Errorf("node, guest_type, and integer vmid are required")
			}
			op := strings.TrimPrefix(action, "proxmox_")
			upid, err := proxmoxClient.GuestAction(node, guestType, int(vmidRaw), op)
			if err != nil {
				return nil, err
			}
			return map[string]string{"task_id": upid}, nil
		case "docker_pull_image":
			if dockerClient == nil {
				return nil, fmt.Errorf("Docker update management is not configured on this agent")
			}
			image, ok := payload["image"].(string)
			if !ok {
				return nil, fmt.Errorf("image is required")
			}
			status, err := dockerClient.Pull(image)
			if err != nil {
				return nil, err
			}
			return map[string]string{"image": image, "status": status}, nil
		case "docker_restart_container", "docker_stop_container", "docker_update_container":
			if dockerClient == nil {
				return nil, fmt.Errorf("Docker remote management is not configured on this agent")
			}
			container, ok := payload["container"].(string)
			if !ok {
				return nil, fmt.Errorf("container is required")
			}
			var status string
			var err error
			if action == "docker_restart_container" {
				status, err = dockerClient.Restart(container)
			} else if action == "docker_update_container" {
				status, err = dockerClient.UpdateAndRecreate(container)
			} else {
				status, err = dockerClient.Stop(container)
			}
			if err != nil {
				return nil, err
			}
			return map[string]string{"container": container, "status": status}, nil
		case "diagnostic_run":
			if len(payload) != 1 {
				return nil, fmt.Errorf("diagnostic payload has unexpected fields")
			}
			name, ok := payload["diagnostic"].(string)
			if !ok {
				return nil, fmt.Errorf("diagnostic is required")
			}
			output, err := diagnostics.Run(name)
			if err != nil {
				return nil, err
			}
			return map[string]string{"diagnostic": name, "output": output}, nil
		case "meshagent_install":
			serverURL, _ := payload["server_url"].(string)
			meshIDHex, _ := payload["mesh_id_hex"].(string)
			ctx, cancel := context.WithTimeout(context.Background(), 150*time.Second)
			defer cancel()
			log.Printf("[MeshAgent] Installing remote access agent from %s", serverURL)
			return meshagent.Install(ctx, serverURL, meshIDHex)
		case "meshagent_uninstall":
			ctx, cancel := context.WithTimeout(context.Background(), 90*time.Second)
			defer cancel()
			log.Printf("[MeshAgent] Uninstalling remote access agent")
			return meshagent.Uninstall(ctx)
		case "agent_update":
			version, _ := payload["version"].(string)
			downloadURL, _ := payload["download_url"].(string)
			sha256Hex, _ := payload["sha256"].(string)
			restart := true
			if r, ok := payload["restart"].(bool); ok {
				restart = r
			}
			ctx, cancel := context.WithTimeout(context.Background(), 150*time.Second)
			defer cancel()
			log.Printf("[SelfUpdate] Applying Hub-pushed update to %s from %s", version, downloadURL)
			return selfupdate.Apply(ctx, telemetry.AgentVersion, selfupdate.Params{
				Version:     version,
				DownloadURL: downloadURL,
				SHA256:      sha256Hex,
				Restart:     restart,
			}, nil)
		default:
			return nil, fmt.Errorf("unsupported action %q", action)
		}
	}
}

func normalizeHubWSURL(raw string) string {
	u := strings.TrimSpace(raw)
	if u == "" {
		return "ws://localhost:8080/api/v1/agent/stream"
	}
	lower := strings.ToLower(u)
	if strings.HasPrefix(lower, "https://") {
		u = "wss://" + u[len("https://"):]
	} else if strings.HasPrefix(lower, "http://") {
		u = "ws://" + u[len("http://"):]
	}
	if !strings.Contains(strings.ToLower(u), "/api/v1/agent/stream") {
		u = strings.TrimRight(u, "/") + "/api/v1/agent/stream"
	}
	return u
}

func main() {
	if len(os.Args) > 1 {
		switch strings.ToLower(os.Args[1]) {
		case "version", "--version", "-v":
			fmt.Printf("meerkat42-agent %s (%s/%s, platform=%s, default_class=%s)\n",
				telemetry.AgentVersion, runtime.GOOS, runtime.GOARCH,
				telemetry.NormalizedPlatform(), telemetry.DefaultDeviceClass())
			return
		case "service":
			if err := runServiceCommand(os.Args[2:]); err != nil {
				log.Fatalf("[Service] %v", err)
			}
			return
		case "meshagent":
			if err := runMeshAgentCommand(os.Args[2:]); err != nil {
				log.Fatalf("[MeshAgent] %v", err)
			}
			return
		}
	}

	selfupdate.CleanupPreviousBinary()
	applyPlatformConfigDefaults()

	log.Printf("=== Starting OpenMeerkat Edge Agent (%s, %s/%s) ===",
		telemetry.AgentVersion, telemetry.NormalizedPlatform(), runtime.GOARCH)

	hubURL := normalizeHubWSURL(getEnv("HUB_URL", "ws://localhost:8080/api/v1/agent/stream"))
	nodeID := getEnv("NODE_ID", "")
	if nodeID == "" {
		host, err := os.Hostname()
		if err != nil {
			nodeID = "node-unknown"
		} else {
			nodeID = host
		}
	}
	authToken := getEnv("AUTH_TOKEN", "secret-agent-token-demo")
	clientGroup := getEnv("CLIENT_GROUP", "default")

	intervalSec := 10
	if secStr := os.Getenv("PUSH_INTERVAL_SEC"); secStr != "" {
		if s, err := strconv.Atoi(secStr); err == nil && s > 0 {
			intervalSec = s
		}
	}

	log.Printf("[Init] Node ID:      %s", nodeID)
	log.Printf("[Init] Device Class: %s (%s/%s)", telemetry.DefaultDeviceClass(), telemetry.NormalizedPlatform(), runtime.GOARCH)
	log.Printf("[Init] Target Hub:   %s", hubURL)
	log.Printf("[Init] Client Group: %s", clientGroup)
	log.Printf("[Init] Push Cadence: Every %d seconds", intervalSec)

	meshIDHex := strings.TrimSpace(os.Getenv("MESH_ID_HEX"))
	meshServerURL := strings.TrimSpace(getEnv("MESH_SERVER_URL", defaultMeshServerURL))

	proxmoxClient, err := proxmox.NewFromEnv()
	if err != nil {
		log.Printf("[Proxmox] Remote actions disabled: %v", err)
	}
	collector := telemetry.NewCollector(proxmoxClient)
	dockerClient, err := dockerctl.NewFromEnv()
	if err != nil {
		log.Printf("[Docker] Update management disabled: %v", err)
	}

	cfg := tunnel.Config{
		HubURL:         hubURL,
		NodeID:         nodeID,
		Hostname:       collector.Hostname(),
		Platform:       telemetry.NormalizedPlatform(),
		DeviceClass:    telemetry.DefaultDeviceClass(),
		Arch:           runtime.GOARCH,
		AuthToken:      authToken,
		ClientGroup:    clientGroup,
		Hardware:       collector.HardwareInfo(),
		PushInterval:   time.Duration(intervalSec) * time.Second,
		CommandHandler: buildCommandHandler(proxmoxClient, dockerClient),
	}

	client := tunnel.NewClient(cfg, collector)

	runWithLifecycle(func(ctx context.Context) {
		if meshIDHex != "" {
			go func() {
				installCtx, cancel := context.WithTimeout(ctx, 150*time.Second)
				defer cancel()
				meshNode, installed, mErr := meshagent.EnsureInstalled(installCtx, meshServerURL, meshIDHex)
				if mErr != nil {
					log.Printf("[MeshAgent] Auto-bootstrap failed (will remain optional): %v", mErr)
				} else if installed {
					log.Printf("[MeshAgent] Auto-installed tenant-isolated remote agent (node=%s)", meshNode)
				} else {
					log.Printf("[MeshAgent] Detected existing remote agent (node=%s)", meshNode)
				}
			}()
		}
		go func() {
			<-ctx.Done()
			client.Stop()
		}()
		client.Start(ctx)
	})
	log.Println("[Agent] Process exited cleanly.")
}

func runMeshAgentCommand(args []string) error {
	if len(args) == 0 {
		return fmt.Errorf("usage: meerkat-agent meshagent <status|install|uninstall>")
	}
	switch strings.ToLower(args[0]) {
	case "status":
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		bin := meshagent.BinaryPath()
		nodeID := meshagent.DetectNodeID(ctx)
		if bin == "" {
			fmt.Println("MeshAgent: not installed")
			return nil
		}
		fmt.Printf("MeshAgent: installed (%s)\nNode ID: %s\n", bin, nodeID)
		return nil
	case "install":
		applyPlatformConfigDefaults()
		serverURL := strings.TrimSpace(getEnv("MESH_SERVER_URL", defaultMeshServerURL))
		meshIDHex := strings.TrimSpace(os.Getenv("MESH_ID_HEX"))
		for i := 1; i < len(args); i++ {
			switch args[i] {
			case "--server":
				if i+1 < len(args) {
					serverURL = args[i+1]
					i++
				}
			case "--mesh-id":
				if i+1 < len(args) {
					meshIDHex = args[i+1]
					i++
				}
			}
		}
		ctx, cancel := context.WithTimeout(context.Background(), 150*time.Second)
		defer cancel()
		nodeID, installed, err := meshagent.EnsureInstalled(ctx, serverURL, meshIDHex)
		if err != nil {
			return err
		}
		if installed {
			fmt.Printf("Installed MeshCentral Remote Agent (node=%s)\n", nodeID)
		} else {
			fmt.Printf("MeshCentral Remote Agent already installed (node=%s)\n", nodeID)
		}
		return nil
	case "uninstall":
		ctx, cancel := context.WithTimeout(context.Background(), 90*time.Second)
		defer cancel()
		_, err := meshagent.Uninstall(ctx)
		if err != nil {
			return err
		}
		fmt.Println("Uninstalled MeshCentral Remote Agent")
		return nil
	default:
		return fmt.Errorf("unknown meshagent subcommand %q (expected status, install, uninstall)", args[0])
	}
}
