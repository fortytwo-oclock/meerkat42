"""Teen Driver Safety evaluation: road speed limits, Slow Zones, hard speed caps,
curfew detection, GPS glitch filtering, and 7-day Driver Safety Score summaries.
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from hub.ee.geofencing import haversine_meters
from hub.models import CircleCheckinEvent, CircleMember, GeofenceZone, Node
from hub.models.alert import Severity
from hub.repositories import alerts as alerts_repo

log = logging.getLogger("hub.driving_safety")

MPS_TO_MPH = 2.2369362920544
KMH_TO_MPH = 0.62137119223733
METERS_TO_MILES = 0.00062137119223733

# Conservative US default limits when an OSM road has no explicit `maxspeed` tag
_HIGHWAY_DEFAULT_MPH: dict[str, float] = {
    "living_street": 15.0,
    "residential": 25.0,
    "unclassified": 30.0,
    "tertiary": 35.0,
    "tertiary_link": 35.0,
    "secondary": 45.0,
    "secondary_link": 45.0,
    "primary": 55.0,
    "primary_link": 50.0,
    "trunk": 65.0,
    "trunk_link": 55.0,
    "motorway": 70.0,
    "motorway_link": 55.0,
}

_SPEED_NUM_RE = re.compile(r"(\d+(?:\.\d+)?)")

# Spatial cache keyed by ~11m lat/lon grid cell -> (timestamp, RoadSpeedInfo | None)
_ROAD_CACHE: dict[tuple[float, float], tuple[float, "RoadSpeedInfo | None"]] = {}
_ROAD_CACHE_TTL_SEC = 86400.0
_ALERT_COOLDOWN_SEC = 300.0  # 5 min per road/zone to avoid alert spam


@dataclass(frozen=True)
class RoadSpeedInfo:
    road_name: str
    limit_mph: float
    source: str  # "slow_zone" | "osm_maxspeed" | "osm_highway_default"


def parse_osm_maxspeed_mph(raw: str | None) -> float | None:
    """Parse OSM `maxspeed` tag values like '35 mph', '50', 'US:urban', etc."""
    if not raw or not isinstance(raw, str):
        return None
    val = raw.strip().lower()
    if not val or val in {"none", "signals", "variable", "walk"}:
        return None
    m = _SPEED_NUM_RE.search(val)
    if not m:
        return None
    num = float(m.group(1))
    if num <= 0 or num > 250:
        return None
    if "mph" in val:
        return round(num, 1)
    if "knots" in val:
        return round(num * 1.15078, 1)
    # Bare numbers in OSM are km/h by specification
    return round(num * KMH_TO_MPH, 1)


async def lookup_osm_road_speed(lat: float, lon: float) -> RoadSpeedInfo | None:
    """Query OpenStreetMap Overpass API for the posted speed limit of the nearest road.

    Cached by ~11m spatial cell for 24h; fails gracefully (returns None) if offline
    or rate-limited so check-ins are never delayed or broken.
    """
    cell = (round(lat, 4), round(lon, 4))
    now = time.time()
    cached = _ROAD_CACHE.get(cell)
    if cached and (now - cached[0]) < _ROAD_CACHE_TTL_SEC:
        return cached[1]

    query = (
        f"[out:json][timeout:3];"
        f"way(around:45,{lat:.6f},{lon:.6f})[highway];"
        f"out tags 5;"
    )
    info: RoadSpeedInfo | None = None
    try:
        async with httpx.AsyncClient(timeout=2.5) as client:
            resp = await client.post(
                "https://overpass-api.de/api/interpreter",
                data={"data": query},
                headers={"User-Agent": "OpenMeerkatCircle/1.0 (+https://openmeerkat.com)"},
            )
            if resp.status_code == 200:
                elements = (resp.json() or {}).get("elements") or []
                best_explicit: RoadSpeedInfo | None = None
                best_default: RoadSpeedInfo | None = None
                for el in elements:
                    tags = el.get("tags") or {}
                    highway = str(tags.get("highway") or "").strip().lower()
                    if highway not in _HIGHWAY_DEFAULT_MPH:
                        continue
                    road_name = str(
                        tags.get("name")
                        or tags.get("ref")
                        or highway.replace("_", " ").title()
                    ).strip()[:96]
                    parsed = parse_osm_maxspeed_mph(tags.get("maxspeed"))
                    if parsed is not None:
                        best_explicit = RoadSpeedInfo(
                            road_name=road_name,
                            limit_mph=parsed,
                            source="osm_maxspeed",
                        )
                        break
                    if best_default is None:
                        best_default = RoadSpeedInfo(
                            road_name=road_name,
                            limit_mph=_HIGHWAY_DEFAULT_MPH[highway],
                            source="osm_highway_default",
                        )
                info = best_explicit or best_default
    except Exception:
        log.debug("OSM road speed lookup unavailable; falling back to cap/slow zones")
        return None

    # Bound cache size
    if len(_ROAD_CACHE) > 2048:
        _ROAD_CACHE.clear()
    _ROAD_CACHE[cell] = (now, info)
    return info


def _in_curfew_window(now_dt: datetime, start_hhmm: str | None, end_hhmm: str | None) -> bool:
    if not start_hhmm or not end_hhmm:
        return False
    try:
        sh, sm = [int(x) for x in start_hhmm.strip().split(":", 1)]
        eh, em = [int(x) for x in end_hhmm.strip().split(":", 1)]
        cur = now_dt.hour * 60 + now_dt.minute
        start_m = sh * 60 + sm
        end_m = eh * 60 + em
        if start_m == end_m:
            return False
        if start_m < end_m:
            return start_m <= cur < end_m
        # Overnight window e.g. 23:00 -> 05:00
        return cur >= start_m or cur < end_m
    except Exception:
        return False


def _estimate_speed_mph(
    loc: dict[str, Any], prev_loc: dict[str, Any] | None
) -> float | None:
    """Use device-reported GPS speed first; fall back to distance/time between accurate fixes."""
    acc = loc.get("accuracy_m")
    if isinstance(acc, (int, float)) and float(acc) > 65.0:
        return None

    raw_mps = loc.get("speed_mps")
    if isinstance(raw_mps, (int, float)) and float(raw_mps) >= 0:
        mph = float(raw_mps) * MPS_TO_MPH
        return round(mph, 1) if mph <= 150.0 else None

    if not prev_loc:
        return None
    prev_acc = prev_loc.get("accuracy_m")
    if isinstance(prev_acc, (int, float)) and float(prev_acc) > 35.0:
        return None
    try:
        t1 = datetime.fromisoformat(str(prev_loc["updated_at"]).replace("Z", "+00:00"))
        t2 = datetime.fromisoformat(str(loc["updated_at"]).replace("Z", "+00:00"))
        if t1.tzinfo is None:
            t1 = t1.replace(tzinfo=timezone.utc)
        if t2.tzinfo is None:
            t2 = t2.replace(tzinfo=timezone.utc)
        dt_sec = (t2 - t1).total_seconds()
        if dt_sec < 5.0 or dt_sec > 300.0:
            return None
        dist_m = haversine_meters(
            float(prev_loc["lat"]),
            float(prev_loc["lon"]),
            float(loc["lat"]),
            float(loc["lon"]),
        )
        mph = (dist_m / dt_sec) * MPS_TO_MPH
        return round(mph, 1) if mph <= 150.0 else None
    except Exception:
        return None


async def _find_slow_zone(
    session: AsyncSession, tenant_id: str, lat: float, lon: float
) -> RoadSpeedInfo | None:
    rows = await session.execute(
        select(GeofenceZone).where(
            GeofenceZone.tenant_id == tenant_id,
            GeofenceZone.enabled.is_(True),
            GeofenceZone.max_speed_mph.is_not(None),
        )
    )
    matched: RoadSpeedInfo | None = None
    for z in rows.scalars():
        if z.max_speed_mph is None or z.max_speed_mph <= 0:
            continue
        dist_m = haversine_meters(lat, lon, float(z.lat), float(z.lon))
        if dist_m <= float(z.radius_m):
            candidate = RoadSpeedInfo(
                road_name=z.name,
                limit_mph=float(z.max_speed_mph),
                source="slow_zone",
            )
            # Pick the strictest (lowest) overlapping Slow Zone limit
            if matched is None or candidate.limit_mph < matched.limit_mph:
                matched = candidate
    return matched


async def _recently_alerted(
    session: AsyncSession, circle_id: str, member_id: str, kind: str, subject_key: str
) -> bool:
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=_ALERT_COOLDOWN_SEC)
    rows = await session.execute(
        select(CircleCheckinEvent)
        .where(
            CircleCheckinEvent.circle_id == circle_id,
            CircleCheckinEvent.member_id == member_id,
            CircleCheckinEvent.kind == kind,
            CircleCheckinEvent.created_at >= cutoff,
        )
        .order_by(desc(CircleCheckinEvent.created_at))
        .limit(5)
    )
    for ev in rows.scalars():
        if (ev.place_name or "") == subject_key:
            return True
    return False


async def evaluate_teen_driving(
    session: AsyncSession,
    *,
    member: CircleMember,
    tenant_id: str,
    node: Node,
    loc: dict[str, Any],
    prev_loc: dict[str, Any] | None = None,
    enable_osm_lookup: bool = True,
) -> dict[str, Any] | None:
    """Evaluate Teen Driver speed limits (Slow Zones, OSM road limits, hard max cap) & curfew.

    Returns a summary dict when a speeding or curfew alert is triggered, else None.
    """
    if not member.teen_driver_enabled or not member.sharing_enabled:
        return None

    lat = float(loc["lat"])
    lon = float(loc["lon"])
    speed_mph = _estimate_speed_mph(loc, prev_loc)
    if speed_mph is None or speed_mph < 15.0:
        return None

    # Persist computed speed back on location snapshot for map/UI consistency
    if loc.get("speed_mps") is None:
        loc["speed_mps"] = round(speed_mph / MPS_TO_MPH, 2)

    buffer_mph = max(0.0, float(member.speed_over_limit_mph or 0.0))
    hard_cap_mph = float(member.max_speed_mph) if member.max_speed_mph else None

    # 1. Check custom School / Neighborhood Slow Zones first
    road_info = await _find_slow_zone(session, tenant_id, lat, lon)

    # 2. If not inside a Slow Zone, look up posted road speed limit via OSM Overpass
    if road_info is None and enable_osm_lookup:
        road_info = await lookup_osm_road_speed(lat, lon)

    # Determine if speeding against road/zone limit or hard cap
    triggered_limit: float | None = None
    triggered_label: str | None = None
    triggered_source: str | None = None

    if road_info is not None and speed_mph >= (road_info.limit_mph + buffer_mph):
        triggered_limit = road_info.limit_mph
        triggered_label = f"{road_info.road_name} ({round(road_info.limit_mph)} mph)"
        triggered_source = road_info.source
    elif hard_cap_mph is not None and speed_mph > hard_cap_mph:
        triggered_limit = hard_cap_mph
        road_prefix = f"on {road_info.road_name} " if road_info else ""
        triggered_label = (
            f"{road_info.road_name} ({round(hard_cap_mph)} mph cap)"
            if road_info
            else f"{round(hard_cap_mph)} mph max cap"
        )
        triggered_source = "hard_cap"
        _ = road_prefix

    result: dict[str, Any] | None = None
    if triggered_limit is not None and triggered_label is not None:
        over_by = round(speed_mph - triggered_limit)
        if not await _recently_alerted(
            session, member.circle_id, member.id, "speeding", triggered_label
        ):
            if triggered_source == "slow_zone":
                msg = (
                    f"{member.display_name} drove {round(speed_mph)} mph in Slow Zone "
                    f"'{road_info.road_name}' (limit {round(triggered_limit)} mph, +{over_by} mph)"
                )
            elif triggered_source == "hard_cap":
                msg = (
                    f"{member.display_name} drove {round(speed_mph)} mph "
                    f"(over {round(triggered_limit)} mph family speed cap)"
                )
            else:
                msg = (
                    f"{member.display_name} drove {round(speed_mph)} mph in a "
                    f"{round(triggered_limit)} mph zone on {road_info.road_name} (+{over_by} mph)"
                )

            session.add(
                CircleCheckinEvent(
                    circle_id=member.circle_id,
                    member_id=member.id,
                    kind="speeding",
                    message=msg,
                    lat=lat,
                    lon=lon,
                    place_name=triggered_label,
                )
            )
            severity = Severity.HIGH if over_by >= 15 else Severity.WARNING
            await alerts_repo.open_or_update_event(
                session,
                node_id=node.node_id,
                type_="TEEN_SPEEDING",
                subject=triggered_label,
                severity=severity,
                message=msg,
                value=round(speed_mph, 1),
            )
            result = {
                "alert": "speeding",
                "speed_mph": round(speed_mph, 1),
                "limit_mph": round(triggered_limit, 1),
                "over_by_mph": over_by,
                "road_or_zone": triggered_label,
                "source": triggered_source,
            }

    # 3. Optional night driving curfew alert (only when actually driving >= 15 mph)
    now_dt = datetime.now(timezone.utc)
    if member.curfew_enabled and _in_curfew_window(now_dt, member.curfew_start, member.curfew_end):
        curfew_key = f"Curfew ({member.curfew_start}-{member.curfew_end})"
        if not await _recently_alerted(
            session, member.circle_id, member.id, "curfew_driving", curfew_key
        ):
            msg = (
                f"{member.display_name} is driving ({round(speed_mph)} mph) "
                f"during family curfew ({member.curfew_start}–{member.curfew_end})"
            )
            session.add(
                CircleCheckinEvent(
                    circle_id=member.circle_id,
                    member_id=member.id,
                    kind="curfew_driving",
                    message=msg,
                    lat=lat,
                    lon=lon,
                    place_name=curfew_key,
                )
            )
            if result is None:
                result = {"alert": "curfew_driving", "speed_mph": round(speed_mph, 1)}

    return result


async def build_driving_summary(
    session: AsyncSession,
    *,
    member: CircleMember,
    node: Node | None,
    days: int = 7,
) -> dict[str, Any]:
    """Compute a 7-day Teen Driver Safety Score (0-100), top speed, miles, and incidents."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    events = list(
        (
            await session.execute(
                select(CircleCheckinEvent)
                .where(
                    CircleCheckinEvent.circle_id == member.circle_id,
                    CircleCheckinEvent.member_id == member.id,
                    CircleCheckinEvent.kind.in_(["speeding", "curfew_driving"]),
                    CircleCheckinEvent.created_at >= cutoff,
                )
                .order_by(desc(CircleCheckinEvent.created_at))
                .limit(50)
            )
        ).scalars()
    )

    top_speed_mph = 0.0
    total_miles = 0.0
    if node is not None and member.sharing_enabled:
        labels = node.labels if isinstance(node.labels, dict) else {}
        hist = labels.get("location_history")
        if isinstance(hist, list):
            prev_pt: dict[str, Any] | None = None
            for pt in hist:
                if not isinstance(pt, dict) or "lat" not in pt or "lon" not in pt:
                    continue
                ts_raw = pt.get("ts")
                if isinstance(ts_raw, str):
                    try:
                        dt = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=timezone.utc)
                        if dt < cutoff:
                            continue
                    except ValueError:
                        pass
                spd = pt.get("speed_mps")
                if isinstance(spd, (int, float)) and float(spd) >= 0:
                    mph = float(spd) * MPS_TO_MPH
                    if mph <= 150.0 and mph > top_speed_mph:
                        top_speed_mph = mph
                if prev_pt is not None:
                    d_m = haversine_meters(
                        float(prev_pt["lat"]),
                        float(prev_pt["lon"]),
                        float(pt["lat"]),
                        float(pt["lon"]),
                    )
                    # Exclude huge teleport jumps (> 25km between single pings)
                    if d_m < 25_000:
                        total_miles += d_m * METERS_TO_MILES
                prev_pt = pt

    speeding_count = sum(1 for e in events if e.kind == "speeding")
    curfew_count = sum(1 for e in events if e.kind == "curfew_driving")

    # Safety Score (0-100): transparent & encouraging for teens & parents
    score = max(0, 100 - (speeding_count * 8) - (curfew_count * 6))

    return {
        "member_id": member.id,
        "display_name": member.display_name,
        "days": days,
        "teen_driver_enabled": member.teen_driver_enabled,
        "max_speed_mph": member.max_speed_mph,
        "speed_over_limit_mph": member.speed_over_limit_mph,
        "curfew_enabled": member.curfew_enabled,
        "curfew_start": member.curfew_start,
        "curfew_end": member.curfew_end,
        "safety_score": score,
        "top_speed_mph": round(top_speed_mph, 1),
        "total_miles": round(total_miles, 1),
        "speeding_count": speeding_count,
        "curfew_count": curfew_count,
        "incidents": [
            {
                "id": e.id,
                "kind": e.kind,
                "message": e.message,
                "road_or_zone": e.place_name,
                "lat": e.lat,
                "lon": e.lon,
                "created_at": e.created_at.isoformat(),
            }
            for e in events
        ],
    }
