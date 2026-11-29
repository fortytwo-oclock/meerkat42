"""iOS OwnTracks background GPS ingest, 1-tap .otrc provisioning, and breadcrumb history."""
from __future__ import annotations

import base64
import re
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from hub.agent_auth import authenticate_agent
from hub.config import get_settings
from hub.db.session import get_session
from hub.deps import (
    Principal,
    authenticate,
    get_tenant_id,
    get_tenant_license_manager,
    require_admin,
    viewer_scope,
)
from hub.ee.geofencing import evaluate_geofences
from hub.license_manager import LicenseManager
from hub.models.node import DeviceClass, Node, NodeStatus
from hub.repositories import agent_tokens as agent_tokens_repo
from hub.repositories import groups as groups_repo
from hub.repositories import nodes as nodes_repo
from hub.repositories import remote as remote_repo
from hub.repositories import tenants as tenants_repo
from hub.ws.bus import bus

router = APIRouter()

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(raw: str) -> str:
    slug = _SLUG_RE.sub("-", raw.strip().lower()).strip("-")
    return slug[:32] or "person"


def _default_tracker_id(name: str) -> str:
    parts = [p for p in re.split(r"\s+", name.strip()) if p]
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    cleaned = re.sub(r"[^A-Za-z0-9]", "", name).upper()
    return (cleaned[:2] or "ME").ljust(2, "X")[:2]


def _extract_presented_token(
    *,
    query_token: str | None,
    authorization: str | None,
    x_auth_token: str | None,
) -> tuple[str, str | None]:
    """Return `(presented_token, basic_username)` from query, Bearer, Basic, or X-Auth-Token."""
    if query_token and query_token.strip():
        return query_token.strip(), None
    if x_auth_token and x_auth_token.strip():
        return x_auth_token.strip(), None
    if authorization:
        auth = authorization.strip()
        lower = auth.lower()
        if lower.startswith("bearer "):
            return auth[7:].strip(), None
        if lower.startswith("basic "):
            try:
                decoded = base64.b64decode(auth[6:].strip()).decode("utf-8")
                if ":" in decoded:
                    user, pwd = decoded.split(":", 1)
                    if pwd.strip():
                        return pwd.strip(), user.strip() or None
                    if user.strip():
                        return user.strip(), None
            except Exception:
                return "", None
    return "", None


def _public_base_url(request: Request) -> str:
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
    if host:
        return f"{proto}://{host}".rstrip("/")
    return str(request.base_url).rstrip("/")


class PersonTrackerSetupRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    circle: str = Field(default="family", min_length=1, max_length=120)
    create_circle: bool = True
    tracker_id: str | None = Field(default=None, max_length=4)
    platform: str = Field(default="ios", max_length=16)


@router.post("/location/setup")
async def setup_person_tracker(
    req: PersonTrackerSetupRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(require_admin),
) -> dict:
    """Provision a person/iPhone tracker with a dedicated enrollment token and 1-tap OwnTracks `.otrc`."""
    name = req.name.strip()
    platform = req.platform.strip().lower()
    if platform not in {"ios", "android"}:
        platform = "ios"

    circle_input = req.circle.strip() or "family"
    if req.create_circle:
        group = await groups_repo.get_or_create(session, tenant_id, circle_input)
    else:
        group = await groups_repo.get_by_slug(session, tenant_id, circle_input.lower())
        if group is None:
            group = await groups_repo.get_or_create(session, tenant_id, circle_input)

    tid = (req.tracker_id or "").strip().upper()[:2] or _default_tracker_id(name)
    slug = _slugify(name)
    node_id = f"{platform}-{slug}-{secrets.token_hex(2)}"

    _, raw_token = await agent_tokens_repo.create(
        session,
        tenant_id=tenant_id,
        group_id=group.id,
        name=f"tracker:{name}",
        created_by=principal.label,
        expires_at=None,
    )

    now = datetime.now(timezone.utc)
    node = Node(
        node_id=node_id,
        hostname=name,
        group_id=group.id,
        device_class=DeviceClass.MOBILE.value,
        platform=platform,
        agent_version="owntracks-http",
        status=NodeStatus.UNKNOWN,
        first_seen=now,
        labels={
            "custom_hostname": True,
            "custom_group": True,
            "custom_device_class": True,
            "tracker_id": tid,
            "is_person": True,
        },
    )
    session.add(node)
    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="location.tracker_provisioned",
        target_type="node",
        target_id=node_id,
        details={"hostname": name, "circle": group.slug, "platform": platform, "tracker_id": tid},
    )
    await session.commit()

    base_url = _public_base_url(request)
    owntracks_base_url = f"{base_url}/api/v1/location/owntracks"
    owntracks_url = (
        f"{owntracks_base_url}?token={raw_token}&node_id={node_id}&platform={platform}"
    )
    otrc_config = {
        "_type": "configuration",
        "mode": 3,
        "url": owntracks_url,
        "auth": False,
        "tid": tid,
        "deviceId": node_id,
        "username": slug,
        "monitoring": 1,
        "locatorInterval": 60,
        "locatorDisplacement": 50,
        "positions": 50,
        "cmd": False,
    }

    return {
        "node_id": node_id,
        "hostname": name,
        "circle": group.slug,
        "tracker_id": tid,
        "platform": platform,
        "token": raw_token,
        "owntracks_url": owntracks_url,
        "owntracks_base_url": f"{owntracks_base_url}?node_id={node_id}&platform={platform}",
        "basic_username": slug,
        "otrc_filename": f"openmeerkat-{slug}.otrc",
        "otrc_config": otrc_config,
    }


