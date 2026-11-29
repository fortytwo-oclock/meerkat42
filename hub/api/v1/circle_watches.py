"""Smartwatch pairing (Apple Watch, Wear OS, Garmin), Family Care rules, and Private ICE Cards."""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from hub.agent_auth import authenticate_agent
from hub.config import get_settings
from hub.db.session import get_session
from hub.deps import Principal, authenticate
from hub.ee.geofencing import evaluate_geofences
from hub.models import (
    AgentEnrollmentToken,
    CircleCheckinEvent,
    CircleMember,
    CircleWatchDevice,
    FamilyCircle,
    Node,
    WatchPairingCode,
)
from hub.repositories import agent_tokens as agent_tokens_repo
from hub.repositories import nodes as nodes_repo
from hub.repositories import remote as remote_repo
from hub.repositories import tenants as tenants_repo
from hub.services.family_care import (
    evaluate_low_battery,
    evaluate_member_deadlines,
    evaluate_night_wandering,
    mark_wellness_ok,
    record_emergency_event,
    wellness_checked_in_today,
)
from hub.ws.bus import bus

router = APIRouter()

_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_VALID_WATCH_PLATFORMS = {"watchos", "wearos", "garmin"}


def _norm_code(raw: str) -> str:
    return "".join(ch for ch in raw.strip().upper() if ch.isalnum())


def _platform_title(platform: str) -> str:
    return {
        "watchos": "Apple Watch",
        "wearos": "Wear OS Watch",
        "garmin": "Garmin Watch",
    }.get(platform, "Smartwatch")


def _extract_watch_token(
    *,
    query_token: str | None,
    authorization: str | None,
    x_auth_token: str | None,
) -> str:
    if query_token and query_token.strip():
        return query_token.strip()
    if x_auth_token and x_auth_token.strip():
        return x_auth_token.strip()
    if authorization and authorization.strip().lower().startswith("bearer "):
        return authorization.strip()[7:].strip()
    return ""


