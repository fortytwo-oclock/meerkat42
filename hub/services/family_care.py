"""Family Care & Aging-Parent Safety Engine for Meerkat Circle.

Evaluates:
1. Low-Battery Warnings (alert before a kid's or parent's phone/watch dies)
2. Nighttime Wandering / Left-Home Late Alerts (22:00–06:00 default window)
3. Daily Wellness Check-Ins ("No activity / check-in by 11:00 AM")
4. Expected-By Place Schedule ("Didn't arrive at School by 8:15 AM")
5. Emergency Crash / Fall / SOS Alerts
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from hub.models import CircleCheckinEvent, CircleMember, Node
from hub.models.alert import Severity
from hub.repositories import alerts as alerts_repo

_LOW_BATTERY_COOLDOWN_MIN = 120
_NIGHT_WANDER_COOLDOWN_MIN = 30


def _parse_hhmm(raw: str | None, fallback: tuple[int, int]) -> tuple[int, int]:
    if not raw or ":" not in raw:
        return fallback
    parts = raw.strip().split(":", 1)
    try:
        h = max(0, min(23, int(parts[0])))
        m = max(0, min(59, int(parts[1])))
        return h, m
    except ValueError:
        return fallback


def is_in_time_window(
    now_dt: datetime,
    start_hhmm: str | None,
    end_hhmm: str | None,
    *,
    default_start: tuple[int, int] = (22, 0),
    default_end: tuple[int, int] = (6, 0),
) -> bool:
    sh, sm = _parse_hhmm(start_hhmm, default_start)
    eh, em = _parse_hhmm(end_hhmm, default_end)
    cur = now_dt.hour * 60 + now_dt.minute
    start = sh * 60 + sm
    end = eh * 60 + em
    if start == end:
        return False
    if start < end:
        return start <= cur < end
    return cur >= start or cur < end


async def _recent_event_exists(
    session: AsyncSession,
    *,
    circle_id: str,
    member_id: str,
    kind: str,
    since: datetime,
) -> bool:
    row = (
        await session.execute(
            select(CircleCheckinEvent.id)
            .where(
                CircleCheckinEvent.circle_id == circle_id,
                CircleCheckinEvent.member_id == member_id,
                CircleCheckinEvent.kind == kind,
                CircleCheckinEvent.created_at >= since,
            )
            .order_by(desc(CircleCheckinEvent.created_at))
            .limit(1)
        )
    ).scalar_one_or_none()
    return row is not None


async def evaluate_low_battery(
    session: AsyncSession,
    *,
    member: CircleMember,
    tenant_id: str,
    node: Node | None,
    battery_pct: float | None,
    charging: bool | None,
    zone_name: str | None,
    loc: dict[str, Any] | None,
    device_label: str | None = None,
    now_utc: datetime | None = None,
) -> dict[str, Any] | None:
    """Emit a deduplicated low-battery alert before a family member's phone/watch dies."""
    if not member.low_battery_alert_enabled or battery_pct is None or charging is True:
        return None
    threshold = max(5, min(50, int(member.low_battery_threshold or 15)))
    if float(battery_pct) > threshold:
        return None

    now = now_utc or datetime.now(timezone.utc)
    if await _recent_event_exists(
        session,
        circle_id=member.circle_id,
        member_id=member.id,
        kind="low_battery",
        since=now - timedelta(minutes=_LOW_BATTERY_COOLDOWN_MIN),
    ):
        return None

    dev = device_label or "phone"
    where = f" near {zone_name}" if zone_name else ""
    pct_i = int(round(float(battery_pct)))
    msg = f"{member.display_name}'s {dev} battery is low ({pct_i}%){where}"
    lat = float(loc["lat"]) if loc and "lat" in loc else None
    lon = float(loc["lon"]) if loc and "lon" in loc else None

    session.add(
        CircleCheckinEvent(
            circle_id=member.circle_id,
            member_id=member.id,
            kind="low_battery",
            message=msg,
            lat=lat,
            lon=lon,
            place_name=zone_name,
        )
    )
    if node is not None:
        await alerts_repo.open_or_update_event(
            session,
            node_id=node.node_id,
            type_="CIRCLE_LOW_BATTERY",
            subject=dev,
            severity=Severity.WARNING,
            message=msg,
            value=float(pct_i),
        )
    return {"kind": "low_battery", "battery_pct": pct_i, "message": msg}


