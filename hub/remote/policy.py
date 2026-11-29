from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Callable


class CommandPolicyError(ValueError):
    pass


@dataclass(frozen=True)
class CommandPolicy:
    destructive: bool
    validate: Callable[[dict], dict]
    timeout_seconds: int = 60
    emergency: bool = False


def _empty(payload: dict) -> dict:
    if payload:
        raise CommandPolicyError("ping does not accept a payload")
    return {}


_NODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_CONTAINER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


def _proxmox_guest(payload: dict) -> dict:
    if set(payload) != {"node", "guest_type", "vmid"}:
        raise CommandPolicyError("Proxmox actions require only node, guest_type, and vmid")
    node = payload.get("node")
    guest_type = payload.get("guest_type")
    vmid = payload.get("vmid")
    if not isinstance(node, str) or not _NODE.fullmatch(node):
        raise CommandPolicyError("invalid Proxmox node")
    if guest_type not in {"qemu", "lxc"}:
        raise CommandPolicyError("guest_type must be qemu or lxc")
    if isinstance(vmid, bool) or not isinstance(vmid, int) or not 100 <= vmid <= 999999999:
        raise CommandPolicyError("vmid must be an integer from 100 to 999999999")
    return {"node": node, "guest_type": guest_type, "vmid": vmid}


_IMAGE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:+-]{0,254}$")


def _docker_image(payload: dict) -> dict:
    if set(payload) != {"image"}:
        raise CommandPolicyError("Docker pull requires only image")
    image = payload.get("image")
    if (
        not isinstance(image, str) or not _IMAGE.fullmatch(image)
        or ".." in image or "@" in image
    ):
        raise CommandPolicyError("invalid or digest-pinned image reference")
    return {"image": image}


def _docker_container(payload: dict) -> dict:
    if set(payload) != {"container"}:
        raise CommandPolicyError("Docker container action requires only container")
    container = payload.get("container")
    if not isinstance(container, str) or not _CONTAINER.fullmatch(container):
        raise CommandPolicyError("invalid container name")
    return {"container": container}


_DIAGNOSTICS = {
    "uptime", "disk_usage", "memory", "network",
    "failed_services", "recent_errors",
}


def _diagnostic(payload: dict) -> dict:
    if set(payload) != {"diagnostic"} or payload.get("diagnostic") not in _DIAGNOSTICS:
        raise CommandPolicyError("diagnostic is not allowlisted")
    return {"diagnostic": payload["diagnostic"]}


def _migrate_hub(payload: dict) -> dict:
    allowed_keys = {"hub_url", "enrollment_token", "verify_tls"}
    if not set(payload).issubset(allowed_keys) or "hub_url" not in payload:
        raise CommandPolicyError(
            "migrate_hub requires hub_url and optional enrollment_token / verify_tls"
        )
    raw_url = payload.get("hub_url")
    if not isinstance(raw_url, str) or len(raw_url.strip()) > 512:
        raise CommandPolicyError("invalid hub_url")
    from urllib.parse import urlsplit

    url = raw_url.strip().rstrip("/")
    parsed = urlsplit(url)
    is_local_http = parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if parsed.scheme != "https" and not is_local_http:
        raise CommandPolicyError("hub_url must use https:// (or http://localhost for dev)")
    if not parsed.netloc:
        raise CommandPolicyError("hub_url must include a host")
    out: dict = {"hub_url": url}
    if "enrollment_token" in payload and payload["enrollment_token"] is not None:
        tok = payload["enrollment_token"]
        if not isinstance(tok, str) or not tok.strip() or len(tok) > 512:
            raise CommandPolicyError("invalid enrollment_token")
        out["enrollment_token"] = tok.strip()
    if "verify_tls" in payload:
        if not isinstance(payload["verify_tls"], bool):
            raise CommandPolicyError("verify_tls must be a boolean")
        out["verify_tls"] = payload["verify_tls"]
    return out


_MESH_HEX = re.compile(r"^[0-9A-Fa-f]{64}$")


