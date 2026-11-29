from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hub.config import get_settings
from hub.models import ClientGroup, Node
from hub.models.node import DeviceClass, NodeStatus, VALID_DEVICE_CLASSES, VALID_PLATFORMS
from hub.repositories import groups as groups_repo

_settings = get_settings()


def _is_finite_number(raw: object) -> bool:
    return (
        not isinstance(raw, bool)
        and isinstance(raw, (int, float))
        and math.isfinite(float(raw))
    )


def _normalize_device_class(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    val = raw.strip().lower()
    return val if val in VALID_DEVICE_CLASSES else None


def _normalize_platform(raw_platform: object, raw_os: object = None) -> str | None:
    for candidate in (raw_platform, raw_os):
        if not isinstance(candidate, str) or not candidate.strip():
            continue
        low = candidate.strip().lower()
        if low in VALID_PLATFORMS:
            return low
        if "darwin" in low or "mac" in low:
            return "macos"
        if "win" in low:
            return "windows"
        if "android" in low:
            return "android"
        if low.startswith("ios") or "iphone" in low or "ipad" in low:
            return "ios"
        if "linux" in low or "ubuntu" in low or "debian" in low or "alpine" in low:
            return "linux"
    return None


def _sanitize_location(raw: object) -> dict | None:
    if not isinstance(raw, dict):
        return None
    lat = raw.get("lat")
    lon = raw.get("lon")
    if not _is_finite_number(lat) or not _is_finite_number(lon):
        return None
    if not (-90.0 <= float(lat) <= 90.0 and -180.0 <= float(lon) <= 180.0):
        return None
    clean: dict[str, object] = {
        "lat": float(lat),
        "lon": float(lon),
        "updated_at": str(raw.get("updated_at") or datetime.now(timezone.utc).isoformat()),
    }
    for num_key in ("accuracy_m", "altitude_m", "speed_mps"):
        if _is_finite_number(raw.get(num_key)):
            clean[num_key] = float(raw[num_key])
    for str_key in ("zone", "source"):
        if isinstance(raw.get(str_key), str) and raw[str_key].strip():
            clean[str_key] = raw[str_key].strip()[:128]
    return clean


async def get(session: AsyncSession, node_id: str) -> Node | None:
    return await session.get(Node, node_id)


async def get_for_tenant(
    session: AsyncSession, tenant_id: str, node_id: str
) -> Node | None:
    """Tenant-scoped lookup — prevents cross-tenant IDOR on node-addressed routes."""
    rows = await session.execute(
        select(Node)
        .join(ClientGroup, Node.group_id == ClientGroup.id)
        .where(Node.node_id == node_id, ClientGroup.tenant_id == tenant_id)
    )
    return rows.scalar_one_or_none()


async def belongs_to_other_tenant(
    session: AsyncSession, tenant_id: str, node_id: str
) -> bool:
    node = await session.get(Node, node_id)
    if node is None:
        return False
    return await get_for_tenant(session, tenant_id, node_id) is None


async def list_for_tenant(
    session: AsyncSession,
    tenant_id: str,
    group_slug: str | None = None,
    device_class: str | None = None,
    platform: str | None = None,
) -> list[Node]:
    stmt = (
        select(Node)
        .join(ClientGroup, Node.group_id == ClientGroup.id)
        .where(ClientGroup.tenant_id == tenant_id)
    )
    if group_slug:
        stmt = stmt.where(ClientGroup.slug == group_slug)
    if device_class:
        stmt = stmt.where(Node.device_class == device_class.strip().lower())
    if platform:
        stmt = stmt.where(Node.platform == platform.strip().lower())
    rows = await session.execute(stmt.order_by(Node.hostname))
    return list(rows.scalars())


async def count_for_tenant(session: AsyncSession, tenant_id: str) -> int:
    rows = await session.execute(
        select(Node.node_id)
        .join(ClientGroup, Node.group_id == ClientGroup.id)
        .where(ClientGroup.tenant_id == tenant_id)
    )
    return len(rows.all())


async def delete(session: AsyncSession, node: Node) -> None:
    """Delete a retired node and its database-backed history via FK cascades."""
    await session.delete(node)
    await session.flush()


async def existing_ids_for_tenant(session: AsyncSession, tenant_id: str) -> set[str]:
    rows = await session.execute(
        select(Node.node_id)
        .join(ClientGroup, Node.group_id == ClientGroup.id)
        .where(ClientGroup.tenant_id == tenant_id)
    )
    return {r[0] for r in rows.all()}


async def upsert_handshake(
    session: AsyncSession,
    tenant_id: str,
    node_id: str,
    hostname: str,
    arch: str,
    client_group: str,
    agent_version: str,
    remote_ip: str,
    device_class: str | None = None,
    platform: str | None = None,
    hardware_info: dict | None = None,
) -> Node:
    group = await groups_repo.get_or_create(
        session, tenant_id, client_group or "Default"
    )
    node = await session.get(Node, node_id)
    now = datetime.now(timezone.utc)
    if node is None:
        node = Node(
            node_id=node_id,
            group_id=group.id,
            first_seen=now,
            device_class=_normalize_device_class(device_class) or DeviceClass.SERVER.value,
        )
        session.add(node)
    elif await get_for_tenant(session, tenant_id, node_id) is None:
        raise ValueError("node_id is already registered to another tenant")
    labels = node.labels if isinstance(node.labels, dict) else {}
    if not labels.get("custom_hostname"):
        node.hostname = hostname or node.hostname
    node.arch = arch or node.arch
    if norm_dc := _normalize_device_class(device_class):
        if not labels.get("custom_device_class"):
            node.device_class = norm_dc
    if norm_plat := _normalize_platform(platform):
        node.platform = norm_plat
    if isinstance(hardware_info, dict) and hardware_info:
        node.hardware_info = hardware_info
    node.agent_version = agent_version or node.agent_version
    node.remote_ip = remote_ip
    node.status = NodeStatus.ONLINE
    node.last_seen = now
    # Only re-home the node if the operator has not explicitly moved it and
    # the agent reports a non-default group.
    if not labels.get("custom_group") and client_group and client_group.lower() != "default":
        node.group_id = group.id
    await session.flush()
    return node


sanitize_location = _sanitize_location


def append_location_breadcrumb(
    node: Node,
    loc: dict,
    *,
    battery_pct: float | None = None,
    max_points: int = 500,
    min_move_m: float = 15.0,
    min_interval_sec: float = 300.0,
    max_age_days: int = 7,
) -> list[dict]:
    """Append a deduplicated GPS breadcrumb point into `node.labels['location_history']`.

    Keeps stationary chatter compact while preserving full movement paths,
    zone transitions, and timestamps over a rolling 7-day window.
    """
    from hub.ee.geofencing import haversine_meters

    labels = dict(node.labels) if isinstance(node.labels, dict) else {}
    raw_hist = labels.get("location_history")
    history: list[dict] = list(raw_hist) if isinstance(raw_hist, list) else []

    now = datetime.now(timezone.utc)
    ts_str = str(loc.get("updated_at") or now.isoformat())
    try:
        point_dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        if point_dt.tzinfo is None:
            point_dt = point_dt.replace(tzinfo=timezone.utc)
    except ValueError:
        point_dt = now
        ts_str = now.isoformat()

    cutoff = now - timedelta(days=max_age_days)
    pruned: list[dict] = []
    for item in history:
        if not isinstance(item, dict) or "lat" not in item or "lon" not in item:
            continue
        item_ts = item.get("ts")
        if isinstance(item_ts, str):
            try:
                dt = datetime.fromisoformat(item_ts.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                if dt < cutoff:
                    continue
            except ValueError:
                pass
        pruned.append(item)

    lat = float(loc["lat"])
    lon = float(loc["lon"])
    zone = loc.get("zone")
    should_append = True
    if pruned:
        last = pruned[-1]
        dist_m = haversine_meters(float(last["lat"]), float(last["lon"]), lat, lon)
        elapsed_sec = min_interval_sec
        if isinstance(last.get("ts"), str):
            try:
                last_dt = datetime.fromisoformat(last["ts"].replace("Z", "+00:00"))
                if last_dt.tzinfo is None:
                    last_dt = last_dt.replace(tzinfo=timezone.utc)
                elapsed_sec = abs((point_dt - last_dt).total_seconds())
            except ValueError:
                pass
        zone_changed = (last.get("zone") or None) != (zone or None)
        if dist_m < min_move_m and elapsed_sec < min_interval_sec and not zone_changed:
            # Refresh latest stationary point's timestamp/battery without creating duplicate dots
            pruned[-1] = {
                **last,
                "ts": ts_str,
                **({"battery_pct": round(float(battery_pct), 1)} if battery_pct is not None else {}),
            }
            should_append = False

    if should_append:
        entry: dict = {"lat": round(lat, 6), "lon": round(lon, 6), "ts": ts_str}
        if loc.get("accuracy_m") is not None:
            entry["accuracy_m"] = round(float(loc["accuracy_m"]), 1)
        if loc.get("speed_mps") is not None:
            entry["speed_mps"] = round(float(loc["speed_mps"]), 2)
        if battery_pct is not None:
            entry["battery_pct"] = round(float(battery_pct), 1)
        if zone:
            entry["zone"] = str(zone)
        pruned.append(entry)

    if len(pruned) > max_points:
        pruned = pruned[-max_points:]

    labels["location_history"] = pruned
    node.labels = labels
    return pruned


async def record_telemetry(
    session: AsyncSession, node_id: str, telemetry: dict
) -> Node | None:
    node = await session.get(Node, node_id)
    if node is None:
        return None
    now = datetime.now(timezone.utc)
    node.status = NodeStatus.ONLINE
    node.last_seen = now
    node.last_telemetry = telemetry
    node.uptime_sec = int(telemetry.get("uptime_sec", node.uptime_sec) or 0)
    node.os = telemetry.get("os") or node.os
    node.arch = telemetry.get("arch") or node.arch
    node.kernel = telemetry.get("kernel") or node.kernel
    node.agent_version = telemetry.get("agent_version") or node.agent_version
    if norm_dc := _normalize_device_class(telemetry.get("device_class")):
        labels = node.labels if isinstance(node.labels, dict) else {}
        if not labels.get("custom_device_class"):
            node.device_class = norm_dc
    if norm_plat := _normalize_platform(telemetry.get("platform"), telemetry.get("os")):
        node.platform = norm_plat
    if isinstance(telemetry.get("hardware"), dict) and telemetry["hardware"]:
        node.hardware_info = telemetry["hardware"]
    if loc := _sanitize_location(telemetry.get("location")):
        node.last_location = loc
        batt = telemetry.get("battery") if isinstance(telemetry.get("battery"), dict) else {}
        batt_pct = batt.get("pct") if isinstance(batt.get("pct"), (int, float)) else None
        append_location_breadcrumb(node, loc, battery_pct=batt_pct)
    await session.flush()
    return node


async def mark_stale_nodes(session: AsyncSession) -> list[Node]:
    """Transition ONLINE -> STALE -> OFFLINE by last_seen age. Returns nodes that changed."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    server_stale_cut = now - timedelta(seconds=settings.node_stale_seconds)
    server_offline_cut = now - timedelta(seconds=settings.node_offline_seconds)
    mobile_stale_cut = now - timedelta(seconds=settings.mobile_stale_seconds)
    mobile_offline_cut = now - timedelta(seconds=settings.mobile_offline_seconds)
    changed: list[Node] = []
    rows = await session.execute(select(Node))
    for node in rows.scalars():
        if node.last_seen is None:
            continue
        last = node.last_seen
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        device_class = str(getattr(node.device_class, "value", node.device_class) or "").lower()
        platform = str(node.platform or "").lower()
        is_mobile = device_class == "mobile" or platform in {"android", "ios"}
        stale_cut = mobile_stale_cut if is_mobile else server_stale_cut
        offline_cut = mobile_offline_cut if is_mobile else server_offline_cut
        prev = node.status
        if last < offline_cut:
            node.status = NodeStatus.OFFLINE
        elif last < stale_cut:
            node.status = NodeStatus.STALE
        else:
            node.status = NodeStatus.ONLINE
        if node.status != prev:
            changed.append(node)
    return changed
