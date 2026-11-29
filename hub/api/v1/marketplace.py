"""Open-Source Plugin & Collector Marketplace API.

Loads the canonical MIT-licensed community registry from `plugins/registry.json`,
tracks per-tenant installed plugins + custom community imports in `installed_plugins`,
and generates 1-line Linux/macOS/Windows install scripts for the Go Edge Agent.
"""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hub.config import get_settings
from hub.db.session import get_session
from hub.deps import Principal, authenticate, get_tenant_id, require_admin
from hub.models.plugin import InstalledPlugin
from hub.repositories import remote as remote_repo

router = APIRouter()

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,62}$")
_ALLOWED_COLLECTOR_TYPES = {"http_json", "tcp_tls", "exec"}


def _registry_path() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "plugins" / "registry.json"
        if candidate.is_file():
            return candidate
    return Path("/app/plugins/registry.json")


def load_open_source_registry() -> dict[str, Any]:
    path = _registry_path()
    if not path.is_file():
        return {
            "schema_version": "1.0",
            "registry_name": "OpenMeerkat Open-Source Plugin Registry",
            "repository": "https://github.com/fortytwo-oclock/meerkat42",
            "license": "MIT",
            "plugins": [],
        }
    return json.loads(path.read_text(encoding="utf-8"))


def _default_config_for(plugin: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for field in plugin.get("config_fields") or []:
        key = str(field.get("key") or "").strip()
        if key:
            out[key] = str(field.get("default") or "")
    return out


def _build_agent_manifest(plugin: dict[str, Any], config: dict[str, str]) -> dict[str, Any]:
    merged_cfg = _default_config_for(plugin)
    for k, v in (config or {}).items():
        merged_cfg[str(k)] = str(v)
    return {
        "slug": plugin["slug"],
        "name": plugin.get("name") or plugin["slug"],
        "interval_sec": int(plugin.get("interval_sec") or 30),
        "enabled": True,
        "config": merged_cfg,
        "collector": plugin.get("collector") or {},
    }


def _render_install_commands(slug: str, agent_manifest: dict[str, Any], base_url: str) -> dict[str, str]:
    manifest_json = json.dumps(agent_manifest, indent=2)
    b64 = base64.b64encode(manifest_json.encode("utf-8")).decode("ascii")
    linux_cmd = (
        f"sudo mkdir -p /etc/openmeerkat/plugins.d && "
        f"printf '%s' '{b64}' | base64 -d | sudo tee /etc/openmeerkat/plugins.d/{slug}.json >/dev/null && "
        f"echo 'Installed OpenMeerkat plugin: {slug}'"
    )
    windows_cmd = (
        f"$dir = Join-Path $env:ProgramData 'OpenMeerkat\\plugins.d'; "
        f"New-Item -ItemType Directory -Force -Path $dir | Out-Null; "
        f"[IO.File]::WriteAllText((Join-Path $dir '{slug}.json'), "
        f"[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{b64}'))); "
        f"Write-Host 'Installed OpenMeerkat plugin: {slug}'"
    )
    quick_url = f"{base_url.rstrip('/')}/api/v1/marketplace/install-script/{slug}"
    return {
        "linux_macos": linux_cmd,
        "windows_powershell": windows_cmd,
        "quick_curl": f"curl -fsSL {quick_url} | sudo sh",
        "manifest_json": manifest_json,
    }


class InstallPluginRequest(BaseModel):
    config: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True


class CustomPluginRequest(BaseModel):
    slug: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    tagline: str = Field(default="Custom open-source collector plugin", max_length=240)
    description: str = Field(default="", max_length=2000)
    category: str = Field(default="servers", max_length=40)
    license: str = Field(default="MIT", max_length=40)
    platforms: list[str] = Field(default_factory=lambda: ["linux", "macos", "windows"])
    interval_sec: int = Field(default=30, ge=5, le=3600)
    collector: dict[str, Any]
    config: dict[str, str] = Field(default_factory=dict)
    source_url: str | None = Field(default=None, max_length=500)


@router.get("/marketplace/plugins")
async def list_marketplace_plugins(
    request: Request,
    category: str | None = Query(default=None),
    platform: str | None = Query(default=None),
    q: str | None = Query(default=None),
    installed_only: bool = Query(default=False),
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    _: Principal = Depends(authenticate),
) -> dict:
    """List all open-source registry plugins and tenant custom plugins with install status."""
    registry = load_open_source_registry()
    rows = (
        await session.execute(
            select(InstalledPlugin).where(InstalledPlugin.tenant_id == tenant_id)
        )
    ).scalars().all()
    installed_by_slug = {row.slug: row for row in rows}

    settings = get_settings()
    base_url = (settings.cloud_primary_url or str(request.base_url)).rstrip("/")

    items: list[dict[str, Any]] = []
    seen_slugs: set[str] = set()

    for raw in registry.get("plugins") or []:
        slug = str(raw.get("slug") or "")
        if not slug:
            continue
        seen_slugs.add(slug)
        inst = installed_by_slug.get(slug)
        cfg = dict(inst.config) if inst else _default_config_for(raw)
        agent_manifest = _build_agent_manifest(raw, cfg)
        items.append(
            {
                **raw,
                "source": "registry",
                "installed": inst is not None and bool(inst.enabled),
                "installed_config": cfg,
                "installed_at": inst.created_at.isoformat() if inst else None,
                "install": _render_install_commands(slug, agent_manifest, base_url),
            }
        )

    for slug, inst in installed_by_slug.items():
        if slug in seen_slugs:
            continue
        manifest = dict(inst.manifest or {})
        cfg = dict(inst.config or {})
        agent_manifest = _build_agent_manifest({"slug": slug, "name": inst.name, **manifest}, cfg)
        items.append(
            {
                "slug": slug,
                "name": inst.name,
                "tagline": manifest.get("tagline") or "Custom open-source collector",
                "description": manifest.get("description") or "",
                "category": manifest.get("category") or "servers",
                "author": manifest.get("author") or (inst.installed_by or "Workspace"),
                "license": manifest.get("license") or "MIT",
                "version": manifest.get("version") or "1.0.0",
                "platforms": manifest.get("platforms") or ["linux", "macos", "windows"],
                "tags": manifest.get("tags") or ["custom"],
                "interval_sec": int(manifest.get("interval_sec") or 30),
                "collector": manifest.get("collector") or {},
                "config_fields": manifest.get("config_fields") or [],
                "metrics": manifest.get("metrics") or [],
                "recommended_alerts": manifest.get("recommended_alerts") or [],
                "source_url": manifest.get("source_url") or registry.get("repository"),
                "source": "custom",
                "installed": bool(inst.enabled),
                "installed_config": cfg,
                "installed_at": inst.created_at.isoformat() if inst.created_at else None,
                "install": _render_install_commands(slug, agent_manifest, base_url),
            }
        )

    # Category counts across full catalog before filtering
    category_counts: dict[str, int] = {}
    for item in items:
        cat = str(item.get("category") or "servers")
        category_counts[cat] = category_counts.get(cat, 0) + 1

    filtered = items
    if category and category != "all":
        filtered = [i for i in filtered if str(i.get("category") or "").lower() == category.lower()]
    if platform and platform != "all":
        filtered = [
            i for i in filtered
            if platform.lower() in [str(p).lower() for p in (i.get("platforms") or [])]
        ]
    if installed_only:
        filtered = [i for i in filtered if i.get("installed")]
    if q and q.strip():
        needle = q.strip().lower()
        filtered = [
            i for i in filtered
            if needle in str(i.get("name", "")).lower()
            or needle in str(i.get("slug", "")).lower()
            or needle in str(i.get("tagline", "")).lower()
            or needle in str(i.get("description", "")).lower()
            or any(needle in str(t).lower() for t in (i.get("tags") or []))
        ]

    return {
        "registry_name": registry.get("registry_name"),
        "repository": registry.get("repository"),
        "license": registry.get("license", "MIT"),
        "total": len(filtered),
        "installed_count": sum(1 for i in items if i.get("installed")),
        "categories": category_counts,
        "plugins": filtered,
    }


@router.post("/marketplace/plugins/{slug}/install")
async def install_marketplace_plugin(
    slug: str,
    body: InstallPluginRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(require_admin),
) -> dict:
    """Enable an open-source marketplace plugin for this workspace and save its config."""
    clean_slug = slug.strip().lower()
    if not _SLUG_RE.match(clean_slug):
        raise HTTPException(status_code=422, detail="Invalid plugin slug")

    registry = load_open_source_registry()
    reg_plugin = next(
        (p for p in (registry.get("plugins") or []) if str(p.get("slug", "")).lower() == clean_slug),
        None,
    )

    existing = (
        await session.execute(
            select(InstalledPlugin).where(
                InstalledPlugin.tenant_id == tenant_id,
                InstalledPlugin.slug == clean_slug,
            )
        )
    ).scalar_one_or_none()

    if reg_plugin is None and existing is None:
        raise HTTPException(status_code=404, detail="Plugin not found in open-source registry")

    plugin_def = reg_plugin if reg_plugin is not None else dict(existing.manifest or {"slug": clean_slug})
    merged_cfg = _default_config_for(plugin_def)
    for k, v in (body.config or {}).items():
        merged_cfg[str(k)] = str(v)

    if existing is None:
        row = InstalledPlugin(
            tenant_id=tenant_id,
            slug=clean_slug,
            name=str(plugin_def.get("name") or clean_slug),
            source="registry",
            manifest=plugin_def,
            config=merged_cfg,
            enabled=body.enabled,
            installed_by=principal.label,
        )
        session.add(row)
    else:
        existing.config = merged_cfg
        existing.enabled = body.enabled
        if reg_plugin is not None:
            existing.manifest = reg_plugin
            existing.name = str(reg_plugin.get("name") or clean_slug)
        row = existing

    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="marketplace.plugin_install",
        target_type="plugin",
        target_id=clean_slug,
        details={"enabled": body.enabled, "source": row.source},
    )
    await session.commit()

    settings = get_settings()
    base_url = (settings.cloud_primary_url or str(request.base_url)).rstrip("/")
    agent_manifest = _build_agent_manifest({"slug": clean_slug, **plugin_def}, merged_cfg)
    return {
        "ok": True,
        "slug": clean_slug,
        "installed": bool(row.enabled),
        "config": merged_cfg,
        "install": _render_install_commands(clean_slug, agent_manifest, base_url),
    }