async def evaluate_night_wandering(
    session: AsyncSession,
    *,
    member: CircleMember,
    tenant_id: str,
    node: Node | None,
    prev_zone: str | None,
    zone_name: str | None,
    loc: dict[str, Any] | None,
    now_utc: datetime | None = None,
) -> dict[str, Any] | None:
    """Alert if a family member (e.g. aging parent) leaves a saved Place during nighttime hours."""
    if not member.night_wander_enabled:
        return None
    if not prev_zone or zone_name == prev_zone:
        return None
    now = now_utc or datetime.now(timezone.utc)
    if not is_in_time_window(
        now,
        member.night_wander_start,
        member.night_wander_end,
        default_start=(22, 0),
        default_end=(6, 0),
    ):
        return None

    if await _recent_event_exists(
        session,
        circle_id=member.circle_id,
        member_id=member.id,
        kind="night_wander",
        since=now - timedelta(minutes=_NIGHT_WANDER_COOLDOWN_MIN),
    ):
        return None

    msg = f"Nighttime alert: {member.display_name} left {prev_zone} after hours"
    lat = float(loc["lat"]) if loc and "lat" in loc else None
    lon = float(loc["lon"]) if loc and "lon" in loc else None

    session.add(
        CircleCheckinEvent(
            circle_id=member.circle_id,
            member_id=member.id,
            kind="night_wander",
            message=msg,
            lat=lat,
            lon=lon,
            place_name=prev_zone,
        )
    )
    if node is not None:
        await alerts_repo.open_or_update_event(
            session,
            node_id=node.node_id,
            type_="NIGHT_WANDER",
            subject=prev_zone,
            severity=Severity.HIGH,
            message=msg,
            value=1.0,
        )
    return {"kind": "night_wander", "left_zone": prev_zone, "message": msg}


def mark_wellness_ok(member: CircleMember, now_utc: datetime | None = None) -> datetime:
    now = now_utc or datetime.now(timezone.utc)
    member.last_wellness_ok_at = now
    return now


def wellness_checked_in_today(member: CircleMember, now_utc: datetime | None = None) -> bool:
    if member.last_wellness_ok_at is None:
        return False
    now = now_utc or datetime.now(timezone.utc)
    ts = member.last_wellness_ok_at
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.date() == now.date()


