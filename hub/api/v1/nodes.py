from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from hub.db.session import get_session
from hub.deps import (
    Principal,
    get_metric_store,
    get_tenant_id,
    get_tenant_license_manager,
    require_admin,
    viewer_scope,
)
from hub.license_manager import LicenseManager
from hub.models.node import NodeStatus, VALID_DEVICE_CLASSES
from hub.repositories import groups as groups_repo
from hub.repositories import nodes as nodes_repo
from hub.repositories import remote as remote_repo
from hub.schemas import StreamRateRequest
from hub.timeseries import MetricStore
from hub.timeseries.base import extract_scalars
from hub.ws.bus import bus

router = APIRouter()


class NodeLocationUpdate(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    accuracy_m: float | None = Field(default=None, ge=0.0)
    zone: str | None = Field(default=None, max_length=128)
    source: str | None = Field(default="manual", max_length=64)


class NodeUpdateRequest(BaseModel):
    hostname: str | None = Field(default=None, min_length=1, max_length=255)
    client_group: str | None = Field(default=None, min_length=1, max_length=200)
    create_group: bool = False
    device_class: str | None = Field(default=None, max_length=32)
    location: NodeLocationUpdate | None = None
    clear_location: bool = False


def _summary(node, group_slug: str) -> dict:
    t = node.last_telemetry or {}
    s = extract_scalars(t)
    batt = t.get("battery") if isinstance(t.get("battery"), dict) else {}
    labels = node.labels if isinstance(node.labels, dict) else {}
    return {
        "node_id": node.node_id,
        "hostname": node.hostname,
        "device_class": node.device_class or "server",
        "platform": node.platform,
        "arch": node.arch,
        "client_group": group_slug,
        "status": node.status.value if hasattr(node.status, "value") else node.status,
        "last_seen": node.last_seen,
        "agent_version": node.agent_version,
        "cpu_usage_pct": s["cpu_usage_pct"],
        "ram_usage_pct": s["ram_usage_pct"],
        "load_1": s["load_1"],
        "containers_total": int(s["containers_total"]),
        "containers_running": int(s["containers_running"]),
        "crash_loop_count": int(s["crash_loop_count"]),
        "container_updates_available": int(s["container_updates_available"]),
        "zfs_pools_count": int(s["zfs_pools_count"]),
        "zfs_degraded_count": int(s["zfs_degraded_count"]),
        "battery_pct": s.get("battery.pct"),
        "battery_charging": bool(batt.get("charging")) if "charging" in batt else None,
        "tracker_id": labels.get("tracker_id"),
        "last_location": node.last_location,
    }


@router.get("/nodes")
async def list_nodes(
    client_group: str | None = Query(default=None),
    device_class: str | None = Query(default=None),
    platform: str | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    scope: str | None = Depends(viewer_scope),
) -> dict:
    if scope:
        client_group = scope
    groups = {g.id: g.slug for g in await groups_repo.list_groups(session, tenant_id)}
    nodes = await nodes_repo.list_for_tenant(
        session,
        tenant_id,
        group_slug=client_group,
        device_class=device_class,
        platform=platform,
    )
    results = [_summary(n, groups.get(n.group_id, "default")) for n in nodes]
    return {"nodes": results, "total": len(results)}


@router.get("/nodes/{node_id}")
async def get_node(
    node_id: str,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    scope: str | None = Depends(viewer_scope),
) -> dict:
    node = await nodes_repo.get_for_tenant(session, tenant_id, node_id)
    if not node:
        raise HTTPException(status_code=404, detail=f"Node {node_id} not found")
    groups = {g.id: g for g in await groups_repo.list_groups(session, tenant_id)}
    group = groups.get(node.group_id)
    if scope and (group is None or group.slug != scope):
        raise HTTPException(status_code=404, detail=f"Node {node_id} not found")
    return {
        "node_id": node.node_id,
        "hostname": node.hostname,
        "os": node.os,
        "platform": node.platform,
        "device_class": node.device_class or "server",
        "arch": node.arch,
        "kernel": node.kernel,
        "agent_version": node.agent_version,
        "remote_ip": node.remote_ip,
        "status": node.status.value if hasattr(node.status, "value") else node.status,
        "uptime_sec": node.uptime_sec,
        "first_seen": node.first_seen,
        "last_seen": node.last_seen,
        "client_group": group.slug if group else "default",
        "labels": node.labels,
        "hardware_info": node.hardware_info,
        "last_location": node.last_location,
        "latest_telemetry": node.last_telemetry,
    }


@router.patch("/nodes/{node_id}")
async def update_node(
    node_id: str,
    req: NodeUpdateRequest,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    lm: LicenseManager = Depends(get_tenant_license_manager),
    principal: Principal = Depends(require_admin),
) -> dict:
    """Rename a device, move it to another room/client group, reclassify it, or update its geo pin."""
    node = await nodes_repo.get_for_tenant(session, tenant_id, node_id)
    if not node:
        raise HTTPException(status_code=404, detail=f"Node {node_id} not found")

    labels = dict(node.labels) if isinstance(node.labels, dict) else {}
    changes: dict[str, object] = {}

    if req.hostname is not None:
        cleaned = req.hostname.strip()
        if not cleaned:
            raise HTTPException(status_code=422, detail="Device name cannot be blank")
        node.hostname = cleaned[:255]
        labels["custom_hostname"] = True
        changes["hostname"] = node.hostname

    group_slug: str | None = None
    if req.client_group is not None:
        raw_group = req.client_group.strip()
        if not raw_group:
            raise HTTPException(status_code=422, detail="Room / group cannot be blank")
        target = await groups_repo.get_by_slug(session, tenant_id, groups_repo.slugify(raw_group))
        if target is None:
            if req.create_group:
                target = await groups_repo.get_or_create(session, tenant_id, raw_group)
            else:
                raise HTTPException(status_code=404, detail=f"Group '{raw_group}' not found")
        node.group_id = target.id
        group_slug = target.slug
        labels["custom_group"] = True
        changes["client_group"] = target.slug

    if req.device_class is not None:
        dc = req.device_class.strip().lower()
        if dc not in VALID_DEVICE_CLASSES:
            raise HTTPException(
                status_code=422,
                detail=f"Invalid device_class. Choose one of: {', '.join(sorted(VALID_DEVICE_CLASSES))}",
            )
        node.device_class = dc
        labels["custom_device_class"] = True
        changes["device_class"] = dc

    node.labels = labels

    if req.clear_location:
        node.last_location = None
        changes["location"] = None
    elif req.location is not None:
        loc = nodes_repo.sanitize_location(
            {
                "lat": req.location.lat,
                "lon": req.location.lon,
                "accuracy_m": req.location.accuracy_m,
                "zone": req.location.zone,
                "source": req.location.source or "manual",
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        if loc is None:
            raise HTTPException(status_code=422, detail="Invalid coordinates")
        node.last_location = loc
        if lm.has_feature("geofencing"):
            from hub.ee.geofencing import evaluate_geofences

            inside = await evaluate_geofences(session, tenant_id, node)
            if inside and not req.location.zone:
                loc = {**loc, "zone": inside[0]}
                node.last_location = loc
        changes["location"] = loc
        nodes_repo.append_location_breadcrumb(node, loc)

    if group_slug is None:
        groups = {g.id: g.slug for g in await groups_repo.list_groups(session, tenant_id)}
        group_slug = groups.get(node.group_id, "default")

    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="node.updated",
        target_type="node",
        target_id=node.node_id,
        details=changes,
    )
    await session.commit()
    await bus.publish(
        {
            "type": "node.connected",
            "node_id": node.node_id,
            "tenant_id": tenant_id,
            "group_id": node.group_id,
        }
    )
    return _summary(node, group_slug)


@router.delete("/nodes/{node_id}")
async def delete_node(
    node_id: str,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(require_admin),
) -> dict:
    """Forget a retired node and its stored history.

    Online and stale nodes are rejected so a transient disconnect cannot turn
    into accidental data loss. If a deleted node's agent connects again, its
    handshake registers the node as new.
    """
    node = await nodes_repo.get_for_tenant(session, tenant_id, node_id)
    if not node:
        raise HTTPException(status_code=404, detail="Node not found")
    status_value = node.status.value if hasattr(node.status, "value") else node.status
    if status_value not in {NodeStatus.OFFLINE.value, NodeStatus.UNKNOWN.value}:
        raise HTTPException(
            status_code=409,
            detail="Node must be offline before it can be forgotten",
        )
    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="node.deleted",
        target_type="node",
        target_id=node.node_id,
        details={"hostname": node.hostname, "status": status_value},
    )
    await nodes_repo.delete(session, node)
    await session.commit()
    return {"deleted": node_id}


@router.get("/nodes/{node_id}/metrics/catalog")
async def node_metrics_catalog(
    node_id: str,
    session: AsyncSession = Depends(get_session),
    store: MetricStore = Depends(get_metric_store),
    tenant_id: str = Depends(get_tenant_id),
    scope: str | None = Depends(viewer_scope),
) -> dict:
    node = await nodes_repo.get_for_tenant(session, tenant_id, node_id)
    if not node:
        raise HTTPException(status_code=404, detail="Node not found")
    if scope:
        groups = {g.id: g.slug for g in await groups_repo.list_groups(session, tenant_id)}
        if groups.get(node.group_id) != scope:
            raise HTTPException(status_code=404, detail="Node not found")
    metrics = await store.list_metrics(node_id)
    return {"node_id": node_id, "metrics": metrics, "total": len(metrics)}


@router.get("/nodes/{node_id}/metrics")
async def node_metrics(
    node_id: str,
    metric: str = Query(...),
    range_hours: int = Query(default=6, ge=1, le=24 * 30),
    session: AsyncSession = Depends(get_session),
    store: MetricStore = Depends(get_metric_store),
    tenant_id: str = Depends(get_tenant_id),
    scope: str | None = Depends(viewer_scope),
) -> dict:
    node = await nodes_repo.get_for_tenant(session, tenant_id, node_id)
    if not node:
        raise HTTPException(status_code=404, detail="Node not found")
    if scope:
        groups = {g.id: g.slug for g in await groups_repo.list_groups(session, tenant_id)}
        if groups.get(node.group_id) != scope:
            raise HTTPException(status_code=404, detail="Node not found")
    end = datetime.now(timezone.utc)
    start = end - timedelta(hours=range_hours)
    series = await store.query(node_id, metric, start, end)
    return {
        "node_id": node_id,
        "metric": metric,
        "resolution": series.resolution,
        "points": [{"ts": p.ts, "value": p.value} for p in series.points],
    }


@router.post("/nodes/{node_id}/stream-rate")
async def set_node_stream_rate(
    node_id: str,
    req: StreamRateRequest,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    _: Principal = Depends(require_admin),
) -> dict:
    """Temporarily adjust a connected agent's push cadence (e.g. 1s live-tail)."""
    node = await nodes_repo.get_for_tenant(session, tenant_id, node_id)
    if not node:
        raise HTTPException(status_code=404, detail="Node not found")
    command_id = await bus.send_command(
        node_id,
        "set_stream_rate",
        {"interval_sec": req.interval_sec, "ttl_sec": req.ttl_sec},
        tenant_id=tenant_id,
    )
    if command_id is None:
        raise HTTPException(status_code=409, detail="Node is not currently connected")
    return {
        "node_id": node_id,
        "command_id": command_id,
        "interval_sec": req.interval_sec,
        "ttl_sec": req.ttl_sec,
    }
