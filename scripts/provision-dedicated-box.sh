#!/usr/bin/env bash
# OpenMeerkat Dedicated Box Provisioner
# Turns a fresh Ubuntu 24.04 VPS into a hardened, single-tenant OpenMeerkat
# Enterprise Cloud Hub with automatic Let's Encrypt HTTPS, nightly PostgreSQL
# backups, Telnyx SMTP delivery, self-monitoring agent, and signed Enterprise license.
#
# Usage:
#   ./scripts/provision-dedicated-box.sh \
#     --host 203.0.113.10 \
#     --domain acme.openmeerkat.com \
#     --customer "Acme Corp" \
#     --admin-email it@acme.com \
#     --ssh-key ~/.ssh/openmeerkat_cloud_ed25519 \
#     [--max-nodes 2000] [--cf-zone <zone-id>] [--telnyx-key-file <path>] [--dry-run]

set -euo pipefail

HOST=""
DOMAIN=""
CUSTOMER=""
ADMIN_EMAIL=""
SSH_KEY="${HOME}/.ssh/openmeerkat_cloud_ed25519"
BOOTSTRAP_USER="root"
OPERATOR_USER="meerkatops"
MAX_NODES="2000"
TIER="enterprise"
REPO_URL="https://github.com/fortytwo-oclock/meerkat42.git"
BRANCH="master"
CF_ZONE=""
TELNYX_KEY_FILE=""
DRY_RUN="false"

usage() {
  cat <<EOF
OpenMeerkat Dedicated Box Provisioner

Required flags:
  --host <ip>              Target VPS IPv4 address (fresh Ubuntu 24.04)
  --domain <fqdn>          Public HTTPS domain (e.g. acme.openmeerkat.com)
  --customer "<name>"      Customer / organization display name

Optional flags:
  --admin-email <email>    Customer contact & reply-to email
  --ssh-key <path>         SSH private key (default: ~/.ssh/openmeerkat_cloud_ed25519)
  --bootstrap-user <user>  Initial SSH user to create operator account (default: root)
  --operator-user <user>   Non-root sudo/docker user to create & use (default: meerkatops)
  --max-nodes <int>        Licensed device limit, -1 for unlimited (default: 2000)
  --tier <tier>            License tier (default: enterprise)
  --cf-zone <zone_id>      Cloudflare zone ID to auto-create DNS A record via 'cf' CLI
  --telnyx-key-file <path> File containing Telnyx API v2 key for SMTP email delivery
  --dry-run                Print planned actions without making remote changes
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --host) HOST="${2:-}"; shift 2 ;;
    --domain) DOMAIN="${2:-}"; shift 2 ;;
    --customer) CUSTOMER="${2:-}"; shift 2 ;;
    --admin-email) ADMIN_EMAIL="${2:-}"; shift 2 ;;
    --ssh-key) SSH_KEY="${2:-}"; shift 2 ;;
    --bootstrap-user) BOOTSTRAP_USER="${2:-}"; shift 2 ;;
    --operator-user) OPERATOR_USER="${2:-}"; shift 2 ;;
    --max-nodes) MAX_NODES="${2:-}"; shift 2 ;;
    --tier) TIER="${2:-}"; shift 2 ;;
    --cf-zone) CF_ZONE="${2:-}"; shift 2 ;;
    --telnyx-key-file) TELNYX_KEY_FILE="${2:-}"; shift 2 ;;
    --dry-run) DRY_RUN="true"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown flag: $1" >&2; usage; exit 1 ;;
  esac
done

if [[ -z "$HOST" || -z "$DOMAIN" || -z "$CUSTOMER" ]]; then
  echo "Error: --host, --domain, and --customer are required." >&2
  usage
  exit 1
fi

SSH_OPTS=(-i "$SSH_KEY" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15)
PUB_KEY="${SSH_KEY}.pub"

log() { printf '\n[%s] %s\n' "$(date +%H:%M:%S)" "$*"; }

if [[ "$DRY_RUN" == "true" ]]; then
  cat <<EOF
=== DRY RUN: OpenMeerkat Dedicated Box Plan ===
Target Host:      ${HOST}
Domain (HTTPS):   https://${DOMAIN}
Customer:         ${CUSTOMER}
Admin Email:      ${ADMIN_EMAIL:-"(none)"}
Operator User:    ${OPERATOR_USER} (bootstrapped from ${BOOTSTRAP_USER})
Tier / Max Nodes: ${TIER} / ${MAX_NODES}
Cloudflare Zone:  ${CF_ZONE:-"(manual DNS A -> ${HOST})"}
Telnyx SMTP:      $( [[ -n "$TELNYX_KEY_FILE" ]] && echo "enabled (from ${TELNYX_KEY_FILE})" || echo "disabled" )

