# Meerkat42 / OpenMeerkat

**Every node. One watch.**

![OpenMeerkat sentinel illustration watching over servers, computers, and mobile devices](https://openmeerkat.com/assets/og-openmeerkat.jpg)

**Meerkat42** (the open-core monorepo behind **[OpenMeerkat](https://openmeerkat.com)**) is a self-hosted, open-source **server monitoring, cross-platform telemetry, and fleet RMM (Remote Monitoring & Management)** platform for homelabs, DevOps teams, and managed service providers.

Monitor Linux servers, Windows PCs, macOS workstations, Docker containers, ZFS/SMART storage, Proxmox guests, and iOS/Android devices from one fast Hub—with **outbound-only Go agents** (zero inbound ports at remote sites), **SHA-256 verified over-the-air updates**, **built-in AI MCP tools**, and optional **tenant-isolated MeshCentral remote desktop/terminal**.

- **Website & Managed Cloud ($5/mo):** [openmeerkat.com](https://openmeerkat.com)
- **Community & Enterprise Program:** [meerkat42.com](https://meerkat42.com)
- **One-Line Linux Installer:** [meerkatnode.com](https://meerkatnode.com)
- **Prebuilt Releases (MSI, Flatpak, DEB, RPM, APK, Go Agents):** [app.openmeerkat.com/downloads](https://app.openmeerkat.com/downloads/)

---

## What it does

- **Cross-platform fleet monitoring & telemetry** — CPU, memory, load, disk, network, Docker containers, ZFS pools, SMART health, optional Proxmox guests, and mobile battery/location heartbeats.
- **Stateful alerting & notifications** — recovery alerts, flap suppression, maintenance muting, and delivery via Discord, Slack, SMTP, webhooks, and mobile push.
- **SHA-256 verified OTA agent updates** — push atomic agent upgrades across your entire Linux, macOS, and Windows fleet from the Control Plane with automatic rollback on failure.
- **Governed RMM & optional remote console** — allowlisted remote commands, actor attribution, optional two-owner approval, Action1 RMM integration, and optional tenant-isolated MeshCentral remote desktop/shell.
- **AI assistant & MCP server** — built-in Streamable HTTP Model Context Protocol (MCP) server with RBAC-scoped fleet tools.
- **Encrypted configuration vault** — selected Compose and environment files are encrypted client-side (AES-256-GCM) before storage on the Hub.
- **Open-source plugin marketplace & Geo Map** — extensible Go plugin runner (`/marketplace`) and OpenFreeMap/MapLibre vector fleet maps.
- **Flexible storage & multi-tenancy** — SQLite for single-host self-hosting, or PostgreSQL + Redis for multi-tenant cloud and high-availability deployments.

---

## Architecture

```text
 Remote Linux / Windows / macOS / Mobile         OpenMeerkat / Meerkat42 Hub
┌────────────────────────────────────────┐      ┌─────────────────────────────┐
│ Go Edge Agent / Flutter Store App      │ WSS  │ FastAPI Hub API + MCP       │
│  • CPU, RAM, Disk, Docker, ZFS, SMART  │ ───▶ │  • Telemetry & Alerts       │
│  • SHA-256 OTA Self-Updater            │ ◀─── │  • Policy & Remote Commands │
│  • Optional MeshAgent (Remote Console) │      │  • Vault & Plugin Catalog   │
└────────────────────────────────────────┘      └──────────────┬──────────────┘
                                                               │
                                                ┌──────────────┴──────────────┐
                                                │ Next.js Control Plane Web   │
                                                └─────────────────────────────┘
```

Agents initiate outbound WebSocket (`wss://`) connections and reconnect automatically, so remote sites never need inbound firewall rules or port forwarding.

---

## Quickstart & Installation

### 1. One-Line Native Linux Hub Installer (No Docker required)

```bash
curl -fsSL https://meerkatnode.com | sudo bash
```

### 2. Self-Hosted Docker Quickstart

Install Git, Docker Engine/Desktop, Docker Compose v2, and Python 3.10+, then run:

```bash
git clone https://github.com/fortytwo-oclock/meerkat42.git
cd meerkat42
python3 scripts/bootstrap_self_host.py
docker compose --env-file deploy/self-host.env \
  -f deploy/docker-compose.hub.yml up -d --build
```

Open `http://localhost:3000`, paste the `ADMIN_TOKEN` from `deploy/self-host.env` under **Settings → Operator token**, and explore the interactive API docs at `http://localhost:8080/docs`.

### 3. Connect a Linux, Windows, or macOS Agent

**Linux (one-line installer — auto-detects `systemd`, `OpenRC`, or `SysVinit`):**

```bash
curl -fsSL https://meerkatnode.com/agent.sh | sudo bash
export HUB_URL="wss://your-hub.example.com/api/v1/agent/stream"
export AUTH_TOKEN="YOUR_ENROLLMENT_TOKEN"
sudo -E /usr/local/bin/meerkat-agent service install
```

**Windows Enterprise (Silent MSI / Active Directory GPO / Intune):**

```powershell
msiexec /i OpenMeerkat-Agent-x64.msi /qn `
  HUB_URL="wss://your-hub.example.com/api/v1/agent/stream" `
  AUTH_TOKEN="YOUR_ENROLLMENT_TOKEN" `
  CLIENT_GROUP="Workstations"
```

---

## Usage Examples & Verification

Check agent service health, trigger an on-demand OTA version check, or run the full automated test suite:

```bash
# Inspect local agent status & bundled MeshAgent state
meerkat-agent meshagent status

# Run Go Edge Agent tests (collector, self-updater, meshagent, transport)
go test ./...

# Run Hub API, RBAC, alerting, OTA, and integration tests
pytest hub/tests
```

---

## Platform & Package Support

| Target | Available Packages |
|---|---|
| **Linux Agents** | Static Go binaries (`amd64`, `arm64`, `armv7`, `armv6`, `386`), `.deb`, `.rpm`, Alpine `.apk` (`systemd`, `OpenRC`, `SysVinit`) |
| **Linux Desktop App** | Flatpak (`com.openmeerkat.OpenMeerkat`), `.deb`, `.rpm`, `.tar.gz`, Snapcraft manifest |
| **Windows** | Microsoft Store `.msixbundle`, `OpenMeerkat-App-x64.msi`, `OpenMeerkat-Agent-{x64,arm64,x86}.msi`, ADMX GPO/Intune templates |
| **macOS & iOS** | Apple Silicon (`darwin-arm64`) & Intel (`darwin-amd64`) agents + Flutter desktop/mobile TestFlight & App Store apps |
| **Android** | Flutter APK & Google Play App Bundle (`.aab`) with background battery/network check-ins |

---

## Technology Stack

| Area | Stack |
|---|---|
| Edge Agent | Go (static cross-compiled binaries, WebSocket transport, SHA-256 atomic self-updater) |
| Hub API | Python 3.11, FastAPI, Pydantic, SQLAlchemy 2, Alembic |
| Control Plane | Next.js 15, React, TypeScript, Tailwind CSS, MapLibre GL + OpenFreeMap |
| Desktop & Mobile Apps | Flutter (`apps/meerkat_app`) |
| Storage | SQLite (single-host) or PostgreSQL + Redis (cloud / HA) |
| Security | Outbound-only agents, AES-256-GCM Vault backups, Ed25519 offline Enterprise licenses, RBAC, OIDC SSO |

---

## Documentation

| Task | Guide |
|---|---|
| Install and connect your first node | [Getting started](docs/getting-started.md) |
| Native Linux `systemd` install | [Native Hub install](docs/native-install.md) |
| Raspberry Pi, ARM & architecture matrix | [Platform support](docs/platform-support.md) |
| Windows Enterprise MSI, GPO & Intune rollout | [Enterprise deployment](deploy/windows/ENTERPRISE_DEPLOYMENT.md) |
| External TLS access & reverse proxy | [External access](docs/external-access.md) |
| Backup & disaster recovery | [Disaster recovery](docs/disaster-recovery.md) |
| Deployment topologies & Helm chart | [Deployment guide](deploy/README.md) |

---

## Contributing, Security & License

- **Contributing:** See [CONTRIBUTING.md](CONTRIBUTING.md) and our [Code of Conduct](CODE_OF_CONDUCT.md).
- **Changelog:** See [CHANGELOG.md](CHANGELOG.md) for release history (`v2.1.0` latest).
- **Security:** Please report vulnerabilities privately per [SECURITY.md](SECURITY.md).
- **License:** Open-core codebase licensed under the [Apache License 2.0](LICENSE) (optional offline-licensed Enterprise modules noted in [LICENSE-ENTERPRISE.md](LICENSE-ENTERPRISE.md)).