async def evaluate_member_deadlines(
    session: AsyncSession,
    *,
    member: CircleMember,
    tenant_id: str,
    node: Node | None,
    now_utc: datetime | None = None,
) -> list[dict[str, Any]]:
    """Evaluate Daily Wellness Check-In cutoff and Expected-By Place schedule."""
    now = now_utc or datetime.now(timezone.utc)
    start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    emitted: list[dict[str, Any]] = []

    # 1. Daily Wellness Check-In deadline
    if member.wellness_checkin_enabled and not wellness_checked_in_today(member, now):
        ch, cm = _parse_hhmm(member.wellness_cutoff_time, (11, 0))
        if (now.hour * 60 + now.minute) >= (ch * 60 + cm):
            if not await _recent_event_exists(
                session,
                circle_id=member.circle_id,
                member_id=member.id,
                kind="wellness_missed",
                since=start_of_day,
            ):
                msg = (
                    f"Wellness reminder: {member.display_name} has not checked in yet today "
                    f"(past {ch:02d}:{cm:02d})"
                )
                session.add(
                    CircleCheckinEvent(
                        circle_id=member.circle_id,
                        member_id=member.id,
                        kind="wellness_missed",
                        message=msg,
                    )
                )
                if node is not None:
                    await alerts_repo.open_or_update_event(
                        session,
                        node_id=node.node_id,
                        type_="WELLNESS_MISSED",
                        subject=member.display_name,
                        severity=Severity.WARNING,
                        message=msg,
                        value=1.0,
                    )
                emitted.append({"kind": "wellness_missed", "message": msg})

    # 2. Expected-By Place schedule (e.g. School by 08:15)
    exp_place = (member.expected_place_name or "").strip()
    exp_time = (member.expected_by_time or "").strip()
    if exp_place and exp_time:
        eh, em = _parse_hhmm(exp_time, (8, 15))
        if (now.hour * 60 + now.minute) >= (eh * 60 + em):
            current_zone = (
                str(node.last_location.get("zone") or "")
                if node and isinstance(node.last_location, dict)
                else ""
            )
            arrived_today = current_zone.lower() == exp_place.lower()
            if not arrived_today:
                entered_row = (
                    await session.execute(
                        select(CircleCheckinEvent.id)
                        .where(
                            CircleCheckinEvent.circle_id == member.circle_id,
                            CircleCheckinEvent.member_id == member.id,
                            CircleCheckinEvent.kind == "place_enter",
                            CircleCheckinEvent.created_at >= start_of_day,
                        )
                        .limit(20)
                    )
                ).scalars().all()
                if entered_row:
                    ev_rows = (
                        await session.execute(
                            select(CircleCheckinEvent.place_name).where(
                                CircleCheckinEvent.id.in_(entered_row)
                            )
                        )
                    ).scalars().all()
                    arrived_today = any(
                        (pn or "").strip().lower() == exp_place.lower() for pn in ev_rows
                    )
            if not arrived_today and not await _recent_event_exists(
                session,
                circle_id=member.circle_id,
                member_id=member.id,
                kind="schedule_missed",
                since=start_of_day,
            ):
                msg = (
                    f"Schedule alert: {member.display_name} has not arrived at {exp_place} "
                    f"by {eh:02d}:{em:02d}"
                )
                session.add(
                    CircleCheckinEvent(
                        circle_id=member.circle_id,
                        member_id=member.id,
                        kind="schedule_missed",
                        message=msg,
                        place_name=exp_place,
                    )
                )
                if node is not None:
                    await alerts_repo.open_or_update_event(
                        session,
                        node_id=node.node_id,
                        type_="SCHEDULE_MISSED",
                        subject=exp_place,
                        severity=Severity.WARNING,
                        message=msg,
                        value=1.0,
                    )
                emitted.append({"kind": "schedule_missed", "message": msg})

    return emitted


async def record_emergency_event(
    session: AsyncSession,
    *,
    member: CircleMember,
    tenant_id: str,
    node: Node | None,
    kind: str,
    note: str | None,
    lat: float | None,
    lon: float | None,
    zone_name: str | None,
    device_label: str | None = None,
) -> str:
    """Record high-priority SOS, Fall Detection, or Crash Detection event."""
    dev_suffix = f" ({device_label})" if device_label else ""
    if kind == "fall_alert":
        msg = f"FALL DETECTED: {member.display_name}{dev_suffix} — {note or 'Hard fall detected, please check on them!'}"
        alert_type = "CIRCLE_FALL_ALERT"
    elif kind == "crash_alert":
        msg = f"CRASH ALERT: {member.display_name}{dev_suffix} — {note or 'Sudden high-impact stop detected while driving!'}"
        alert_type = "CIRCLE_CRASH_ALERT"
    else:
        msg = f"SOS ALERT from {member.display_name}{dev_suffix}: {note or 'needs help right now!'}"
        alert_type = "CIRCLE_SOS"

    session.add(
        CircleCheckinEvent(
            circle_id=member.circle_id,
            member_id=member.id,
            kind=kind,
            message=msg,
            lat=lat,
            lon=lon,
            place_name=zone_name,
        )
    )
    if node is not None:
        await alerts_repo.open_or_update_event(
            session,
            node_id=node.node_id,
            type_=alert_type,
            subject=zone_name or member.display_name,
            severity=Severity.CRITICAL,
            message=msg,
            value=1.0,
        )
    return msg
