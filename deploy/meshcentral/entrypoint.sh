#!/usr/bin/env bash
set -euo pipefail

DATA_DIR="/opt/meshcentral/meshcentral-data"
CONFIG_FILE="${DATA_DIR}/config.json"
MC_HOST="${MESHCENTRAL_HOSTNAME:-remote.openmeerkat.com}"
MC_LOGIN_KEY="${MESHCENTRAL_LOGIN_COOKIE_KEY:-}"
MC_ADMIN_USER="${MESHCENTRAL_ADMIN_USER:-omk_system}"
MC_ADMIN_PASS="${MESHCENTRAL_ADMIN_PASS:-}"

mkdir -p "${DATA_DIR}" /opt/meshcentral/meshcentral-files /opt/meshcentral/meshcentral-backups

node - <<'JS'
const fs = require("fs");
const host = process.env.MESHCENTRAL_HOSTNAME || "remote.openmeerkat.com";
const loginKey = (process.env.MESHCENTRAL_LOGIN_COOKIE_KEY || "").trim();
const primaryDomain = process.env.DOMAIN || "app.openmeerkat.com";

const agentDisplayName = process.env.MESHCENTRAL_AGENT_DISPLAY_NAME || "OpenMeerkat Remote";
const agentCompanyName = process.env.MESHCENTRAL_AGENT_COMPANY_NAME || "OpenMeerkat";
const agentServiceName = process.env.MESHCENTRAL_AGENT_SERVICE_NAME || "openmeerkat-mesh";
const agentFileName = process.env.MESHCENTRAL_AGENT_FILE_NAME || "openmeerkat-mesh";

const cfg = {
  settings: {
    cert: host,
    WANonly: true,
    port: 4430,
    aliasPort: 443,
    redirPort: 0,
    exactPorts: true,
    tlsOffload: true,
    trustedProxy: "172.16.0.0/12,10.0.0.0/8,127.0.0.1",
    allowFraming: true,
    sessionSameSite: "none",
    sessionSecure: true,
    selfUpdate: false,
    agentPong: 300,
    minify: true,
  },
  domains: {
    "": {
      title: "OpenMeerkat Remote",
      title2: "Tenant-Isolated Remote Support",
      welcomeText: "Access your tenant-isolated Remote Console directly inside the OpenMeerkat Portal (https://app.openmeerkat.com/remote) with automatic SSO.",
      newAccounts: false,
      certUrl: `https://${host}:443/`,
      allowedOrigin: [primaryDomain, host],
      // Dedicated service/folder/binary identity so OpenMeerkat Remote runs
      // cleanly side-by-side with any pre-existing stock MeshCentral agent.
      agentCustomization: {
        displayName: agentDisplayName,
        description: "OpenMeerkat tenant-isolated remote support service",
        companyName: agentCompanyName,
        serviceName: agentServiceName,
        fileName: agentFileName,
      },
    },
  },
};

if (loginKey && loginKey.length === 160) {
  cfg.settings.loginCookieEncryptionKey = loginKey;
}

fs.writeFileSync("/opt/meshcentral/meshcentral-data/config.json", JSON.stringify(cfg, null, 2));
console.log("[MeshCentral] Wrote config.json for host:", host, "service:", agentServiceName);
JS

# Ensure internal OpenMeerkat Hub service admin exists (idempotent)
if [ -n "${MC_ADMIN_PASS}" ] && [ ! -f "${DATA_DIR}/.omk_admin_seeded" ]; then
  echo "[MeshCentral] Bootstrapping internal Hub admin account '${MC_ADMIN_USER}'..."
  if node /opt/meshcentral/meshcentral/meshcentral.js \
    --datapath "${DATA_DIR}" \
    --createaccount "${MC_ADMIN_USER}" \
    --pass "${MC_ADMIN_PASS}" \
    --name "OpenMeerkat Hub Service"; then
    node /opt/meshcentral/meshcentral/meshcentral.js \
      --datapath "${DATA_DIR}" \
      --adminaccount "${MC_ADMIN_USER}" || true
    touch "${DATA_DIR}/.omk_admin_seeded"
  fi
fi

exec node /opt/meshcentral/meshcentral/meshcentral.js --datapath "${DATA_DIR}"