def _meshagent_install(payload: dict) -> dict:
    if set(payload) != {"server_url", "mesh_id_hex"}:
        raise CommandPolicyError("meshagent_install requires only server_url and mesh_id_hex")
    raw_url = payload.get("server_url")
    mesh_hex = payload.get("mesh_id_hex")
    if not isinstance(raw_url, str) or len(raw_url.strip()) > 256:
        raise CommandPolicyError("invalid server_url")
    if not isinstance(mesh_hex, str) or not _MESH_HEX.fullmatch(mesh_hex.strip()):
        raise CommandPolicyError("mesh_id_hex must be a 64-character hex MeshID")
    from urllib.parse import urlsplit

    url = raw_url.strip().rstrip("/")
    parsed = urlsplit(url)
    is_local_http = parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1"}
    if (parsed.scheme != "https" and not is_local_http) or not parsed.netloc:
        raise CommandPolicyError("server_url must be a valid https:// URL")
    return {"server_url": url, "mesh_id_hex": mesh_hex.strip().upper()}


def _meshagent_uninstall(payload: dict) -> dict:
    if payload:
        raise CommandPolicyError("meshagent_uninstall does not accept a payload")
    return {}


_VERSION_TAG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")
_SHA256_HEX = re.compile(r"^[0-9A-Fa-f]{64}$")


def _agent_update(payload: dict) -> dict:
    allowed_keys = {"version", "download_url", "sha256", "restart"}
    required_keys = {"version", "download_url", "sha256"}
    if not set(payload).issubset(allowed_keys) or not required_keys.issubset(payload):
        raise CommandPolicyError(
            "agent_update requires version, download_url, sha256, and optional restart"
        )
    version = payload.get("version")
    raw_url = payload.get("download_url")
    sha256_hex = payload.get("sha256")
    restart = payload.get("restart", True)

    if not isinstance(version, str) or not _VERSION_TAG.fullmatch(version.strip()):
        raise CommandPolicyError("invalid target version")
    if not isinstance(raw_url, str) or len(raw_url.strip()) > 512:
        raise CommandPolicyError("invalid download_url")
    if not isinstance(sha256_hex, str) or not _SHA256_HEX.fullmatch(sha256_hex.strip()):
        raise CommandPolicyError("sha256 must be a 64-character hex digest")
    if not isinstance(restart, bool):
        raise CommandPolicyError("restart must be a boolean")

    from urllib.parse import urlsplit

    url = raw_url.strip()
    parsed = urlsplit(url)
    is_local_http = parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1"}
    if (parsed.scheme != "https" and not is_local_http) or not parsed.netloc:
        raise CommandPolicyError("download_url must be a valid https:// URL")

    return {
        "version": version.strip(),
        "download_url": url,
        "sha256": sha256_hex.strip().lower(),
        "restart": restart,
    }


POLICIES: dict[str, CommandPolicy] = {
    "ping": CommandPolicy(destructive=False, validate=_empty),
    "proxmox_start": CommandPolicy(destructive=False, validate=_proxmox_guest, timeout_seconds=120),
    "proxmox_shutdown": CommandPolicy(destructive=True, validate=_proxmox_guest, timeout_seconds=120),
    "proxmox_reboot": CommandPolicy(destructive=True, validate=_proxmox_guest, timeout_seconds=120),
    "docker_pull_image": CommandPolicy(destructive=False, validate=_docker_image, timeout_seconds=900),
    "docker_restart_container": CommandPolicy(
        destructive=True, validate=_docker_container, timeout_seconds=90
    ),
    "docker_stop_container": CommandPolicy(
        destructive=True, validate=_docker_container, timeout_seconds=90
    ),
    "docker_update_container": CommandPolicy(
        destructive=True, validate=_docker_container, timeout_seconds=900
    ),
    "diagnostic_run": CommandPolicy(
        destructive=False, validate=_diagnostic, timeout_seconds=30, emergency=True
    ),
    "migrate_hub": CommandPolicy(
        destructive=True, validate=_migrate_hub, timeout_seconds=60
    ),
    "meshagent_install": CommandPolicy(
        destructive=False, validate=_meshagent_install, timeout_seconds=180
    ),
    "meshagent_uninstall": CommandPolicy(
        destructive=True, validate=_meshagent_uninstall, timeout_seconds=120
    ),
    "agent_update": CommandPolicy(
        destructive=False, validate=_agent_update, timeout_seconds=180
    ),
}


def validate_command(action: str, payload: dict) -> tuple[CommandPolicy, dict]:
    policy = POLICIES.get(action)
    if policy is None:
        raise CommandPolicyError("action is not allowed")
    if not isinstance(payload, dict):
        raise CommandPolicyError("payload must be an object")
    return policy, policy.validate(payload)
