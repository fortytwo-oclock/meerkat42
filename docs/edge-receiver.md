# OpenMeerkat Cloudflare Edge Receiver (`ingest.openmeerkat.com`)

OpenMeerkat's global edge layer runs on **Cloudflare Workers Free Tier (\$0/mo)** at `https://ingest.openmeerkat.com`, backed by Workers KV (`openmeerkat-edge-state`), Cron Triggers, Cloudflare Email Routing, and Cloudflare for SaaS Custom Hostnames (first 100 hostnames free).

## Included Capabilities (\$0/mo)

| Module | Endpoint / Trigger | Purpose |
| :--- | :--- | :--- |
| **3A — Edge Ingest Router & Shield** | `WSS /api/v1/agent/stream`, `WSS /v1/stream/:tenant`, `POST /v1/ingest/:tenant/*` | Global Anycast entrypoint, blocks unauthenticated traffic (`401`) and `> 2 MiB` payloads (`413`) at the Cloudflare PoP before touching your VPS, and routes tenants to shared or Dedicated Boxes. |
| **3C — External Dead-Man's Switch Watchdog** | Cron `*/5 * * * *`, `GET /watchdog/status` | Probes `/api/v1/health` on `app.openmeerkat.com` and every Dedicated Box every 5 minutes from outside your VPS network. Fires a Telnyx Email alert after 2 consecutive failures (10 min confirmed outage) and a recovery email once back online. Uses <= 48 KV writes/day (<5% of Free tier). |
| **3D — Legacy Alert Email-to-Hub Receiver** | `alerts@openmeerkat.com`, `alerts+<tenant>@openmeerkat.com` | Receives SMTP alert emails from UPS units, Synology/TrueNAS, Proxmox, Veeam, or printers via Cloudflare Email Routing, classifies severity/appliance type/resolution at the edge, and delivers structured alerts into `POST /api/v1/alerts/ingest`. |
| **3E — Per-Customer Custom Ingest Domains** | Any CNAME → `ingest.openmeerkat.com` | Cloudflare for SaaS Custom Hostnames (fallback origin `ingest.openmeerkat.com`) + Workers KV `Host`-header routing so white-label MSPs and Dedicated Box customers can point agents at `wss://ingest.theirdomain.com/api/v1/agent/stream` with zero `openmeerkat.com` hostnames in firewall allowlists. |

---

## Operator Runbook

### 1. Register a New Dedicated Box (Edge Route + Watchdog Auto-Enrollment)

No Worker redeploy is needed — register the box in KV via the Edge Admin API:

```bash
EDGE_SECRET=$(cat ~/.openmeerkat-edge-admin.secret)

curl -fsS -X PUT https://ingest.openmeerkat.com/admin/tenants/acme \
  -H "Authorization: Bearer ${EDGE_SECRET}" \
  -H "Content-Type: application/json" \
  -d '{
    "origin": "https://acme.openmeerkat.com",
    "name": "Acme Corp Dedicated Box",
    "ingest_token": "<acme-hub-admin-or-ingest-token>",
    "watchdog": true
  }'
```

This immediately:
1. Routes `WSS /v1/stream/acme` and `POST /v1/ingest/acme/*` to `https://acme.openmeerkat.com`.
2. Routes appliance emails sent to `alerts+acme@openmeerkat.com` into Acme's dedicated Hub.
3. Enrolls `https://acme.openmeerkat.com/api/v1/health` into the 5-minute External Dead-Man's Switch Watchdog.

### 2. Trigger an On-Demand Watchdog Probe

```bash
curl -fsS -X POST https://ingest.openmeerkat.com/admin/watchdog/run \
  -H "Authorization: Bearer $(cat ~/.openmeerkat-edge-admin.secret)"
```

Public read-only health summary (safe to link on a status page):

```bash
curl -fsS https://ingest.openmeerkat.com/watchdog/status
```

### 3. Onboard a Customer's White-Label Custom Ingest Domain (3E)

First 100 Custom Hostnames are free on Cloudflare for SaaS (`ingest.openmeerkat.com` is already configured as the Fallback Origin):

1. Ask the customer to add a DNS CNAME record:
   ```text
   ingest.customer.com   CNAME   ingest.openmeerkat.com
   ```
2. Provision the Cloudflare Custom Hostname + automatic edge SSL certificate:
   ```bash
   cf custom-hostnames create -z aaef48a5a1dddfe3abc26391d155ce6f \
     --hostname ingest.customer.com \
     --ssl '{"method":"http","type":"dv"}'
   ```
3. Map the hostname to the customer's tenant & Hub in Workers KV:
   ```bash
   curl -fsS -X PUT https://ingest.openmeerkat.com/admin/custom-hosts/ingest.customer.com \
     -H "Authorization: Bearer $(cat ~/.openmeerkat-edge-admin.secret)" \
     -H "Content-Type: application/json" \
     -d '{"tenant": "acme", "origin": "https://acme.openmeerkat.com"}'
   ```
4. Agents connect directly to `wss://ingest.customer.com/api/v1/agent/stream` with zero `openmeerkat.com` references.

### 4. Legacy Appliance Email-to-Alert Setup (3D)

Point any UPS, NAS, Proxmox host, Veeam server, or printer SMTP notification recipient to:
- **Shared/default workspace:** `alerts@openmeerkat.com`
- **Specific Cloud or Dedicated tenant:** `alerts+<tenant-slug>@openmeerkat.com`

Severity and auto-resolution are inferred automatically from the email subject and body:
- `CRITICAL`: `critical`, `on battery`, `power lost`, `degraded`, `raid fail`, `smart fail`, `out of space`, `offline`
- `HIGH`: `error`, `failed`, `down`, `corrupt`, `fault`
- `WARNING`: `warn`, `threshold`, `temperature`, `fan`, `expir`
- **Auto-resolve (`resolve=true`):** `resolved`, `recovered`, `restored`, `back online`, `[OK]`, `completed successfully`