async def _resolve_watch_from_token(
    session: AsyncSession,
    *,
    query_token: str | None,
    authorization: str | None,
    x_auth_token: str | None,
) -> tuple[CircleWatchDevice, CircleMember, FamilyCircle]:
    settings = get_settings()
    presented = _extract_watch_token(
        query_token=query_token,
        authorization=authorization,
        x_auth_token=x_auth_token,
    )
    if not presented:
        raise HTTPException(status_code=401, detail="Missing watch token")

    match = await agent_tokens_repo.authenticate(session, presented)
    if match is None:
        raise HTTPException(status_code=401, detail="Invalid or revoked watch token")
    token_row, _group = match

    watch = (
        await session.execute(
            select(CircleWatchDevice).where(
                CircleWatchDevice.agent_token_id == token_row.id,
                CircleWatchDevice.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if watch is None:
        raise HTTPException(status_code=404, detail="Paired watch not found or unpaired")

    member = await session.get(CircleMember, watch.member_id)
    circle = await session.get(FamilyCircle, watch.circle_id)
    if member is None or circle is None or not circle.is_active:
        raise HTTPException(status_code=404, detail="Circle membership no longer active")
    return watch, member, circle


def serialize_watch(w: CircleWatchDevice) -> dict[str, Any]:
    return {
        "id": w.id,
        "member_id": w.member_id,
        "label": w.label,
        "platform": w.platform,
        "platform_title": _platform_title(w.platform),
        "battery_pct": w.battery_pct,
        "heart_rate_bpm": w.heart_rate_bpm,
        "last_lat": w.last_lat,
        "last_lon": w.last_lon,
        "last_zone": w.last_zone,
        "last_seen": w.last_seen.isoformat() if w.last_seen else None,
        "paired_at": w.paired_at.isoformat() if w.paired_at else None,
        "is_active": bool(w.is_active),
    }


# -- Request Models ----------------------------------------------------------


class WatchPairCodeRequest(BaseModel):
    platform: str = Field(default="watchos", max_length=24)
    label: str | None = Field(default=None, max_length=120)


class WatchPairRedeemRequest(BaseModel):
    code: str = Field(..., min_length=6, max_length=12)
    platform: str = Field(default="watchos", max_length=24)
    label: str | None = Field(default=None, max_length=120)


class WatchCheckinRequest(BaseModel):
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lon: float | None = Field(default=None, ge=-180.0, le=180.0)
    accuracy_m: float | None = Field(default=None, ge=0.0, le=50000.0)
    speed_mps: float | None = Field(default=None, ge=0.0, le=200.0)
    battery_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    charging: bool | None = None
    heart_rate_bpm: int | None = Field(default=None, ge=25, le=240)
    kind: str = Field(default="checkin", max_length=32)
    note: str | None = Field(default=None, max_length=240)


class CareSafetyUpdateRequest(BaseModel):
    low_battery_alert_enabled: bool | None = None
    low_battery_threshold: int | None = Field(default=None, ge=5, le=50)
    night_wander_enabled: bool | None = None
    night_wander_start: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    night_wander_end: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    wellness_checkin_enabled: bool | None = None
    wellness_cutoff_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    expected_place_name: str | None = Field(default=None, max_length=120)
    expected_by_time: str | None = Field(default=None, max_length=5)


class IceCardUpdateRequest(BaseModel):
    blood_type: str | None = Field(default=None, max_length=16)
    allergies: str | None = Field(default=None, max_length=400)
    medications: str | None = Field(default=None, max_length=400)
    doctor_phone: str | None = Field(default=None, max_length=64)
    notes: str | None = Field(default=None, max_length=500)


class WellnessOkRequest(BaseModel):
    note: str | None = Field(default=None, max_length=200)


# -- Watch Pairing Endpoints -------------------------------------------------


@router.post("/circles/{circle_id}/members/{member_id}/watches/pair-code")
async def create_watch_pair_code(
    circle_id: str,
    member_id: str,
    body: WatchPairCodeRequest,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    """Mint a 15-minute 6-character code to pair an Apple Watch, Wear OS watch, or Garmin."""
    from hub.api.v1.circles import _get_circle_and_membership, _resolve_caller

    caller = await _resolve_caller(session, principal)
    circle, viewer = await _get_circle_and_membership(session, circle_id, caller)

    target = await session.get(CircleMember, member_id)
    if target is None or target.circle_id != circle.id:
        raise HTTPException(status_code=404, detail="Circle member not found")
    if viewer.id != target.id and viewer.role not in {"owner", "admin"}:
        raise HTTPException(
            status_code=403,
            detail="Only the circle organizer or the member themselves can pair a watch",
        )

    platform = (body.platform or "watchos").strip().lower()
    if platform not in _VALID_WATCH_PLATFORMS:
        platform = "watchos"

    code = ""
    for _ in range(32):
        cand = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(6))
        exists = (
            await session.execute(
                select(WatchPairingCode.id).where(WatchPairingCode.code == cand)
            )
        ).scalar_one_or_none()
        if exists is None:
            code = cand
            break
    if not code:
        raise HTTPException(status_code=500, detail="Could not generate a watch pairing code")

    first_name = target.display_name.split()[0] if target.display_name.strip() else "Family"
    label_hint = (body.label or f"{first_name}'s {_platform_title(platform)}").strip()[:120]
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=15)

    row = WatchPairingCode(
        code=code,
        circle_id=circle.id,
        member_id=target.id,
        platform_hint=platform,
        label_hint=label_hint,
        created_by=caller.email,
        expires_at=expires_at,
    )
    session.add(row)
    await session.commit()

    return {
        "code": code,
        "formatted_code": f"{code[:3]}-{code[3:]}",
        "expires_at": expires_at.isoformat(),
        "circle_id": circle.id,
        "circle_name": circle.name,
        "member_id": target.id,
        "member_name": target.display_name,
        "platform_hint": platform,
        "label_hint": label_hint,
    }


@router.post("/circles/watches/pair", status_code=status.HTTP_201_CREATED)
async def redeem_watch_pair_code(
    body: WatchPairRedeemRequest,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Redeem a 6-character Watch Code directly from Apple Watch, Wear OS, or Garmin."""
    code = _norm_code(body.code)
    if len(code) != 6:
        raise HTTPException(status_code=400, detail="Enter the 6-character watch pairing code")

    pair_row = (
        await session.execute(
            select(WatchPairingCode).where(WatchPairingCode.code == code)
        )
    ).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if pair_row is None or pair_row.redeemed_at is not None:
        raise HTTPException(status_code=404, detail="Watch pairing code not found or already used")
    exp = pair_row.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp < now:
        raise HTTPException(status_code=410, detail="Watch pairing code expired — generate a new code in the phone app")

    circle = await session.get(FamilyCircle, pair_row.circle_id)
    member = await session.get(CircleMember, pair_row.member_id)
    if circle is None or member is None or not circle.is_active:
        raise HTTPException(status_code=404, detail="Circle or member no longer exists")

    platform = (body.platform or pair_row.platform_hint or "watchos").strip().lower()
    if platform not in _VALID_WATCH_PLATFORMS:
        platform = "watchos"
    label = (
        (body.label or pair_row.label_hint or f"{member.display_name}'s {_platform_title(platform)}")
        .strip()[:120]
    )

    token_row, raw_token = await agent_tokens_repo.create(
        session,
        tenant_id=circle.tenant_id,
        group_id=circle.group_id,
        name=f"watch:{platform}:{label[:48]}",
        created_by=pair_row.created_by or member.email,
        expires_at=None,
    )

    watch = CircleWatchDevice(
        circle_id=circle.id,
        member_id=member.id,
        label=label,
        platform=platform,
        node_id=member.node_id,
        agent_token_id=token_row.id,
        is_active=True,
    )
    session.add(watch)
    pair_row.redeemed_at = now
    session.add(
        CircleCheckinEvent(
            circle_id=circle.id,
            member_id=member.id,
            kind="watch_paired",
            message=f"{member.display_name} paired {label} ({_platform_title(platform)})",
        )
    )
    await session.commit()

    return {
        "watch_id": watch.id,
        "label": watch.label,
        "platform": watch.platform,
        "circle_id": circle.id,
        "circle_name": circle.name,
        "member_id": member.id,
        "member_name": member.display_name,
        "checkin_token": raw_token,
        "node_id": member.node_id or "",
    }


@router.get("/circles/watches/me")
async def watch_get_circle_snapshot(
    token: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
    x_auth_token: str | None = Header(default=None, alias="X-Auth-Token"),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Watch-authenticated Circle snapshot so Apple Watch / Wear OS / Garmin can view family on the wrist."""
    from hub.api.v1.circles import _initials_for

    watch, viewer_member, circle = await _resolve_watch_from_token(
        session,
        query_token=token,
        authorization=authorization,
        x_auth_token=x_auth_token,
    )
    members_rows = list(
        (
            await session.execute(
                select(CircleMember)
                .where(CircleMember.circle_id == circle.id)
                .order_by(CircleMember.joined_at)
            )
        ).scalars()
    )
    node_ids = [m.node_id for m in members_rows if m.node_id]
    nodes_by_id: dict[str, Node] = {}
    if node_ids:
        n_rows = (
            await session.execute(select(Node).where(Node.node_id.in_(node_ids)))
        ).scalars()
        nodes_by_id = {n.node_id: n for n in n_rows}

    compact_members: list[dict[str, Any]] = []
    for m in members_rows:
        node = nodes_by_id.get(m.node_id or "")
        batt = None
        if node and isinstance(node.last_telemetry, dict):
            b = node.last_telemetry.get("battery")
            if isinstance(b, dict) and isinstance(b.get("pct"), (int, float)):
                batt = round(float(b["pct"]), 1)
        loc = dict(node.last_location) if (m.sharing_enabled and node and isinstance(node.last_location, dict)) else None
        compact_members.append(
            {
                "id": m.id,
                "display_name": m.display_name,
                "initials": _initials_for(m.display_name),
                "avatar_color": m.avatar_color,
                "sharing_enabled": bool(m.sharing_enabled),
                "battery_pct": batt,
                "last_seen": (
                    node.last_seen.isoformat()
                    if (node and node.last_seen)
                    else (m.last_checkin_at.isoformat() if m.last_checkin_at else None)
                ),
                "location": loc,
            }
        )

    return {
        "watch": serialize_watch(watch),
        "circle": {"id": circle.id, "name": circle.name},
        "me": {
            "member_id": viewer_member.id,
            "display_name": viewer_member.display_name,
            "sharing_enabled": bool(viewer_member.sharing_enabled),
            "wellness_checked_in_today": wellness_checked_in_today(viewer_member),
        },
        "members": compact_members,
    }


@router.post("/circles/watches/checkin")
async def watch_checkin(
    body: WatchCheckinRequest,
    token: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
    x_auth_token: str | None = Header(default=None, alias="X-Auth-Token"),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Standalone LTE/Wi-Fi/Bluetooth watch check-in (GPS, battery, heart rate, I'm Here, SOS, Fall)."""
    watch, member, circle = await _resolve_watch_from_token(
        session,
        query_token=token,
        authorization=authorization,
        x_auth_token=x_auth_token,
    )
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    kind = (body.kind or "checkin").strip().lower()
    if kind not in {"checkin", "sos", "fall_alert", "crash_alert", "wellness_ok"}:
        kind = "checkin"

    is_emergency = kind in {"sos", "fall_alert", "crash_alert"}
    sharing_paused = not member.sharing_enabled and not is_emergency

    watch.last_seen = now
    if body.battery_pct is not None:
        watch.battery_pct = round(float(body.battery_pct), 1)
    if body.heart_rate_bpm is not None:
        watch.heart_rate_bpm = int(body.heart_rate_bpm)

    node = await session.get(Node, member.node_id) if member.node_id else None
    prev_loc = dict(node.last_location) if (node and isinstance(node.last_location, dict)) else None
    prev_zone = prev_loc.get("zone") if prev_loc else watch.last_zone

    zone_name: str | None = None
    loc: dict[str, Any] | None = None
    driving_alert: dict[str, Any] | None = None
    wander_alert: dict[str, Any] | None = None
    battery_alert: dict[str, Any] | None = None
    emergency_msg: str | None = None

    if node is not None:
        telemetry = dict(node.last_telemetry) if isinstance(node.last_telemetry, dict) else {}
        telemetry["timestamp"] = now_iso
        telemetry["active_device"] = watch.label
        telemetry["active_platform"] = watch.platform
        if body.battery_pct is not None:
            telemetry["battery"] = {
                "pct": round(float(body.battery_pct), 1),
                "charging": bool(body.charging) if body.charging is not None else False,
            }
        if body.heart_rate_bpm is not None:
            telemetry["heart_rate_bpm"] = int(body.heart_rate_bpm)
        node.last_telemetry = telemetry
        node.last_seen = now

    if body.lat is not None and body.lon is not None and not sharing_paused:
        raw_loc = {
            "lat": float(body.lat),
            "lon": float(body.lon),
            "accuracy_m": body.accuracy_m,
            "speed_mps": body.speed_mps,
            "source": f"watch-{watch.platform}",
            "device_label": watch.label,
            "updated_at": now_iso,
        }
        loc = nodes_repo.sanitize_location(raw_loc)
        if loc is not None:
            watch.last_lat = loc["lat"]
            watch.last_lon = loc["lon"]
            if node is not None:
                node.last_location = loc
                inside_places = await evaluate_geofences(session, circle.tenant_id, node)
                if inside_places:
                    zone_name = inside_places[0]
                    loc = {**loc, "zone": zone_name}
                    node.last_location = loc
                watch.last_zone = zone_name
                if member.teen_driver_enabled:
                    from hub.services.driving_safety import evaluate_teen_driving

                    driving_alert = await evaluate_teen_driving(
                        session,
                        member=member,
                        tenant_id=circle.tenant_id,
                        node=node,
                        loc=loc,
                        prev_loc=prev_loc,
                    )
                    node.last_location = loc
                nodes_repo.append_location_breadcrumb(
                    node, loc, battery_pct=body.battery_pct
                )
            if zone_name and zone_name != prev_zone:
                session.add(
                    CircleCheckinEvent(
                        circle_id=circle.id,
                        member_id=member.id,
                        kind="place_enter",
                        message=f"{member.display_name} arrived at {zone_name} ({watch.label})",
                        lat=loc["lat"],
                        lon=loc["lon"],
                        place_name=zone_name,
                    )
                )
            elif prev_zone and not zone_name:
                session.add(
                    CircleCheckinEvent(
                        circle_id=circle.id,
                        member_id=member.id,
                        kind="place_exit",
                        message=f"{member.display_name} left {prev_zone} ({watch.label})",
                        lat=loc["lat"],
                        lon=loc["lon"],
                        place_name=prev_zone,
                    )
                )
                wander_alert = await evaluate_night_wandering(
                    session,
                    member=member,
                    tenant_id=circle.tenant_id,
                    node=node,
                    prev_zone=prev_zone,
                    zone_name=zone_name,
                    loc=loc,
                    now_utc=now,
                )

    if not sharing_paused:
        member.last_checkin_at = now
        mark_wellness_ok(member, now)
        battery_alert = await evaluate_low_battery(
            session,
            member=member,
            tenant_id=circle.tenant_id,
            node=node,
            battery_pct=body.battery_pct,
            charging=body.charging,
            zone_name=zone_name or watch.last_zone,
            loc=loc,
            device_label=watch.label,
            now_utc=now,
        )

    if is_emergency:
        emergency_msg = await record_emergency_event(
            session,
            member=member,
            tenant_id=circle.tenant_id,
            node=node,
            kind=kind,
            note=body.note,
            lat=body.lat,
            lon=body.lon,
            zone_name=zone_name or watch.last_zone,
            device_label=watch.label,
        )
    elif kind == "wellness_ok":
        session.add(
            CircleCheckinEvent(
                circle_id=circle.id,
                member_id=member.id,
                kind="wellness_ok",
                message=f"{member.display_name} checked in from {watch.label}: {body.note or 'Doing great today ✓'}",
                lat=body.lat,
                lon=body.lon,
                place_name=zone_name,
            )
        )
    elif body.note:
        session.add(
            CircleCheckinEvent(
                circle_id=circle.id,
                member_id=member.id,
                kind="checkin",
                message=f"{member.display_name} ({watch.label}): {body.note}",
                lat=body.lat,
                lon=body.lon,
                place_name=zone_name,
            )
        )

    await session.commit()
    if node is not None:
        await bus.publish(
            {
                "type": "node.telemetry",
                "node_id": node.node_id,
                "tenant_id": circle.tenant_id,
                "group_id": node.group_id,
            }
        )

    return {
        "ok": True,
        "watch_id": watch.id,
        "zone": zone_name,
        "sharing_paused": sharing_paused,
        "battery_alert": battery_alert,
        "wander_alert": wander_alert,
        "driving_alert": driving_alert,
        "emergency_message": emergency_msg,
        "checked_in_at": now_iso,
    }


@router.delete("/circles/{circle_id}/watches/{watch_id}")
async def unpair_watch(
    circle_id: str,
    watch_id: str,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    """Unpair a smartwatch and immediately revoke its check-in token."""
    from hub.api.v1.circles import _get_circle_and_membership, _resolve_caller

    caller = await _resolve_caller(session, principal)
    circle, viewer = await _get_circle_and_membership(session, circle_id, caller)

    watch = await session.get(CircleWatchDevice, watch_id)
    if watch is None or watch.circle_id != circle.id:
        raise HTTPException(status_code=404, detail="Paired watch not found")
    if viewer.id != watch.member_id and viewer.role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Not authorized to unpair this watch")

    watch.is_active = False
    if watch.agent_token_id:
        tok = await session.get(AgentEnrollmentToken, watch.agent_token_id)
        if tok is not None:
            tok.revoked_at = datetime.now(timezone.utc)
    await session.commit()
    return {"unpaired": watch.id}


# -- Family Care Rules, Private ICE Card & Daily Wellness --------------------


@router.patch("/circles/{circle_id}/members/{member_id}/care-safety")
async def update_member_care_safety(
    circle_id: str,
    member_id: str,
    body: CareSafetyUpdateRequest,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    """Configure Low-Battery, Nighttime Wandering, Daily Wellness Check-In, and Expected-By School/Place alerts."""
    from hub.api.v1.circles import _get_circle_and_membership, _resolve_caller, _serialize_member

    caller = await _resolve_caller(session, principal)
    circle, viewer = await _get_circle_and_membership(session, circle_id, caller)
    target = await session.get(CircleMember, member_id)
    if target is None or target.circle_id != circle.id:
        raise HTTPException(status_code=404, detail="Circle member not found")
    if viewer.id != target.id and viewer.role not in {"owner", "admin"}:
        raise HTTPException(
            status_code=403,
            detail="Only the circle organizer or the member can update safety rules",
        )

    if body.low_battery_alert_enabled is not None:
        target.low_battery_alert_enabled = body.low_battery_alert_enabled
    if body.low_battery_threshold is not None:
        target.low_battery_threshold = body.low_battery_threshold
    if body.night_wander_enabled is not None:
        target.night_wander_enabled = body.night_wander_enabled
    if body.night_wander_start is not None:
        target.night_wander_start = body.night_wander_start
    if body.night_wander_end is not None:
        target.night_wander_end = body.night_wander_end
    if body.wellness_checkin_enabled is not None:
        target.wellness_checkin_enabled = body.wellness_checkin_enabled
    if body.wellness_cutoff_time is not None:
        target.wellness_cutoff_time = body.wellness_cutoff_time
    if body.expected_place_name is not None:
        target.expected_place_name = body.expected_place_name.strip() or None
    if body.expected_by_time is not None:
        target.expected_by_time = body.expected_by_time.strip() or None

    await remote_repo.append_audit(
        session,
        tenant_id=circle.tenant_id,
        actor=caller.email,
        action="circle.care_safety_updated",
        target_type="circle_member",
        target_id=target.id,
        details={
            "low_battery_alert_enabled": target.low_battery_alert_enabled,
            "night_wander_enabled": target.night_wander_enabled,
            "wellness_checkin_enabled": target.wellness_checkin_enabled,
            "expected_place_name": target.expected_place_name,
        },
    )
    await session.commit()
    node = await session.get(Node, target.node_id) if target.node_id else None
    watches = list(
        (
            await session.execute(
                select(CircleWatchDevice).where(
                    CircleWatchDevice.member_id == target.id,
                    CircleWatchDevice.is_active.is_(True),
                )
            )
        ).scalars()
    )
    return {"member": _serialize_member(target, node, watches)}


@router.patch("/circles/{circle_id}/members/{member_id}/ice")
async def update_member_ice_card(
    circle_id: str,
    member_id: str,
    body: IceCardUpdateRequest,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    """Update a member's Private In-Case-of-Emergency (ICE) Medical Card (visible only inside this Circle)."""
    from hub.api.v1.circles import _get_circle_and_membership, _resolve_caller, _serialize_member

    caller = await _resolve_caller(session, principal)
    circle, viewer = await _get_circle_and_membership(session, circle_id, caller)
    target = await session.get(CircleMember, member_id)
    if target is None or target.circle_id != circle.id:
        raise HTTPException(status_code=404, detail="Circle member not found")
    if viewer.id != target.id and viewer.role not in {"owner", "admin"}:
        raise HTTPException(
            status_code=403,
            detail="Only the circle organizer or the member can update their Emergency Medical Card",
        )

    if body.blood_type is not None:
        target.ice_blood_type = body.blood_type.strip() or None
    if body.allergies is not None:
        target.ice_allergies = body.allergies.strip() or None
    if body.medications is not None:
        target.ice_medications = body.medications.strip() or None
    if body.doctor_phone is not None:
        target.ice_doctor_phone = body.doctor_phone.strip() or None
    if body.notes is not None:
        target.ice_notes = body.notes.strip() or None

    await session.commit()
    node = await session.get(Node, target.node_id) if target.node_id else None
    watches = list(
        (
            await session.execute(
                select(CircleWatchDevice).where(
                    CircleWatchDevice.member_id == target.id,
                    CircleWatchDevice.is_active.is_(True),
                )
            )
        ).scalars()
    )
    return {"member": _serialize_member(target, node, watches)}


@router.post("/circles/{circle_id}/wellness-ok")
async def submit_daily_wellness_ok(
    circle_id: str,
    body: WellnessOkRequest,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    """1-tap 'I'm Okay Today ✓' check-in for aging parents and family members."""
    from hub.api.v1.circles import _get_circle_and_membership, _resolve_caller

    caller = await _resolve_caller(session, principal)
    circle, member = await _get_circle_and_membership(session, circle_id, caller)
    now = mark_wellness_ok(member)
    note = (body.note or "Doing great today ✓").strip()
    session.add(
        CircleCheckinEvent(
            circle_id=circle.id,
            member_id=member.id,
            kind="wellness_ok",
            message=f"{member.display_name} checked in: {note}",
        )
    )
    await session.commit()
    return {"ok": True, "checked_in_at": now.isoformat(), "message": note}


@router.post("/circles/{circle_id}/care/check")
async def evaluate_circle_care_deadlines(
    circle_id: str,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    """Evaluate Daily Wellness cutoffs and Expected-By School/Place deadlines for all Circle members."""
    from hub.api.v1.circles import _get_circle_and_membership, _resolve_caller

    caller = await _resolve_caller(session, principal)
    circle, _viewer = await _get_circle_and_membership(session, circle_id, caller)
    members = list(
        (
            await session.execute(
                select(CircleMember).where(CircleMember.circle_id == circle.id)
            )
        ).scalars()
    )
    alerts: list[dict[str, Any]] = []
    for m in members:
        node = await session.get(Node, m.node_id) if m.node_id else None
        emitted = await evaluate_member_deadlines(
            session,
            member=m,
            tenant_id=circle.tenant_id,
            node=node,
        )
        alerts.extend(emitted)
    await session.commit()
    return {"checked_members": len(members), "alerts": alerts}
