#!/usr/bin/env bash
set -euo pipefail

# OpenMeerkat Go Edge Agent Installer (Linux) — with optional bundled MeshAgent
# Usage (download only):
#   curl -fsSL https://meerkatnode.com/agent.sh | sudo bash
#
# Usage (one-shot install + enroll + optional tenant-isolated MeshAgent):
#   curl -fsSL https://meerkatnode.com/agent.sh | sudo \
#     HUB_URL="wss://app.openmeerkat.com/api/v1/agent/stream" \
#     AUTH_TOKEN="cpa_..." \
#     CLIENT_GROUP="default" \
#     MESH_SERVER_URL="https://remote.openmeerkat.com" \
#     MESH_ID_HEX="<64-hex-tenant-mesh-id>" \
#     bash

REPO="${MEERKAT_REPO:-fortytwo-oclock/meerkat42}"
BIN_DIR="${MEERKAT_BIN_DIR:-/usr/local/bin}"

ARCH_RAW="$(uname -m)"
case "$ARCH_RAW" in
  x86_64|amd64) ARCH="amd64" ;;
  aarch64|arm64) ARCH="arm64" ;;
  armv7l|armv7) ARCH="armv7" ;;
  i386|i686) ARCH="386" ;;
  *) echo "Unsupported Linux architecture: $ARCH_RAW" >&2; exit 1 ;;
esac

echo "==> Installing OpenMeerkat Go Edge Agent for linux/${ARCH}"
DOWNLOAD_URL="https://github.com/${REPO}/releases/latest/download/meerkat-agent-linux-${ARCH}"
TMP_BIN="$(mktemp)"
trap 'rm -f "$TMP_BIN"' EXIT

if ! curl -fsSL "$DOWNLOAD_URL" -o "$TMP_BIN"; then
  echo "No prebuilt release artifact found at $DOWNLOAD_URL yet." >&2
  echo "Build from source: git clone https://github.com/${REPO}.git && cd meerkat42 && go build -o meerkat-agent ./cmd/agent" >&2
  exit 1
fi

install -m 0755 "$TMP_BIN" "${BIN_DIR}/meerkat-agent"
echo "==> Installed ${BIN_DIR}/meerkat-agent"

# If HUB_URL and AUTH_TOKEN are provided, enroll and install the systemd service
# (and automatically bundle the tenant-isolated MeshAgent when MESH_ID_HEX is set).
if [ -n "${HUB_URL:-}" ] && [ -n "${AUTH_TOKEN:-}" ]; then
  export HUB_URL AUTH_TOKEN
  export CLIENT_GROUP="${CLIENT_GROUP:-default}"
  export DEVICE_CLASS="${DEVICE_CLASS:-server}"
  if [ -n "${MESH_ID_HEX:-}" ]; then
    export MESH_SERVER_URL="${MESH_SERVER_URL:-https://remote.openmeerkat.com}"
    export MESH_ID_HEX
    echo "==> Enrolling OpenMeerkat Edge Agent + bundled MeshCentral Remote Agent..."
  else
    echo "==> Enrolling OpenMeerkat Edge Agent..."
  fi
  "${BIN_DIR}/meerkat-agent" service install
else
  echo ""
  echo "Run or install as a systemd service:"
  echo "  export HUB_URL=wss://app.openmeerkat.com/api/v1/agent/stream"
  echo "  export AUTH_TOKEN=\"YOUR_ENROLLMENT_TOKEN\""
  echo "  # Optional: bundle tenant-isolated MeshCentral Remote Access"
  echo "  # export MESH_SERVER_URL=https://remote.openmeerkat.com"
  echo "  # export MESH_ID_HEX=\"YOUR_64_HEX_TENANT_MESH_ID\""
  echo "  sudo -E ${BIN_DIR}/meerkat-agent service install"
fi
