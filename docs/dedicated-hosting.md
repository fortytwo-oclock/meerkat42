# OpenMeerkat Dedicated Box Provisioning Guide

For Enterprise and MSP customers who want a **single-tenant, hardware-isolated OpenMeerkat Hub** (their own VPS, PostgreSQL database, Redis instance, TLS certificate, backups, and custom domain), use [`scripts/provision-dedicated-box.sh`](../scripts/provision-dedicated-box.sh).

## What Gets Provisioned (~3–4 Minutes)

1. **Cloudflare DNS (`--cf-zone`):** Creates `A <customer>.openmeerkat.com -> <vps-ip>` (unproxied so Caddy provisions automatic Let's Encrypt HTTPS).
2. **Non-root Operator Account:** Bootstraps `meerkatops` with `sudo` + `docker` + your SSH key so ongoing operations never use `root`.
3. **OS Hardening:** Configures UFW (`22`, `80`, `443`), `fail2ban`, and Docker Engine + Compose v2.
4. **Isolated Secrets & Ed25519 Signing:** Generates unique `ADMIN_TOKEN`, `POSTGRES_PASSWORD`, and Ed25519 license keypair in `/opt/openmeerkat/cloud.env` (`chmod 600`).
5. **Full Cloud Stack:** Starts `postgres`, `redis`, `migrate`, `hub`, `worker`, `dashboard`, and `caddy`.
6. **Offline Enterprise License:** Issues and activates a signed Enterprise license (`--max-nodes`, default `2000`) directly on the new box.
7. **Nightly Backups & Self-Monitoring:** Installs a `03:15 UTC` `pg_dump` cron job (14-day retention) and the Go `meerkat-agent` binary.

## Example Usage

Preview with `--dry-run` first:

```bash
./scripts/provision-dedicated-box.sh \
  --host 203.0.113.10 \
  --domain acme.openmeerkat.com \
  --customer "Acme Corp" \
  --admin-email it@acme.com \
  --max-nodes 2000 \
  --cf-zone aaef48a5a1dddfe3abc26391d155ce6f \
  --dry-run
```

Run live (remove `--dry-run`):

```bash
./scripts/provision-dedicated-box.sh \
  --host 203.0.113.10 \
  --domain acme.openmeerkat.com \
  --customer "Acme Corp" \
  --admin-email it@acme.com \
  --max-nodes 2000 \
  --cf-zone aaef48a5a1dddfe3abc26391d155ce6f \
  --telnyx-key-file ~/telnyx-api.txt
```

## Recommended Dedicated Box Specs

| Fleet Size | Recommended VPS | Monthly Hosting Cost | Suggested Customer Price |
| --- | --- | --- | --- |
| Up to 500 devices | 4–6 vCPU, 8 GB RAM, 140 GB SSD | \$8–\$12/mo | \$199/mo (\$1,990/yr) |
| Up to 2,000 devices | 4–8 cores, 16–32 GB RAM, 500 GB–1 TB SSD | \$20–\$35/mo | \$299–\$499/mo |
| 2,000+ / HA | Dedicated server + TimescaleDB + Cloudflare Edge Ingest | \$50–\$100/mo | Custom |