@router.delete("/marketplace/plugins/{slug}/install")
async def uninstall_marketplace_plugin(
    slug: str,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(require_admin),
) -> dict:
    """Remove an installed plugin from this workspace."""
    clean_slug = slug.strip().lower()
    existing = (
        await session.execute(
            select(InstalledPlugin).where(
                InstalledPlugin.tenant_id == tenant_id,
                InstalledPlugin.slug == clean_slug,
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        raise HTTPException(status_code=404, detail="Plugin is not installed")
    await session.delete(existing)
    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="marketplace.plugin_uninstall",
        target_type="plugin",
        target_id=clean_slug,
        details={},
    )
    await session.commit()
    return {"ok": True, "slug": clean_slug, "installed": False}


@router.post("/marketplace/custom", status_code=201)
async def import_custom_plugin(
    body: CustomPluginRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(require_admin),
) -> dict:
    """Import a custom or community open-source plugin manifest into this workspace."""
    clean_slug = body.slug.strip().lower()
    if not _SLUG_RE.match(clean_slug):
        raise HTTPException(
            status_code=422,
            detail="Plugin slug must be 2-63 lowercase letters, numbers, hyphens, or underscores.",
        )
    collector_type = str(body.collector.get("type") or "").strip().lower()
    if collector_type not in _ALLOWED_COLLECTOR_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"collector.type must be one of {sorted(_ALLOWED_COLLECTOR_TYPES)}",
        )

    manifest = {
        "slug": clean_slug,
        "name": body.name.strip(),
        "tagline": body.tagline.strip(),
        "description": body.description.strip(),
        "category": body.category.strip().lower() or "servers",
        "license": body.license.strip() or "MIT",
        "version": "1.0.0",
        "platforms": body.platforms or ["linux", "macos", "windows"],
        "interval_sec": body.interval_sec,
        "collector": body.collector,
        "config_fields": [
            {"key": k, "label": k, "default": v} for k, v in (body.config or {}).items()
        ],
        "source_url": body.source_url,
    }

    existing = (
        await session.execute(
            select(InstalledPlugin).where(
                InstalledPlugin.tenant_id == tenant_id,
                InstalledPlugin.slug == clean_slug,
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        row = InstalledPlugin(
            tenant_id=tenant_id,
            slug=clean_slug,
            name=manifest["name"],
            source="custom",
            manifest=manifest,
            config=body.config,
            enabled=True,
            installed_by=principal.label,
        )
        session.add(row)
    else:
        existing.name = manifest["name"]
        existing.manifest = manifest
        existing.config = body.config
        existing.enabled = True
        row = existing

    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="marketplace.custom_plugin_import",
        target_type="plugin",
        target_id=clean_slug,
        details={"collector_type": collector_type},
    )
    await session.commit()

    settings = get_settings()
    base_url = (settings.cloud_primary_url or str(request.base_url)).rstrip("/")
    agent_manifest = _build_agent_manifest(manifest, body.config)
    return {
        "ok": True,
        "slug": clean_slug,
        "installed": True,
        "install": _render_install_commands(clean_slug, agent_manifest, base_url),
    }


@router.get("/marketplace/install-script/{slug}", response_class=PlainTextResponse)
async def download_plugin_install_script(slug: str) -> PlainTextResponse:
    """Public shell installer writing an open-source registry plugin to /etc/openmeerkat/plugins.d."""
    clean_slug = slug.strip().lower()
    registry = load_open_source_registry()
    reg_plugin = next(
        (p for p in (registry.get("plugins") or []) if str(p.get("slug", "")).lower() == clean_slug),
        None,
    )
    if reg_plugin is None:
        raise HTTPException(status_code=404, detail="Plugin not found in open-source registry")

    agent_manifest = _build_agent_manifest(reg_plugin, _default_config_for(reg_plugin))
    manifest_json = json.dumps(agent_manifest, indent=2)
    b64 = base64.b64encode(manifest_json.encode("utf-8")).decode("ascii")
    script = (
        "#!/bin/sh\n"
        "set -e\n"
        f"# OpenMeerkat Open-Source Plugin Installer: {reg_plugin.get('name', clean_slug)} ({reg_plugin.get('license', 'MIT')})\n"
        "mkdir -p /etc/openmeerkat/plugins.d\n"
        f"printf '%s' '{b64}' | base64 -d > /etc/openmeerkat/plugins.d/{clean_slug}.json\n"
        f"chmod 644 /etc/openmeerkat/plugins.d/{clean_slug}.json\n"
        f"echo 'Installed OpenMeerkat plugin {clean_slug} -> /etc/openmeerkat/plugins.d/{clean_slug}.json'\n"
    )
    return PlainTextResponse(script, media_type="text/x-shellscript")
