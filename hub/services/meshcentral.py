"""Strict multi-tenant MeshCentral control & AES-256-GCM SSO service.

Architecture guarantees tenant separation at BOTH layers:
1. Every OpenMeerkat tenant gets its own dedicated MeshCentral Device Group
   (`omk-<tenant.slug>`) and its own dedicated non-admin MeshCentral user
   (`omk_<tenant_short>`, `siteadmin=0`) granted rights ONLY on that single
   device group.
2. Browser remote-control / terminal / file-transfer URLs are signed with
   MeshCentral's official AES-256-GCM login token (`encodeCookie`) scoped
   strictly to that tenant's non-admin user — never MeshCentral's global admin.
3. Device lookup and session launch verify both OpenMeerkat tenant ownership
   and that the target MeshAgent node resides in the tenant's own Mesh group.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import secrets
import time
from typing import Any
from urllib.parse import urlencode, urlsplit

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy.ext.asyncio import AsyncSession

from hub.config import Settings
from hub.models import Tenant, TenantSettings

log = logging.getLogger("hub.meshcentral")

VIEWMODES: dict[str, int] = {
    "desktop": 11,
    "terminal": 12,
    "files": 13,
}

_SAFE_MESH_USER_RE = re.compile(r"^[a-z0-9_]{3,48}$")
_SAFE_NODE_SUFFIX_RE = re.compile(r"^[A-Za-z0-9@$_=-]{8,128}$")


class MeshCentralError(RuntimeError):
    """Raised when MeshCentral is misconfigured or rejects a control operation."""


def is_meshcentral_configured(settings: Settings) -> bool:
    return bool(
        settings.meshcentral_public_url.strip()
        and settings.meshcentral_login_cookie_key.strip()
    )


def _decode_login_key_bytes(login_cookie_key_hex: str) -> bytes:
    raw_hex = login_cookie_key_hex.strip()
    try:
        key_bytes = bytes.fromhex(raw_hex)
    except ValueError as exc:
        raise MeshCentralError("MESHCENTRAL_LOGIN_COOKIE_KEY must be valid hex") from exc
    if len(key_bytes) < 32:
        raise MeshCentralError("MESHCENTRAL_LOGIN_COOKIE_KEY must be at least 32 bytes (64+ hex chars; 160 hex chars recommended)")
    return key_bytes[:32]


def encode_login_token(
    username: str,
    login_cookie_key_hex: str,
    *,
    domain: str = "",
    action: int = 3,
    extra: dict[str, Any] | None = None,
) -> str:
    """Encode a MeshCentral AES-256-GCM login token matching meshcentral.js:encodeCookie."""
    key = _decode_login_key_bytes(login_cookie_key_hex)
    user_id = username if username.startswith("user/") else f"user/{domain}/{username}"
    payload: dict[str, Any] = {
        "u": user_id,
        "a": action,
        "time": int(time.time()),
    }
    if extra:
        payload.update(extra)
    plaintext = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    iv = os.urandom(12)
    ct_and_tag = AESGCM(key).encrypt(iv, plaintext, None)
    ct, tag = ct_and_tag[:-16], ct_and_tag[-16:]
    encoded = base64.b64encode(iv + tag + ct).decode("ascii")
    return encoded.replace("+", "@").replace("/", "$")


def decode_login_token(token: str, login_cookie_key_hex: str) -> dict[str, Any]:
    """Decode a MeshCentral AES-256-GCM login token (used in tests & verification)."""
    key = _decode_login_key_bytes(login_cookie_key_hex)
    b64 = token.replace("@", "+").replace("$", "/")
    pad = "=" * (-len(b64) % 4)
    raw = base64.b64decode(b64 + pad)
    if len(raw) < 29:
        raise MeshCentralError("Login token is truncated")
    iv, tag, ct = raw[:12], raw[12:28], raw[28:]
    plaintext = AESGCM(key).decrypt(iv, ct + tag, None)
    return json.loads(plaintext.decode("utf-8"))


def mesh_id_to_hex(mesh_id: str) -> str:
    """Convert MeshCentral mesh ID (`mesh//<b64@$>` or raw suffix) into uppercase hex."""
    cleaned = mesh_id.strip()
    if "/" in cleaned:
        cleaned = cleaned.split("/")[-1]
    if re.fullmatch(r"[0-9a-fA-F]{64}", cleaned):
        return cleaned.upper()
    b64 = cleaned.replace("@", "+").replace("$", "/")
    pad = "=" * (-len(b64) % 4)
    try:
        return base64.b64decode(b64 + pad).hex().upper()
    except Exception as exc:
        raise MeshCentralError(f"Invalid MeshCentral mesh ID: {mesh_id!r}") from exc


def normalize_mesh_node_suffix(mesh_node_id: str) -> str:
    """Return the canonical MeshCentral modified-base64 node suffix (without `node//`).

    MeshCentral identifies devices internally as `node/<domain>/<64-char-base64@$>`
    (the 48-byte SHA-384 hash of the agent's public key, base64-encoded with `+` -> `@`
    and `/` -> `$`). Local `meshagent -nodeid` commands emit that same 48-byte hash as
    96 hex characters, so we transparently convert 96-char hex IDs into MeshCentral's
    canonical 64-char modified-base64 form.
    """
    raw = mesh_node_id.strip()
    if raw.startswith("node/"):
        parts = raw.split("/", 2)
        raw = parts[-1] if len(parts) == 3 else raw
    if raw.lower().startswith("0x") and len(raw) == 98:
        raw = raw[2:]
    if re.fullmatch(r"[0-9a-fA-F]{96}", raw):
        raw = (
            base64.b64encode(bytes.fromhex(raw))
            .decode("ascii")
            .replace("+", "@")
            .replace("/", "$")
        )
    if not _SAFE_NODE_SUFFIX_RE.fullmatch(raw):
        raise MeshCentralError("Invalid MeshCentral node identifier")
    return raw


def tenant_mesh_username(tenant_id: str) -> str:
    compact = re.sub(r"[^a-z0-9]", "", tenant_id.lower())[:16] or "default"
    username = f"omk_{compact}"
    if not _SAFE_MESH_USER_RE.fullmatch(username):
        raise MeshCentralError("Could not derive safe MeshCentral username for tenant")
    return username


def tenant_mesh_group_name(tenant: Tenant) -> str:
    slug = re.sub(r"[^a-z0-9-]", "-", (tenant.slug or "default").lower()).strip("-")[:40] or "default"
    return f"omk-{slug}"


def _control_ws_url(settings: Settings) -> str:
    base = (settings.meshcentral_internal_url or settings.meshcentral_public_url).strip().rstrip("/")
    if not base:
        raise MeshCentralError("MeshCentral server URL is not configured")
    parsed = urlsplit(base)
    ws_scheme = "wss" if parsed.scheme == "https" else "ws"
    return f"{ws_scheme}://{parsed.netloc}/control.ashx"


def _control_auth_headers(settings: Settings) -> tuple[str, dict[str, str]]:
    """Build authenticated control.ashx WebSocket URL & headers for the Hub service admin."""
    ws_url = _control_ws_url(settings)
    admin_user = (settings.meshcentral_admin_user or "omk_system").strip()
    admin_pass = (settings.meshcentral_admin_pass or "").strip()
    if admin_user and admin_pass:
        u_b64 = base64.b64encode(admin_user.encode("utf-8")).decode("ascii")
        p_b64 = base64.b64encode(admin_pass.encode("utf-8")).decode("ascii")
        return ws_url, {"x-meshauth": f"{u_b64},{p_b64}"}
    if settings.meshcentral_login_cookie_key.strip():
        tok = encode_login_token(admin_user, settings.meshcentral_login_cookie_key)
        return f"{ws_url}?auth={tok}", {}
    raise MeshCentralError("MeshCentral admin credentials are not configured")


async def _mesh_ws_exchange(
    settings: Settings,
    actions: list[dict[str, Any]],
    *,
    timeout_seconds: float = 15.0,
) -> dict[str, dict[str, Any]]:
    """Execute one or more control actions against MeshCentral over control.ashx."""
    try:
        import websockets
    except ImportError as exc:
        raise MeshCentralError("Python 'websockets' package is required for MeshCentral control") from exc

    ws_url, headers = _control_auth_headers(settings)
    results: dict[str, dict[str, Any]] = {}
    pending_ids = set()
    tagged_actions: list[dict[str, Any]] = []
    for idx, act in enumerate(actions):
        rid = str(act.get("responseid") or f"omk_{idx}_{secrets.token_hex(4)}")
        item = dict(act)
        item["responseid"] = rid
        tagged_actions.append(item)
        pending_ids.add(rid)

    connect_kwargs: dict[str, Any] = {
        "open_timeout": timeout_seconds,
        "close_timeout": 5,
        "max_size": 8 * 1024 * 1024,
    }
    if headers:
        connect_kwargs["additional_headers"] = headers

    try:
        async with websockets.connect(ws_url, **connect_kwargs) as ws:
            for item in tagged_actions:
                await ws.send(json.dumps(item))

            deadline = time.monotonic() + timeout_seconds
            while pending_ids:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise MeshCentralError("Timed out waiting for MeshCentral control response")
                raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
                if not isinstance(raw, str):
                    continue
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if not isinstance(msg, dict):
                    continue
                rid = msg.get("responseid")
                if isinstance(rid, str) and rid in pending_ids:
                    results[rid] = msg
                    pending_ids.remove(rid)
                # Some MeshCentral responses (e.g. meshes / nodes) omit responseid when unsolicited
                elif msg.get("action") in {"meshes", "nodes"}:
                    for item in tagged_actions:
                        if item.get("action") == msg.get("action") and item["responseid"] in pending_ids:
                            results[item["responseid"]] = msg
                            pending_ids.remove(item["responseid"])
                            break
    except MeshCentralError:
        raise
    except Exception as exc:
        raise MeshCentralError(f"MeshCentral control connection failed: {exc}") from exc

    return results


async def get_or_create_tenant_settings(
    session: AsyncSession, tenant_id: str
) -> TenantSettings:
    row = await session.get(TenantSettings, tenant_id)
    if row is None:
        row = TenantSettings(tenant_id=tenant_id)
        session.add(row)
        await session.flush()
    return row


async def ensure_tenant_mesh(
    session: AsyncSession,
    tenant: Tenant,
    settings: Settings,
) -> TenantSettings:
    """Idempotently provision an isolated MeshCentral Device Group + non-admin User for this tenant."""
    if not is_meshcentral_configured(settings):
        raise MeshCentralError("MeshCentral is not configured on this Hub")

    ts = await get_or_create_tenant_settings(session, tenant.id)
    if ts.mesh_group_id and ts.mesh_group_hex and ts.mesh_username:
        return ts

    group_name = tenant_mesh_group_name(tenant)
    mesh_user = ts.mesh_username or tenant_mesh_username(tenant.id)
    mesh_group_id = ts.mesh_group_id

    # 1. Check existing device groups first to keep provisioning 100% idempotent
    res_meshes = await _mesh_ws_exchange(
        settings, [{"action": "meshes", "responseid": "list_meshes"}]
    )
    meshes_payload = res_meshes.get("list_meshes", {}).get("meshes") or []
    if not mesh_group_id:
        for m in meshes_payload:
            if isinstance(m, dict) and m.get("name") == group_name:
                mesh_group_id = str(m.get("_id") or "")
                break

    # 2. Create isolated device group (meshtype=2 = agent-based desktop/terminal/files)
    if not mesh_group_id:
        res_create = await _mesh_ws_exchange(
            settings,
            [
                {
                    "action": "createmesh",
                    "meshname": group_name,
                    "meshtype": 2,
                    "desc": f"OpenMeerkat isolated tenant group ({tenant.slug})",
                    "responseid": "create_mesh",
                }
            ],
        )
        created = res_create.get("create_mesh", {})
        mesh_group_id = str(created.get("meshid") or "")
        if not mesh_group_id:
            # Re-list in case MeshCentral returned result="ok" without echoing meshid
            res_retry = await _mesh_ws_exchange(
                settings, [{"action": "meshes", "responseid": "list_meshes_2"}]
            )
            for m in res_retry.get("list_meshes_2", {}).get("meshes") or []:
                if isinstance(m, dict) and m.get("name") == group_name:
                    mesh_group_id = str(m.get("_id") or "")
                    break
        if not mesh_group_id:
            raise MeshCentralError(f"MeshCentral failed to create tenant device group: {created}")

    # 3. Create dedicated non-admin MeshCentral user (`siteadmin: 0`) for this tenant
    random_pass = secrets.token_urlsafe(32)
    await _mesh_ws_exchange(
        settings,
        [
            {
                "action": "adduser",
                "username": mesh_user,
                "pass": random_pass,
                "realname": f"{tenant.name} (OpenMeerkat)",
                "siteadmin": 0,
                "responseid": "add_user",
            }
        ],
    )
    # 4. Bind that non-admin user ONLY to this tenant's single Mesh group
    await _mesh_ws_exchange(
        settings,
        [
            {
                "action": "addmeshuser",
                "meshid": mesh_group_id,
                "userid": f"user//{mesh_user}",
                "meshadmin": 0xFFFFFFFF,
                "responseid": "bind_user",
            }
        ],
    )

    ts.mesh_group_id = mesh_group_id
    ts.mesh_group_hex = mesh_id_to_hex(mesh_group_id)
    ts.mesh_username = mesh_user
    await session.flush()
    log.info(
        "Provisioned isolated MeshCentral group=%s user=%s for tenant=%s",
        mesh_group_id,
        mesh_user,
        tenant.slug,
    )
    return ts


async def list_tenant_nodes(
    mesh_group_id: str,
    settings: Settings,
) -> list[dict[str, Any]]:
    """List ONLY MeshCentral devices inside this tenant's isolated device group."""
    if not mesh_group_id:
        return []
    res = await _mesh_ws_exchange(
        settings,
        [{"action": "nodes", "meshid": mesh_group_id, "responseid": "list_nodes"}],
    )
    nodes_map = res.get("list_nodes", {}).get("nodes") or {}
    raw_list: list[dict[str, Any]] = []
    if isinstance(nodes_map, dict):
        group_nodes = nodes_map.get(mesh_group_id) or []
        if isinstance(group_nodes, list):
            raw_list = [n for n in group_nodes if isinstance(n, dict)]
    elif isinstance(nodes_map, list):
        raw_list = [
            n for n in nodes_map
            if isinstance(n, dict) and n.get("meshid") == mesh_group_id
        ]

    out: list[dict[str, Any]] = []
    for n in raw_list:
        full_id = str(n.get("_id") or "")
        if not full_id:
            continue
        conn = int(n.get("conn") or 0)
        out.append(
            {
                "mesh_node_id": full_id,
                "node_suffix": full_id.split("/")[-1],
                "name": str(n.get("name") or ""),
                "osdesc": str(n.get("osdesc") or ""),
                "ip": str(n.get("ip") or ""),
                "online": bool(conn & 1),
                "conn": conn,
            }
        )
    return out


