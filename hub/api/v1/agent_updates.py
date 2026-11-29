"""Fleet-wide and per-node Over-the-Air (OTA) Go Edge Agent Update Push API."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from hub.config import get_settings
from hub.db.session import get_session
from hub.deps import Principal, authenticate, get_tenant_id, require_admin
from hub.repositories import groups as groups_repo
from hub.repositories import nodes as nodes_repo
from hub.repositories import remote as remote_repo
from hub.services.agent_updates import (
    AgentUpdateError,
    ReleaseManifest,
    fetch_release_manifest,
    is_go_agent_eligible,
    is_version_outdated,
)

router = APIRouter(prefix="/agent-updates")


def _node_update_row(node: Any, manifest: ReleaseManifest) -> dict[str, Any]:
    platform = getattr(node, "platform", None) or getattr(node, "os", None)
    arch = getattr(node, "arch", None)
    current_version = getattr(node, "agent_version", None)
    online = str(getattr(node, "status", "") or "").lower() == "online"
    eligible = is_go_agent_eligible(platform, arch, current_version)
    artifact = manifest.resolve_artifact(platform, arch) if eligible else None
    outdated = is_version_outdated(current_version, manifest.version) if eligible else False
    return {
        "node_id": node.node_id,
        "hostname": node.hostname or node.node_id,
        "platform": platform,
        "arch": arch,
        "status": node.status,
        "online": online,
        "current_version": current_version,
        "eligible": eligible,
        "artifact_available": artifact is not None,
        "target_filename": artifact["filename"] if artifact else None,
        "outdated": outdated,
    }


@router.get("/latest")
async def get_latest_agent_release(
    version: str | None = Query(default=None, max_length=64),
    refresh: bool = Query(default=False),
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    _: Principal = Depends(authenticate),
) -> dict[str, Any]:
    """Return latest available agent release, verified checksum targets, and tenant fleet status."""
    settings = get_settings()
    try:
        manifest = await fetch_release_manifest(
            settings, version=version, force_refresh=refresh
        )
    except AgentUpdateError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    tenant_nodes = await nodes_repo.list_for_tenant(session, tenant_id)
    node_rows = [_node_update_row(n, manifest) for n in tenant_nodes]
    eligible_rows = [r for r in node_rows if r["eligible"]]
    online_updatable = sum(1 for r in eligible_rows if r["online"] and r["artifact_available"])
    outdated_count = sum(1 for r in eligible_rows if r["outdated"])
    up_to_date_count = sum(1 for r in eligible_rows if not r["outdated"])

    return {
        "latest_version": manifest.version,
        "release_url": manifest.release_url,
        "published_at": manifest.published_at,
        "repo": settings.agent_update_repo,
        "has_checksums": bool(manifest.checksums),
        "available_targets": sorted(
            fname for fname in manifest.checksums if fname in manifest.asset_urls
        ),
        "fleet": {
            "total_nodes": len(node_rows),
            "total_updatable": len(eligible_rows),
            "online_updatable": online_updatable,
            "outdated_count": outdated_count,
            "up_to_date_count": up_to_date_count,
        },
        "nodes": node_rows,
    }


class PushAgentUpdateRequest(BaseModel):
    node_ids: list[str] = Field(default_factory=list)
    group_slug: str | None = Field(default=None, max_length=64)
    version: str | None = Field(default=None, max_length=64)
    only_outdated: bool = True
    include_offline: bool = False
    restart: bool = True


@router.post("/push", status_code=status.HTTP_202_ACCEPTED)
async def push_fleet_agent_update(
    body: PushAgentUpdateRequest,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(require_admin),
) -> dict[str, Any]:
    """Queue SHA-256 verified `agent_update` commands to selected or all eligible nodes in this tenant."""
    settings = get_settings()
    if not settings.remote_commands_enabled:
        raise HTTPException(status_code=503, detail="Remote commands are disabled on this Hub.")

    try:
        manifest = await fetch_release_manifest(settings, version=body.version)
    except AgentUpdateError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    if not manifest.checksums:
        raise HTTPException(
            status_code=422,
            detail=f"Release {manifest.version} does not contain a SHA256SUMS manifest; refusing unverified push.",
        )

    target_group_id: str | None = None
    if body.group_slug:
        grp = await groups_repo.get_by_slug(session, tenant_id, body.group_slug)
        if grp is None:
            raise HTTPException(status_code=404, detail=f"Group '{body.group_slug}' not found")
        target_group_id = grp.id

    all_nodes = await nodes_repo.list_for_tenant(session, tenant_id)
    wanted_ids = {nid.strip() for nid in body.node_ids if nid.strip()}

    candidates = []
    for n in all_nodes:
        if wanted_ids and n.node_id not in wanted_ids:
            continue
        if target_group_id is not None and n.group_id != target_group_id:
            continue
        candidates.append(n)

    queued: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    for node in candidates:
        platform = getattr(node, "platform", None) or getattr(node, "os", None)
        arch = getattr(node, "arch", None)
        online = str(getattr(node, "status", "") or "").lower() == "online"

        if not is_go_agent_eligible(platform, arch, node.agent_version):
            skipped.append({"node_id": node.node_id, "reason": "not_go_edge_agent"})
            continue
        if not online and not body.include_offline:
            skipped.append({"node_id": node.node_id, "reason": "offline"})
            continue
        if body.only_outdated and not wanted_ids and not is_version_outdated(node.agent_version, manifest.version):
            skipped.append({"node_id": node.node_id, "reason": "already_up_to_date"})
            continue

        artifact = manifest.resolve_artifact(platform, arch)
        if artifact is None:
            skipped.append(
                {
                    "node_id": node.node_id,
                    "reason": f"no_verified_binary_for_{platform}_{arch}",
                }
            )
            continue

        row = await remote_repo.create(
            session,
            tenant_id=tenant_id,
            node_id=node.node_id,
            action="agent_update",
            payload={
                "version": artifact["version"],
                "download_url": artifact["download_url"],
                "sha256": artifact["sha256"],
                "restart": body.restart,
            },
            requested_by=principal.label,
            destructive=False,
            approval_required=False,
        )
        queued.append(
            {
                "node_id": node.node_id,
                "hostname": node.hostname or node.node_id,
                "command_id": row.id,
                "status": row.status,
                "filename": artifact["filename"],
                "sha256": artifact["sha256"],
            }
        )

    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="agent_updates.push",
        target_type="tenant",
        target_id=tenant_id,
        details={
            "target_version": manifest.version,
            "queued_count": len(queued),
            "skipped_count": len(skipped),
            "group_slug": body.group_slug,
            "node_ids": [q["node_id"] for q in queued],
        },
    )
    await session.commit()
    return {
        "ok": True,
        "target_version": manifest.version,
        "release_url": manifest.release_url,
        "queued_count": len(queued),
        "skipped_count": len(skipped),
        "queued": queued,
        "skipped": skipped,
    }


class SingleNodeUpdateRequest(BaseModel):
    version: str | None = Field(default=None, max_length=64)
    restart: bool = True


@router.post("/nodes/{node_id}", status_code=status.HTTP_202_ACCEPTED)
async def push_single_node_agent_update(
    node_id: str,
    body: SingleNodeUpdateRequest | None = None,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(require_admin),
) -> dict[str, Any]:
    """Queue a SHA-256 verified `agent_update` command for a single device."""
    settings = get_settings()
    if not settings.remote_commands_enabled:
        raise HTTPException(status_code=503, detail="Remote commands are disabled on this Hub.")

    node = await nodes_repo.get_for_tenant(session, tenant_id, node_id)
    if node is None:
        raise HTTPException(status_code=404, detail="Node not found")

    platform = getattr(node, "platform", None) or getattr(node, "os", None)
    arch = getattr(node, "arch", None)
    if not is_go_agent_eligible(platform, arch, node.agent_version):
        raise HTTPException(
            status_code=422,
            detail="Over-the-air agent updates are supported for Linux, macOS, and Windows Go Edge Agents (mobile apps update via App Store / Play Store).",
        )

    req_version = body.version if body else None
    req_restart = body.restart if body else True
    try:
        manifest = await fetch_release_manifest(settings, version=req_version)
    except AgentUpdateError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    artifact = manifest.resolve_artifact(platform, arch)
    if artifact is None:
        raise HTTPException(
            status_code=422,
            detail=f"Release {manifest.version} has no SHA-256 verified binary for {platform}/{arch}.",
        )

    row = await remote_repo.create(
        session,
        tenant_id=tenant_id,
        node_id=node.node_id,
        action="agent_update",
        payload={
            "version": artifact["version"],
            "download_url": artifact["download_url"],
            "sha256": artifact["sha256"],
            "restart": req_restart,
        },
        requested_by=principal.label,
        destructive=False,
        approval_required=False,
    )
    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="agent_updates.node_push",
        target_type="node",
        target_id=node.node_id,
        details={
            "command_id": row.id,
            "target_version": artifact["version"],
            "filename": artifact["filename"],
            "sha256": artifact["sha256"],
        },
    )
    await session.commit()
    return {
        "ok": True,
        "node_id": node.node_id,
        "command_id": row.id,
        "status": row.status,
        "target_version": artifact["version"],
        "filename": artifact["filename"],
        "sha256": artifact["sha256"],
    }