@router.post("/location/owntracks")
async def ingest_owntracks(
    request: Request,
    token: str | None = Query(default=None),
    node_id: str | None = Query(default=None),
    platform: str | None = Query(default="ios"),
    circle: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
    x_auth_token: str | None = Header(default=None, alias="X-Auth-Token"),
    x_limit_u: str | None = Header(default=None, alias="X-Limit-U"),
    x_limit_d: str | None = Header(default=None, alias="X-Limit-D"),
    session: AsyncSession = Depends(get_session),
) -> list:
    """OwnTracks HTTP mode endpoint for 24/7 iOS & Android background GPS tracking.

    Accepts `?token=<cpa_...>`, `Authorization: Bearer <token>`, or HTTP Basic Auth
    (`username: <anything>, password: <token>`). Returns `[]` per the OwnTracks HTTP spec.
    """
    settings = get_settings()
    default_tenant = await tenants_repo.get_default_tenant(session)
    presented, basic_user = _extract_presented_token(
        query_token=token,
        authorization=authorization,
        x_auth_token=x_auth_token,
    )
    if not presented:
        raise HTTPException(status_code=401, detail="Missing tracker token")

    identity = await authenticate_agent(
        session,
        presented=presented,
        default_tenant_id=default_tenant.id,
        settings=settings,
    )
    if identity is None or identity.label == "anonymous-agent":
        raise HTTPException(status_code=401, detail="Invalid or revoked tracker token")

    try:
        payload = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid OwnTracks JSON payload") from exc

    if not isinstance(payload, dict):
        return []

    msg_type = str(payload.get("_type") or "").strip().lower()
    if msg_type not in {"location", "transition"}:
        # Acknowledge lwt / waypoint / status / cmd frames cleanly
        return []

    lat = payload.get("lat")
    lon = payload.get("lon")
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        return []

    tid = str(payload.get("tid") or "").strip().upper()[:2] or None
    derived_id = (
        (node_id or "").strip()
        or (x_limit_d or "").strip()
        or (x_limit_u or "").strip()
        or (basic_user or "").strip()
        or (f"ios-{tid.lower()}" if tid else "ios-tracker")
    )
    resolved_node_id = re.sub(r"[^a-zA-Z0-9._-]", "-", derived_id)[:120]
    norm_platform = (platform or "ios").strip().lower()
    if norm_platform not in {"ios", "android"}:
        norm_platform = "ios"

    target_group = (circle or identity.group_slug or "family").strip()
    remote_ip = request.client.host if request.client else "unknown"

    try:
        node = await nodes_repo.upsert_handshake(
            session,
            tenant_id=identity.tenant_id,
            node_id=resolved_node_id,
            hostname=(x_limit_u or basic_user or resolved_node_id),
            arch="arm64",
            client_group=target_group,
            agent_version="owntracks-http",
            remote_ip=remote_ip,
            device_class=DeviceClass.MOBILE.value,
            platform=norm_platform,
            hardware_info={"runtime": "owntracks-http"},
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    now = datetime.now(timezone.utc)
    tst = payload.get("tst")
    if isinstance(tst, (int, float)) and tst > 1_000_000_000:
        updated_at = datetime.fromtimestamp(float(tst), tz=timezone.utc).isoformat()
    else:
        updated_at = now.isoformat()

    vel_kmh = payload.get("vel")
    speed_mps = (
        round(float(vel_kmh) / 3.6, 2)
        if isinstance(vel_kmh, (int, float)) and float(vel_kmh) >= 0
        else None
    )

    zone_hint: str | None = None
    inregions = payload.get("inregions")
    if isinstance(inregions, list) and inregions:
        zone_hint = str(inregions[0]).strip() or None
    elif isinstance(payload.get("desc"), str) and payload.get("desc").strip():
        if msg_type != "transition" or payload.get("event") == "enter":
            zone_hint = payload["desc"].strip()

    raw_loc = {
        "lat": float(lat),
        "lon": float(lon),
        "accuracy_m": float(payload["acc"]) if isinstance(payload.get("acc"), (int, float)) else None,
        "altitude_m": float(payload["alt"]) if isinstance(payload.get("alt"), (int, float)) else None,
        "speed_mps": speed_mps,
        "zone": zone_hint,
        "source": "owntracks",
        "updated_at": updated_at,
    }
    loc = nodes_repo.sanitize_location(raw_loc)
    if loc is None:
        return []

    node.last_location = loc

    batt_raw = payload.get("batt")
    batt_pct: float | None = None
    if isinstance(batt_raw, (int, float)) and 0 <= float(batt_raw) <= 100:
        batt_pct = float(batt_raw)
        bs = payload.get("bs")
        charging = bs in (2, 3) if isinstance(bs, int) else False
        telemetry = dict(node.last_telemetry) if isinstance(node.last_telemetry, dict) else {}
        telemetry["battery"] = {"pct": batt_pct, "charging": charging}
        node.last_telemetry = telemetry

    labels = dict(node.labels) if isinstance(node.labels, dict) else {}
    if tid and not labels.get("tracker_id"):
        labels["tracker_id"] = tid
    labels["is_person"] = True
    node.labels = labels

    # Always evaluate Places (GeofenceZones) for arrival/departure alerts & Place badge
    inside_places = await evaluate_geofences(session, identity.tenant_id, node)
    if inside_places:
        loc = {**loc, "zone": inside_places[0]}
        node.last_location = loc

    nodes_repo.append_location_breadcrumb(node, loc, battery_pct=batt_pct)
    await session.commit()

    await bus.publish(
        {
            "type": "node.telemetry",
            "node_id": node.node_id,
            "tenant_id": identity.tenant_id,
            "group_id": node.group_id,
        }
    )
    return []


@router.get("/location/history/{node_id}")
async def get_location_history(
    node_id: str,
    hours: int = Query(default=24, ge=1, le=168),
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    scope: str | None = Depends(viewer_scope),
    _: Principal = Depends(authenticate),
) -> dict:
    """Return breadcrumb GPS trail for a tracked person or device."""
    node = await nodes_repo.get_for_tenant(session, tenant_id, node_id)
    if node is None:
        raise HTTPException(status_code=404, detail="Device not found")
    if scope:
        groups = {g.id: g.slug for g in await groups_repo.list_groups(session, tenant_id)}
        if groups.get(node.group_id) != scope:
            raise HTTPException(status_code=404, detail="Device not found")

    labels = node.labels if isinstance(node.labels, dict) else {}
    raw_hist = labels.get("location_history")
    history = list(raw_hist) if isinstance(raw_hist, list) else []

    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    points: list[dict] = []
    for item in history:
        if not isinstance(item, dict) or "lat" not in item or "lon" not in item:
            continue
        ts_str = item.get("ts")
        if isinstance(ts_str, str):
            try:
                dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                if dt < cutoff:
                    continue
            except ValueError:
                pass
        points.append(item)

    return {
        "node_id": node.node_id,
        "hostname": node.hostname,
        "tracker_id": labels.get("tracker_id") or _default_tracker_id(node.hostname),
        "hours": hours,
        "points": points,
        "total": len(points),
        "current_location": node.last_location,
    }


class MobileCheckinLocation(BaseModel):
    lat: float
    lon: float
    accuracy_m: float | None = None
    altitude_m: float | None = None
    speed_mps: float | None = None
    source: str = Field(default="mobile-bg", max_length=64)
    updated_at: str | None = None


class MobileCheckinRequest(BaseModel):
    node_id: str = Field(..., min_length=1, max_length=120)
    hostname: str | None = Field(default=None, max_length=120)
    platform: str = Field(default="ios", max_length=16)
    device_class: str = Field(default="mobile", max_length=32)
    arch: str = Field(default="arm64", max_length=32)
    client_group: str = Field(default="default", max_length=120)
    agent_version: str = Field(default="2.0.0-mobile-bg", max_length=64)
    battery_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    charging: bool | None = None
    background_source: str = Field(default="mobile-bg", max_length=64)
    location: MobileCheckinLocation | None = None


@router.post("/agent/checkin")
async def mobile_agent_checkin(
    req: MobileCheckinRequest,
    request: Request,
    token: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
    x_auth_token: str | None = Header(default=None, alias="X-Auth-Token"),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Stateless HTTPS check-in endpoint for iOS (BGAppRefresh / CoreLocation)
    and Android (JobScheduler) background monitoring while the screen is off.

    Supports heartbeat + battery-only check-ins as well as opt-in GPS coordinates.
    """
    from hub.repositories import alerts as alerts_repo
    from hub.repositories import licenses as license_repo

    settings = get_settings()
    default_tenant = await tenants_repo.get_default_tenant(session)
    presented, _ = _extract_presented_token(
        query_token=token,
        authorization=authorization,
        x_auth_token=x_auth_token,
    )
    if not presented:
        raise HTTPException(status_code=401, detail="Missing agent token")

    identity = await authenticate_agent(
        session,
        presented=presented,
        default_tenant_id=default_tenant.id,
        settings=settings,
    )
    if identity is None or identity.label == "anonymous-agent":
        raise HTTPException(status_code=401, detail="Invalid or revoked agent token")

    resolved_node_id = re.sub(r"[^a-zA-Z0-9._-]", "-", req.node_id.strip())[:120]
    if not resolved_node_id:
        raise HTTPException(status_code=400, detail="Invalid node_id")

    if await nodes_repo.belongs_to_other_tenant(session, identity.tenant_id, resolved_node_id):
        raise HTTPException(status_code=409, detail="node_id is already registered to another tenant")

    existing = await nodes_repo.existing_ids_for_tenant(session, identity.tenant_id)
    lic_rec = await license_repo.get_active(session, identity.tenant_id)
    lm = LicenseManager()
    lm.load_from_record(lic_rec.raw_token if lic_rec else None, {})
    if not lm.can_register_node(len(existing), resolved_node_id, existing):
        raise HTTPException(
            status_code=403,
            detail=f"Limit of {lm.max_nodes} nodes reached for tier '{lm.claims.get('tier')}'.",
        )

    norm_platform = (req.platform or "ios").strip().lower()
    if norm_platform not in {"ios", "android", "macos", "windows", "linux"}:
        norm_platform = "ios"

    target_group = (identity.group_slug or req.client_group or "default").strip()
    remote_ip = request.client.host if request.client else "unknown"

    try:
        node = await nodes_repo.upsert_handshake(
            session,
            tenant_id=identity.tenant_id,
            node_id=resolved_node_id,
            hostname=(req.hostname or resolved_node_id).strip()[:120],
            arch=(req.arch or "arm64").strip()[:32],
            client_group=target_group,
            agent_version=(req.agent_version or "2.0.0-mobile-bg").strip()[:64],
            remote_ip=remote_ip,
            device_class=req.device_class or DeviceClass.MOBILE.value,
            platform=norm_platform,
            hardware_info={"runtime": req.background_source or "mobile-bg"},
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    await alerts_repo.resolve_by_type(session, node.node_id, "NODE_OFFLINE")

    telemetry = dict(node.last_telemetry) if isinstance(node.last_telemetry, dict) else {}
    metrics = dict(telemetry.get("metrics")) if isinstance(telemetry.get("metrics"), dict) else {}
    now_iso = datetime.now(timezone.utc).isoformat()
    telemetry["timestamp"] = now_iso
    telemetry["background_source"] = req.background_source
    if req.battery_pct is not None:
        batt_pct = round(float(req.battery_pct), 1)
        telemetry["battery"] = {
            "pct": batt_pct,
            "charging": bool(req.charging) if req.charging is not None else False,
        }
        metrics["battery.pct"] = batt_pct
    telemetry["metrics"] = metrics
    node.last_telemetry = telemetry

    from sqlalchemy import select
    from hub.models import CircleCheckinEvent, CircleMember

    circle_member = (
        await session.execute(
            select(CircleMember).where(CircleMember.node_id == node.node_id).limit(1)
        )
    ).scalar_one_or_none()

    prev_loc = dict(node.last_location) if isinstance(node.last_location, dict) else None
    prev_zone = prev_loc.get("zone") if prev_loc else None

    zone_name: str | None = None
    driving_alert: dict | None = None
    sharing_paused = bool(circle_member is not None and not circle_member.sharing_enabled)
    if req.location is not None and not sharing_paused:
        raw_loc = {
            "lat": float(req.location.lat),
            "lon": float(req.location.lon),
            "accuracy_m": req.location.accuracy_m,
            "altitude_m": req.location.altitude_m,
            "speed_mps": req.location.speed_mps,
            "source": req.location.source or req.background_source or "mobile-bg",
            "updated_at": req.location.updated_at or now_iso,
        }
        loc = nodes_repo.sanitize_location(raw_loc)
        if loc is not None:
            node.last_location = loc
            inside_places = await evaluate_geofences(session, identity.tenant_id, node)
            if inside_places:
                zone_name = inside_places[0]
                loc = {**loc, "zone": zone_name}
                node.last_location = loc
            if circle_member is not None and circle_member.teen_driver_enabled:
                from hub.services.driving_safety import evaluate_teen_driving

                driving_alert = await evaluate_teen_driving(
                    session,
                    member=circle_member,
                    tenant_id=identity.tenant_id,
                    node=node,
                    loc=loc,
                    prev_loc=prev_loc,
                )
                node.last_location = loc
            nodes_repo.append_location_breadcrumb(
                node,
                loc,
                battery_pct=req.battery_pct,
            )
            if circle_member is not None:
                circle_member.last_checkin_at = datetime.now(timezone.utc)
                if zone_name and zone_name != prev_zone:
                    session.add(
                        CircleCheckinEvent(
                            circle_id=circle_member.circle_id,
                            member_id=circle_member.id,
                            kind="place_enter",
                            message=f"{circle_member.display_name} arrived at {zone_name}",
                            lat=loc["lat"],
                            lon=loc["lon"],
                            place_name=zone_name,
                        )
                    )
                elif prev_zone and not zone_name:
                    session.add(
                        CircleCheckinEvent(
                            circle_id=circle_member.circle_id,
                            member_id=circle_member.id,
                            kind="place_exit",
                            message=f"{circle_member.display_name} left {prev_zone}",
                            lat=loc["lat"],
                            lon=loc["lon"],
                            place_name=prev_zone,
                        )
                    )
                    from hub.services.family_care import evaluate_night_wandering

                    await evaluate_night_wandering(
                        session,
                        member=circle_member,
                        tenant_id=identity.tenant_id,
                        node=node,
                        prev_zone=prev_zone,
                        zone_name=zone_name,
                        loc=loc,
                    )
    elif circle_member is not None and not sharing_paused:
        circle_member.last_checkin_at = datetime.now(timezone.utc)

    battery_alert: dict | None = None
    if circle_member is not None and not sharing_paused:
        from hub.services.family_care import evaluate_low_battery, mark_wellness_ok

        mark_wellness_ok(circle_member)
        battery_alert = await evaluate_low_battery(
            session,
            member=circle_member,
            tenant_id=identity.tenant_id,
            node=node,
            battery_pct=req.battery_pct,
            charging=req.charging,
            zone_name=zone_name or prev_zone,
            loc=node.last_location if isinstance(node.last_location, dict) else None,
        )

    await session.commit()

    await bus.publish(
        {
            "type": "node.telemetry",
            "node_id": node.node_id,
            "tenant_id": identity.tenant_id,
            "group_id": node.group_id,
        }
    )

    return {
        "ok": True,
        "node_id": node.node_id,
        "status": "online",
        "zone": zone_name,
        "sharing_paused": sharing_paused,
        "driving_alert": driving_alert,
        "battery_alert": battery_alert,
        "checked_in_at": now_iso,
    }