def build_session_url(
    *,
    mesh_username: str,
    mesh_node_id: str,
    mode: str,
    settings: Settings,
    hide: int = 29,
) -> str:
    """Create a short-lived signed MeshCentral URL scoped strictly to this tenant's non-admin user.

    MeshCentral URL-handling requirements:
    1. Pass `node=<canonical_suffix>` so `webserver.js` injects `currentNode`
       server-side, fetches only that single device, and hides Back buttons.
    2. Keep `@` and `$` unencoded (`safe="@$"`) because MeshCentral's client
       `parseUriArgs()` does NOT call `decodeURIComponent()` and `isSafeString2()`
       deletes any query parameter containing `%` (such as `%40` or `%24`).
    3. Default `hide=29` (1=masthead, 4=footer, 8=title, 16=left sidebar) keeps
       the 24px device sub-tab bar cleanly allocated in row 2 instead of having
       `go(x)` unhide `#topbar` into a 0px grid row over the Connect toolbar.
    """
    if not is_meshcentral_configured(settings):
        raise MeshCentralError("MeshCentral is not configured on this Hub")
    normalized_mode = (mode or "desktop").strip().lower()
    if normalized_mode not in VIEWMODES:
        raise MeshCentralError("mode must be one of: desktop, terminal, files")

    node_suffix = normalize_mesh_node_suffix(mesh_node_id)
    login_token = encode_login_token(mesh_username, settings.meshcentral_login_cookie_key)
    base = settings.meshcentral_public_url.strip().rstrip("/")
    params: dict[str, Any] = {
        "login": login_token,
        "node": node_suffix,
        "gotonode": node_suffix,
        "viewmode": VIEWMODES[normalized_mode],
    }
    if hide:
        params["hide"] = int(hide)
    qs = urlencode(params, safe="@$")
    return f"{base}/?{qs}"