Steps that will execute:
  1. Create Cloudflare DNS A record ${DOMAIN} -> ${HOST} (if --cf-zone provided)
  2. Bootstrap non-root '${OPERATOR_USER}' user with sudo + docker + SSH key
  3. Harden server (UFW 22/80/443, fail2ban, Docker Engine + Compose v2)
  4. Clone ${REPO_URL} (${BRANCH}) to /opt/openmeerkat/repo
  5. Generate isolated secrets (ADMIN_TOKEN, POSTGRES_PASSWORD, Ed25519 keypair) -> /opt/openmeerkat/cloud.env (chmod 600)
  6. Start postgres, redis, migrate, hub, worker, dashboard, caddy (auto Let's Encrypt TLS)
  7. Issue & activate offline-verified ${TIER} license (max_nodes=${MAX_NODES})
  8. Install nightly pg_dump cron (14-day retention) & self-monitoring meerkat-agent
  9. Verify https://${DOMAIN}/api/v1/health
EOF
  exit 0
fi

if [[ ! -f "$SSH_KEY" || ! -f "$PUB_KEY" ]]; then
  echo "Error: SSH key pair not found at ${SSH_KEY} / ${PUB_KEY}" >&2
  exit 1
fi

# 1. Optional Cloudflare DNS A record
if [[ -n "$CF_ZONE" ]] && command -v cf >/dev/null 2>&1; then
  log "Creating Cloudflare DNS A record: ${DOMAIN} -> ${HOST}"
  cf dns records create -z "$CF_ZONE" \
    --body "{\"type\":\"A\",\"name\":\"${DOMAIN}\",\"content\":\"${HOST}\",\"ttl\":120,\"proxied\":false}" \
    >/dev/null || echo "Note: DNS record may already exist; continuing."
fi

# 2. Bootstrap non-root operator account
log "Bootstrapping non-root operator user '${OPERATOR_USER}' on ${HOST}"
PUB_KEY_CONTENT="$(cat "$PUB_KEY")"
ssh "${SSH_OPTS[@]}" "${BOOTSTRAP_USER}@${HOST}" bash -s -- "$OPERATOR_USER" "$PUB_KEY_CONTENT" <<'REMOTE_BOOTSTRAP'
set -euo pipefail
OP_USER="$1"
PUB_KEY="$2"
if ! id "$OP_USER" >/dev/null 2>&1; then
  useradd -m -s /bin/bash "$OP_USER"
fi
usermod -aG sudo "$OP_USER"
echo "${OP_USER} ALL=(ALL) NOPASSWD:ALL" > "/etc/sudoers.d/90-${OP_USER}"
chmod 440 "/etc/sudoers.d/90-${OP_USER}"
install -d -m 700 -o "$OP_USER" -g "$OP_USER" "/home/${OP_USER}/.ssh"
touch "/home/${OP_USER}/.ssh/authorized_keys"
grep -qxF "$PUB_KEY" "/home/${OP_USER}/.ssh/authorized_keys" || echo "$PUB_KEY" >> "/home/${OP_USER}/.ssh/authorized_keys"
chown -R "${OP_USER}:${OP_USER}" "/home/${OP_USER}/.ssh"
chmod 600 "/home/${OP_USER}/.ssh/authorized_keys"
REMOTE_BOOTSTRAP

# 3. Install Docker, UFW, fail2ban & clone repo as operator user
log "Hardening OS, installing Docker, and cloning OpenMeerkat on ${HOST}"
ssh "${SSH_OPTS[@]}" "${OPERATOR_USER}@${HOST}" bash -s -- "$OPERATOR_USER" "$REPO_URL" "$BRANCH" <<'REMOTE_SETUP'
set -euo pipefail
OP_USER="$1"
REPO_URL="$2"
BRANCH="$3"

export DEBIAN_FRONTEND=noninteractive
sudo apt-get update -qq
sudo apt-get install -y -qq curl git ufw fail2ban ca-certificates gnupg openssl python3

# Firewall
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw --force enable
sudo systemctl enable --now fail2ban

# Docker Engine + Compose v2
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sudo sh
fi
sudo usermod -aG docker "$OP_USER"

# Workspace
sudo mkdir -p /opt/openmeerkat/backups
sudo chown -R "${OP_USER}:${OP_USER}" /opt/openmeerkat
if [[ ! -d /opt/openmeerkat/repo/.git ]]; then
  git clone --branch "$BRANCH" "$REPO_URL" /opt/openmeerkat/repo
else
  cd /opt/openmeerkat/repo && git pull --ff-only origin "$BRANCH"
fi
REMOTE_SETUP

# 4. Generate secrets & cloud.env safely on the remote host (never echo secrets)
log "Generating isolated secrets and configuring /opt/openmeerkat/cloud.env"
TELNYX_KEY=""
if [[ -n "$TELNYX_KEY_FILE" && -f "$TELNYX_KEY_FILE" ]]; then
  TELNYX_KEY="$(tr -d '\r\n' < "$TELNYX_KEY_FILE")"
fi

python3 - "$HOST" "$DOMAIN" "$CUSTOMER" "$ADMIN_EMAIL" "$TELNYX_KEY" "$SSH_KEY" "$OPERATOR_USER" <<'PY_ENV'
import json, pathlib, shlex, subprocess, sys

host, domain, customer, admin_email, telnyx_key, ssh_key, op_user = sys.argv[1:8]
payload = json.dumps({
    "domain": domain,
    "customer": customer,
    "admin_email": admin_email,
    "telnyx_key": telnyx_key,
})

remote_py = r"""
import base64, json, pathlib, secrets, sys

cfg = json.loads(sys.stdin.read())
env_path = pathlib.Path("/opt/openmeerkat/cloud.env")
if not env_path.exists():
    admin_token = "omk_admin_" + secrets.token_urlsafe(32)
    pg_pass = secrets.token_urlsafe(24)
    # Generate Ed25519 keypair using OpenSSL CLI (available on base Ubuntu)
    import subprocess
    priv_der = subprocess.check_output(["openssl", "genpkey", "-algorithm", "ED25519", "-outform", "DER"])
    pub_der = subprocess.check_output(["openssl", "pkey", "-inform", "DER", "-pubout", "-outform", "DER"], input=priv_der)
    priv_b64 = base64.b64encode(priv_der[-32:]).decode("ascii")
    pub_b64 = base64.b64encode(pub_der[-32:]).decode("ascii")

    lines = [
        f"DOMAIN={cfg['domain']}",
        f"CLOUD_PRIMARY_URL=https://{cfg['domain']}",
        "CLOUD_BASE_DOMAIN=",
        f"POSTGRES_PASSWORD={pg_pass}",
        f"DATABASE_URL=postgresql+asyncpg://controlplane:{pg_pass}@postgres:5432/controlplane",
        f"ADMIN_TOKEN={admin_token}",
        f"LICENSE_SIGNING_PRIVATE_KEY={priv_b64}",
        f"ED25519_PUBLIC_KEY={pub_b64}",
        "HUB_REPLICAS=1",
        "MCP_ENABLED=true",
        "LOG_LEVEL=info",
        "REMOTE_COMMAND_TWO_PERSON_APPROVAL=false",
    ]
    if cfg.get("telnyx_key"):
        reply_to = cfg.get("admin_email") or "kyle@openmeerkat.com"
        lines.extend([
            "BILLING_EMAIL_ENABLED=true",
            "BILLING_EMAIL_FROM=billing@openmeerkat.com",
            f"BILLING_EMAIL_REPLY_TO={reply_to}",
            "BILLING_SMTP_HOST=smtp.telnyx.com",
            "BILLING_SMTP_PORT=587",
            "BILLING_SMTP_USERNAME=apikey",
            f"BILLING_SMTP_PASSWORD={cfg['telnyx_key']}",
            "BILLING_SMTP_SSL=false",
            "BILLING_SMTP_STARTTLS=true",
        ])
    env_path.write_text("\n".join(lines) + "\n")
    env_path.chmod(0o600)
    print("Created fresh /opt/openmeerkat/cloud.env")
else:
    print("Preserving existing /opt/openmeerkat/cloud.env")

override = pathlib.Path("/opt/openmeerkat/repo/deploy/docker-compose.override.yml")
override.write_text(
    "services:\n"
    "  hub:\n"
    "    environment:\n"
    "      CLOUD_PRIMARY_URL: ${CLOUD_PRIMARY_URL}\n"
    "      MCP_ENABLED: ${MCP_ENABLED:-true}\n"
    "      BILLING_EMAIL_ENABLED: ${BILLING_EMAIL_ENABLED:-false}\n"
    "      BILLING_EMAIL_FROM: ${BILLING_EMAIL_FROM:-}\n"
    "      BILLING_EMAIL_REPLY_TO: ${BILLING_EMAIL_REPLY_TO:-}\n"
    "      BILLING_SMTP_HOST: ${BILLING_SMTP_HOST:-}\n"
    "      BILLING_SMTP_PORT: ${BILLING_SMTP_PORT:-587}\n"
    "      BILLING_SMTP_USERNAME: ${BILLING_SMTP_USERNAME:-}\n"
    "      BILLING_SMTP_PASSWORD: ${BILLING_SMTP_PASSWORD:-}\n"
    "      BILLING_SMTP_SSL: ${BILLING_SMTP_SSL:-false}\n"
    "      BILLING_SMTP_STARTTLS: ${BILLING_SMTP_STARTTLS:-true}\n"
)
"""

subprocess.run(
    [
        "ssh", "-i", ssh_key, "-o", "StrictHostKeyChecking=accept-new",
        f"{op_user}@{host}", f"python3 -c {shlex.quote(remote_py)}",
    ],
    input=payload,
    text=True,
    check=True,
)
PY_ENV

# 5. Build and launch stack, activate license, set up nightly backups & self-monitoring
log "Building & starting Docker stack, activating ${TIER} license, and configuring backups"
ssh "${SSH_OPTS[@]}" "${OPERATOR_USER}@${HOST}" bash -s -- "$DOMAIN" "$CUSTOMER" "$TIER" "$MAX_NODES" <<'REMOTE_DEPLOY'
set -euo pipefail
DOMAIN="$1"
CUSTOMER="$2"
TIER="$3"
MAX_NODES="$4"

cd /opt/openmeerkat/repo
sg docker -c "docker compose -f deploy/docker-compose.cloud.yml -f deploy/docker-compose.override.yml --env-file /opt/openmeerkat/cloud.env up -d --build"

# Wait for hub health and apply dedicated Enterprise license
for _ in $(seq 1 30); do
  if sg docker -c "docker exec deploy-hub-1 curl -fsS http://127.0.0.1:8080/api/v1/health >/dev/null 2>&1"; then
    break
  fi
  sleep 2
done

sg docker -c "docker exec -i deploy-hub-1 python3 -" <<PY_LIC
import json, os, urllib.request
from datetime import datetime, timedelta, timezone
from hub.billing.issuer import issue_license

admin = os.environ["ADMIN_TOKEN"]
headers = {"Authorization": f"Bearer {admin}", "Content-Type": "application/json"}
me = json.loads(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8080/api/v1/auth/me", headers=headers), timeout=10).read().decode())
tok, _ = issue_license(
    os.environ["LICENSE_SIGNING_PRIVATE_KEY"],
    subject=me["tenant_id"],
    customer_name=${CUSTOMER@Q},
    plan={"tier": ${TIER@Q}, "max_nodes": int(${MAX_NODES@Q}), "features": ["*"]},
    expires_at=datetime.now(timezone.utc) + timedelta(days=3650),
    expected_public_key_b64=os.environ.get("ED25519_PUBLIC_KEY"),
)
req = urllib.request.Request(
    "http://127.0.0.1:8080/api/v1/license",
    data=json.dumps({"license_token": tok}).encode(),
    headers=headers,
    method="POST",
)
print("LICENSE:", urllib.request.urlopen(req, timeout=10).read().decode())
PY_LIC

# Nightly PostgreSQL backup script + cron (14-day retention)
cat > /opt/openmeerkat/backup-db.sh <<'BACKUP'
#!/usr/bin/env bash
set -euo pipefail
mkdir -p /opt/openmeerkat/backups
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
docker exec deploy-postgres-1 pg_dump -U controlplane controlplane | gzip > "/opt/openmeerkat/backups/hub-${STAMP}.sql.gz"
find /opt/openmeerkat/backups -name 'hub-*.sql.gz' -mtime +14 -delete
BACKUP
chmod +x /opt/openmeerkat/backup-db.sh
(crontab -l 2>/dev/null | grep -v '/opt/openmeerkat/backup-db.sh'; echo "15 3 * * * /opt/openmeerkat/backup-db.sh") | crontab -

# Self-monitoring Go edge agent
if [[ ! -x /usr/local/bin/meerkat-agent ]]; then
  curl -fsSL https://meerkatnode.com/agent.sh | sudo bash
fi
REMOTE_DEPLOY

log "Verifying live HTTPS healthcheck at https://${DOMAIN}/api/v1/health"
for _ in $(seq 1 15); do
  if curl -fsS "https://${DOMAIN}/api/v1/health"; then
    echo ""
    log "Dedicated OpenMeerkat Hub for '${CUSTOMER}' is LIVE at https://${DOMAIN}/portal"
    exit 0
  fi
  sleep 3
done
echo "Warning: HTTPS healthcheck did not succeed yet (DNS/Let's Encrypt may still be propagating)." >&2
exit 1
