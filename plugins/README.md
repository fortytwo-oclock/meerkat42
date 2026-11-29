# OpenMeerkat Open-Source Plugin & Collector Registry

OpenMeerkat plugins are **MIT-licensed, declarative JSON manifests** that extend the OpenMeerkat Edge Agent (`meerkat-agent`) to monitor any server, database, GPU, network appliance, homelab app, or custom business service.

Every numeric metric emitted by a plugin (`plugin.<slug>.<metric>`) automatically flows into:
- **Metric Explorer** (live interactive graphs on every device page)
- **Alert Rules** (Discord, Slack, Push, Email, Webhook thresholds)
- **AI MCP Server** (queryable by Claude Desktop, Cursor, and Windsurf)

---

## Plugin Collector Types

The Go Edge Agent loads `*.json` manifests from:
- **Linux / macOS:** `/etc/openmeerkat/plugins.d/`
- **Windows:** `%ProgramData%\OpenMeerkat\plugins.d\`
- **Custom override:** `OPENMEERKAT_PLUGINS_DIR=/path/to/plugins.d`

Three zero-dependency collector modes are built right into the Edge Agent:

1. **`http_json`** — Polls any HTTP/HTTPS JSON endpoint (with optional custom headers), automatically emits `up`, `status_code`, and `latency_ms`, and extracts numeric fields or array counts via dot paths (`"models.#"`, `"stats.active"`).
2. **`tcp_tls`** — Probes TCP reachability, handshake latency (`latency_ms`), and TLS certificate `cert_days_remaining`.
3. **`exec`** — Runs a local command with a 5-second timeout and parses JSON stdout (`{"temp_c": 61.5, "util_pct": 88}`) into `plugin.<slug>.*` metrics.

---

## Contributing a New Open-Source Plugin (5 Minutes)

1. Fork this repository and add your plugin entry to [`plugins/registry.json`](./registry.json).
2. Test it locally by dropping your manifest JSON into `/etc/openmeerkat/plugins.d/<your-slug>.json` and verifying `plugin.<your-slug>.*` metrics appear in your node's **Metric Explorer**.
3. Open a Pull Request — once merged, your plugin automatically appears in every self-hosted and OpenMeerkat Cloud **Marketplace**!