def build_console_url(
    *,
    mesh_username: str,
    settings: Settings,
    hide: int = 5,
) -> str:
    """Create a signed zero-login SSO URL for the tenant's full isolated MeshCentral console.

    `hide=5` (masthead + footer) seamlessly embeds the full MeshCentral workspace
    (My Devices, Device Groups, Desktop/Terminal/Files, My Files, My Events, Agent
    Downloads) inside the OpenMeerkat Portal while keeping the session locked strictly
    to this tenant's non-admin MeshCentral user (`siteadmin=0`).
    """
    if not is_meshcentral_configured(settings):
        raise MeshCentralError("MeshCentral is not configured on this Hub")
    login_token = encode_login_token(mesh_username, settings.meshcentral_login_cookie_key)
    base = settings.meshcentral_public_url.strip().rstrip("/")
    params: dict[str, Any] = {"login": login_token}
    if hide:
        params["hide"] = int(hide)
    return f"{base}/?{urlencode(params, safe='@$')}"


def build_install_commands(
    mesh_group_hex: str,
    settings: Settings,
) -> dict[str, str]:
    """Generate copy-paste MeshAgent install commands scoped strictly to this tenant's Mesh group."""
    base = settings.meshcentral_public_url.strip().rstrip("/")
    parsed = urlsplit(base)
    host = parsed.netloc
    return {
        "server_url": base,
        "mesh_id_hex": mesh_group_hex,
        "linux_sh": (
            f'curl -fsSL "{base}/meshagents?script=1" -o /tmp/meshinstall.sh '
            f'&& sudo bash /tmp/meshinstall.sh "{base}" "{mesh_group_hex}"'
        ),
        "macos_sh": (
            f'curl -fsSL "{base}/meshagents?id=10005&meshid={mesh_group_hex}&installflags=0" '
            f'-o /tmp/openmeerkat-mesh-macos.dl '
            f'&& (unzip -oq /tmp/openmeerkat-mesh-macos.dl -d /tmp/omk-mesh-pkg 2>/dev/null '
            f'&& sudo installer -pkg "$(ls /tmp/omk-mesh-pkg/*.pkg | head -n1)" -target / '
            f'|| sudo installer -pkg /tmp/openmeerkat-mesh-macos.dl -target /)'
        ),
        "windows_ps1": (
            f'Invoke-WebRequest -Uri "{base}/meshagents?id=4&meshid={mesh_group_hex}&installflags=0" '
            f'-OutFile "$env:TEMP\\openmeerkat-mesh.exe"; '
            f'Start-Process -FilePath "$env:TEMP\\openmeerkat-mesh.exe" '
            f'-ArgumentList \'-fullinstall\', \'--meshServiceName=openmeerkat-mesh\', \'--companyName=OpenMeerkat\', \'--displayName="OpenMeerkat Remote"\' -Wait'
        ),
        "msh_url": f"{base}/meshsettings?id={mesh_group_hex}",
        "host": host,
    }
