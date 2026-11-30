"""1-Payer Friends & Family Location Sharing Circles API.

Only 1 person pays (Family Circle: $4.99/mo or $49/yr for up to 6 people;
Extended Circle: $8.99/mo or $89/yr for up to 15 people). Everyone else joins
completely free using a 6-character circle invite code.
"""
from __future__ import annotations

import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from hub.api.v1.billing import get_stripe_gateway
from hub.api.v1.store_billing import STORE_SKU_TO_PLAN
from hub.billing.gateway import StripeAPIError, StripeGateway
from hub.config import Settings, get_settings
from hub.db.session import get_session
from hub.deps import Principal, authenticate
from hub.ee.geofencing import evaluate_geofences
from hub.license_manager import LicenseManager
from hub.models import (
    AgentEnrollmentToken,
    ClientGroup,
    CircleCheckinEvent,
    CircleMember,
    FamilyCircle,
    GeofenceZone,
    Node,
    Tenant,
    UserAccount,
)
from hub.models.node import DeviceClass, NodeStatus
from hub.repositories import agent_tokens as agent_tokens_repo
from hub.repositories import billing as billing_repo
from hub.repositories import groups as groups_repo
from hub.repositories import licenses as license_repo
from hub.repositories import nodes as nodes_repo
from hub.repositories import remote as remote_repo
from hub.ws.bus import bus

router = APIRouter()

# Unambiguous Crockford-style alphabet (excludes 0/O, 1/I/L for easy verbal & SMS sharing)
_INVITE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_INVITE_LEN = 6
_SLUG_RE = re.compile(r"[^a-z0-9]+")

_AVATAR_PALETTE = [
    "#10b981",  # emerald
    "#6366f1",  # indigo
    "#0ea5e9",  # sky
    "#f59e0b",  # amber
    "#ec4899",  # pink
    "#8b5cf6",  # violet
    "#14b8a6",  # teal
    "#f97316",  # orange
]

CIRCLE_PLANS: dict[str, dict[str, Any]] = {
    "free": {
        "tier": "free",
        "title": "Starter Preview",
        "max_members": 2,
        "max_places": 1,
        "max_circles": 1,
        "history_hours": 24,
        "monthly_price_usd": 0.0,
        "yearly_price_usd": 0.0,
        "monthly_label": "Free",
        "yearly_label": "Free",
        "badge": None,
        "summary": "Try private location sharing with 1 other person & 1 Place.",
        "highlights": [
            "Up to 2 people (you + 1 free invite)",
            "1 saved Place geofence (e.g. Home)",
            "24-hour location breadcrumbs",
            "Live OpenFreeMap daylight & dark maps",
        ],
    },
    "family_circle": {
        "tier": "family_circle",
        "title": "Family Circle",
        "max_members": 6,
        "max_places": -1,
        "max_circles": 2,
        "history_hours": 168,  # 7 days
        "monthly_price_usd": 4.99,
        "yearly_price_usd": 49.0,
        "monthly_label": "$4.99 / mo",
        "yearly_label": "$49 / yr",
        "yearly_effective": "$4.08 / mo",
        "monthly_sku": "openmeerkat_family_circle_monthly",
        "yearly_sku": "openmeerkat_family_circle_yearly",
        "badge": "Most Popular",
        "summary": "1 person pays, up to 5 family members join completely free.",
        "highlights": [
            "Up to 6 people — only 1 person pays, everyone else joins free",
            "6-character invite code for instant family onboarding",
            "Unlimited Places geofencing (Home, School, Work) with arrival & departure alerts",
            "7-day GPS location breadcrumb history & battery/speed status",
            "24/7 screen-off iOS & Android background check-ins",
            "14-day free trial · Zero ads & zero location data resale",
        ],
    },
    "extended_circle": {
        "tier": "extended_circle",
        "title": "Extended Circle",
        "max_members": 15,
        "max_places": -1,
        "max_circles": 5,
        "history_hours": 720,  # 30 days
        "monthly_price_usd": 8.99,
        "yearly_price_usd": 89.0,
        "monthly_label": "$8.99 / mo",
        "yearly_label": "$89 / yr",
        "yearly_effective": "$7.42 / mo",
        "monthly_sku": "openmeerkat_extended_circle_monthly",
        "yearly_sku": "openmeerkat_extended_circle_yearly",
        "badge": "Best Value",
        "summary": "1 person pays for extended family, travel groups, or friend crews up to 15.",
        "highlights": [
            "Up to 15 people — only 1 person pays, up to 14 join free",
            "Create up to 5 separate circles (Family, Friends, Road Trip Crew)",
            "Unlimited Places geofencing with arrival & departure alerts",
            "30-day extended GPS breadcrumb trail history",
            "Priority SOS & safety check-in feed",
            "14-day free trial · Cancel anytime",
        ],
    },
}

_TIER_RANK = {
    "free": 0,
    "community": 0,
    "home": 0,
    "power": 1,
    "family_circle": 1,
    "extended_circle": 2,
    "team": 2,
    "enterprise": 2,
    "dedicated": 2,
}


def _map_hub_tier_to_circle_tier(raw_tier: str | None) -> str:
    t = (raw_tier or "").strip().lower()
    if t in {"extended_circle", "team", "enterprise", "dedicated"}:
        return "extended_circle"
    if t in {"family_circle", "power"}:
        return "family_circle"
    return "free"


def _slugify(raw: str, fallback: str = "member") -> str:
    cleaned = _SLUG_RE.sub("-", raw.strip().lower()).strip("-")
    return cleaned[:28] or fallback


def _avatar_color_for(seed: str) -> str:
    h = 0
    for ch in seed:
        h = (h * 31 + ord(ch)) & 0xFFFFFFFF
    return _AVATAR_PALETTE[h % len(_AVATAR_PALETTE)]


def _initials_for(name: str) -> str:
    parts = [p for p in re.split(r"\s+", name.strip()) if p]
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    cleaned = re.sub(r"[^A-Za-z0-9]", "", name).upper()
    return (cleaned[:2] or "MC").ljust(2, "X")[:2]


def _normalize_invite_code(raw: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", raw.strip().upper())


def _public_base_url(request: Request) -> str:
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
    if host:
        return f"{proto}://{host}".rstrip("/")
    return str(request.base_url).rstrip("/")


@dataclass(frozen=True)
class CallerIdentity:
    account_id: str | None
    tenant_id: str
    email: str
    display_name: str


async def _resolve_caller(
    session: AsyncSession, principal: Principal
) -> CallerIdentity:
    """Resolve authenticated Principal to a concrete email/display_name/account_id
    strictly scoped to principal.tenant_id (prevents cross-tenant ApiToken.name spoofing)."""
    account: UserAccount | None = None

    # 1. Preferred: authoritative user_account_id FK bound at authentication time.
    if principal.user_account_id:
        account = (
            await session.execute(
                select(UserAccount).where(
                    UserAccount.id == principal.user_account_id,
                    UserAccount.tenant_id == principal.tenant_id,
                    UserAccount.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()

    # 2. Legacy fallback: email in token label, strictly scoped to principal.tenant_id.
    if account is None:
        label = (principal.label or "").strip()
        candidate_email: str | None = None
        if ":" in label:
            _, maybe_email = label.split(":", 1)
            if "@" in maybe_email:
                candidate_email = maybe_email.strip().lower()
        if candidate_email:
            account = (
                await session.execute(
                    select(UserAccount).where(
                        UserAccount.tenant_id == principal.tenant_id,
                        UserAccount.email == candidate_email,
                        UserAccount.is_active.is_(True),
                    )
                )
            ).scalar_one_or_none()

    if account is None:
        account = (
            await session.execute(
                select(UserAccount)
                .where(
                    UserAccount.tenant_id == principal.tenant_id,
                    UserAccount.is_active.is_(True),
                )
                .order_by(UserAccount.created_at)
                .limit(1)
            )
        ).scalar_one_or_none()

    if account is not None:
        return CallerIdentity(
            account_id=account.id,
            tenant_id=account.tenant_id,
            email=account.email.strip().lower(),
            display_name=(account.display_name or account.email.split("@", 1)[0]).strip()[:120],
        )

    tenant = await session.get(Tenant, principal.tenant_id)
    slug = tenant.slug if tenant else "default"
    fallback_email = candidate_email or f"owner@{slug}.openmeerkat.local"
    fallback_name = (tenant.name if tenant else "Circle Organizer").strip()[:120]
    return CallerIdentity(
        account_id=None,
        tenant_id=principal.tenant_id,
        email=fallback_email,
        display_name=fallback_name,
    )


async def _generate_invite_code(session: AsyncSession) -> str:
    for _ in range(32):
        code = "".join(secrets.choice(_INVITE_ALPHABET) for _ in range(_INVITE_LEN))
        existing = (
            await session.execute(
                select(FamilyCircle.id).where(FamilyCircle.invite_code == code)
            )
        ).scalar_one_or_none()
        if existing is None:
            return code
    raise HTTPException(status_code=500, detail="Could not allocate a unique invite code")


async def _resolve_tenant_circle_tier(
    session: AsyncSession, tenant_id: str, settings: Settings
) -> str:
    """Determine the highest active Circle tier for `tenant_id` from licenses & subscriptions."""
    best = "free"

    def _promote(candidate_tier: str | None) -> None:
        nonlocal best
        mapped = _map_hub_tier_to_circle_tier(candidate_tier)
        if _TIER_RANK.get(mapped, 0) > _TIER_RANK.get(best, 0):
            best = mapped

    # 1. Active signed license record (or store-verified claims)
    lic = await license_repo.get_active(session, tenant_id)
    if lic is not None:
        if lic.raw_token:
            lm = LicenseManager()
            lm.load_from_record(lic.raw_token, {})
            _promote(str(lm.claims.get("tier") or ""))
        elif isinstance(lic.claims, dict):
            exp = lic.claims.get("exp")
            not_expired = not exp or int(exp) > int(datetime.now(timezone.utc).timestamp())
            if not_expired:
                _promote(str(lic.claims.get("tier") or ""))

    # 2. Active Stripe or Store subscription row
    sub = await billing_repo.get_subscription_for_tenant(session, tenant_id)
    if sub is not None and sub.status in {"active", "trialing"}:
        plan_cfg = settings.stripe_product_plans.get(sub.stripe_product_id)
        if isinstance(plan_cfg, dict):
            _promote(str(plan_cfg.get("tier") or ""))
        store_cfg = STORE_SKU_TO_PLAN.get(sub.stripe_product_id)
        if isinstance(store_cfg, dict):
            _promote(str(store_cfg.get("tier") or ""))
        if sub.stripe_product_id in {"family_circle", "extended_circle"}:
            _promote(sub.stripe_product_id)

    return best


async def _effective_circle_plan(
    session: AsyncSession, circle: FamilyCircle, settings: Settings
) -> dict[str, Any]:
    tenant_tier = await _resolve_tenant_circle_tier(session, circle.tenant_id, settings)
    stored_tier = _map_hub_tier_to_circle_tier(circle.plan_tier)
    effective_tier = (
        tenant_tier
        if _TIER_RANK.get(tenant_tier, 0) >= _TIER_RANK.get(stored_tier, 0)
        else stored_tier
    )
    plan = dict(CIRCLE_PLANS[effective_tier])
    # Respect explicit max_members if higher than plan default (e.g. custom promo)
    if circle.max_members > plan["max_members"]:
        plan["max_members"] = circle.max_members
    return plan


async def _provision_member_node_and_token(
    session: AsyncSession,
    *,
    circle: FamilyCircle,
    group: ClientGroup,
    display_name: str,
    platform: str,
    actor: str,
) -> tuple[Node, AgentEnrollmentToken, str]:
    """Create a Node in the circle's ClientGroup + a scoped AgentEnrollmentToken for /api/v1/agent/checkin."""
    norm_plat = platform.strip().lower()
    if norm_plat not in {"ios", "android", "macos", "windows", "linux", "web"}:
        norm_plat = "ios"
    node_platform = "ios" if norm_plat == "web" else norm_plat
    tid = _initials_for(display_name)
    slug = _slugify(display_name)
    node_id = f"circle-{circle.id[:6]}-{slug}-{secrets.token_hex(2)}"

    token_row, raw_token = await agent_tokens_repo.create(
        session,
        tenant_id=circle.tenant_id,
        group_id=group.id,
        name=f"circle:{circle.name[:40]}:{display_name[:40]}",
        created_by=actor,
        expires_at=None,
    )

    now = datetime.now(timezone.utc)
    node = Node(
        node_id=node_id,
        hostname=display_name,
        group_id=group.id,
        device_class=DeviceClass.MOBILE.value,
        platform=node_platform,
        agent_version="meerkat-circle",
        status=NodeStatus.UNKNOWN,
        first_seen=now,
        labels={
            "custom_hostname": True,
            "custom_group": True,
            "custom_device_class": True,
            "tracker_id": tid,
            "is_person": True,
            "circle_id": circle.id,
        },
    )
    session.add(node)
    await session.flush()
    return node, token_row, raw_token


async def _get_circle_and_membership(
    session: AsyncSession, circle_id: str, caller: CallerIdentity
) -> tuple[FamilyCircle, CircleMember]:
    circle = await session.get(FamilyCircle, circle_id)
    if circle is None or not circle.is_active:
        raise HTTPException(status_code=404, detail="Circle not found")

    member = (
        await session.execute(
            select(CircleMember).where(
                CircleMember.circle_id == circle.id,
                CircleMember.email == caller.email,
            )
        )
    ).scalar_one_or_none()
    if member is None and caller.account_id:
        member = (
            await session.execute(
                select(CircleMember).where(
                    CircleMember.circle_id == circle.id,
                    CircleMember.user_account_id == caller.account_id,
                )
            )
        ).scalar_one_or_none()

    if member is None:
        raise HTTPException(status_code=403, detail="You are not a member of this circle")
    return circle, member


def _serialize_member(
    member: CircleMember,
    node: Node | None,
    watches: list[Any] | None = None,
) -> dict[str, Any]:
    from hub.api.v1.circle_watches import serialize_watch
    from hub.services.family_care import wellness_checked_in_today

    battery_pct: float | None = None
    battery_charging: bool | None = None
    heart_rate_bpm: int | None = None
    active_device_label: str | None = None
    if node and isinstance(node.last_telemetry, dict):
        batt = node.last_telemetry.get("battery")
        if isinstance(batt, dict):
            if isinstance(batt.get("pct"), (int, float)):
                battery_pct = round(float(batt["pct"]), 1)
            if isinstance(batt.get("charging"), bool):
                battery_charging = batt["charging"]
        if isinstance(node.last_telemetry.get("heart_rate_bpm"), int):
            heart_rate_bpm = node.last_telemetry["heart_rate_bpm"]
        if isinstance(node.last_telemetry.get("active_device"), str):
            active_device_label = node.last_telemetry["active_device"]

    location: dict[str, Any] | None = None
    if member.sharing_enabled and node and isinstance(node.last_location, dict):
        location = dict(node.last_location)

    status_val = "UNKNOWN"
    last_seen_iso: str | None = None
    platform: str | None = None
    if node is not None:
        status_val = node.status.value if isinstance(node.status, NodeStatus) else str(node.status)
        if node.last_seen is not None:
            last_seen_iso = node.last_seen.isoformat()
        platform = node.platform

    watch_list = [serialize_watch(w) for w in (watches or [])]
    if heart_rate_bpm is None:
        for w in watches or []:
            if getattr(w, "heart_rate_bpm", None) is not None:
                heart_rate_bpm = w.heart_rate_bpm
                break

    ice_card = {
        "blood_type": member.ice_blood_type,
        "allergies": member.ice_allergies,
        "medications": member.ice_medications,
        "doctor_phone": member.ice_doctor_phone,
        "notes": member.ice_notes,
        "has_info": any(
            bool((v or "").strip())
            for v in (
                member.ice_blood_type,
                member.ice_allergies,
                member.ice_medications,
                member.ice_doctor_phone,
                member.ice_notes,
            )
        ),
    }

    return {
        "id": member.id,
        "display_name": member.display_name,
        "email": member.email,
        "initials": _initials_for(member.display_name),
        "avatar_color": member.avatar_color,
        "role": member.role,
        "is_payer": member.role == "owner",
        "sharing_enabled": member.sharing_enabled,
        "teen_driver_enabled": bool(member.teen_driver_enabled),
        "max_speed_mph": member.max_speed_mph,
        "speed_over_limit_mph": float(member.speed_over_limit_mph or 10.0),
        "curfew_enabled": bool(member.curfew_enabled),
        "curfew_start": member.curfew_start,
        "curfew_end": member.curfew_end,
        "low_battery_alert_enabled": bool(member.low_battery_alert_enabled),
        "low_battery_threshold": int(member.low_battery_threshold or 15),
        "night_wander_enabled": bool(member.night_wander_enabled),
        "night_wander_start": member.night_wander_start,
        "night_wander_end": member.night_wander_end,
        "wellness_checkin_enabled": bool(member.wellness_checkin_enabled),
        "wellness_cutoff_time": member.wellness_cutoff_time,
        "last_wellness_ok_at": (
            member.last_wellness_ok_at.isoformat() if member.last_wellness_ok_at else None
        ),
        "wellness_checked_in_today": wellness_checked_in_today(member),
        "expected_place_name": member.expected_place_name,
        "expected_by_time": member.expected_by_time,
        "ice": ice_card,
        "watches": watch_list,
        "heart_rate_bpm": heart_rate_bpm,
        "active_device_label": active_device_label,
        "node_id": member.node_id,
        "platform": platform,
        "status": status_val,
        "last_seen": last_seen_iso or (member.last_checkin_at.isoformat() if member.last_checkin_at else None),
        "battery_pct": battery_pct,
        "battery_charging": battery_charging,
        "location": location,
        "joined_at": member.joined_at.isoformat() if member.joined_at else None,
    }


async def _serialize_circle_detail(
    session: AsyncSession,
    circle: FamilyCircle,
    viewer_member: CircleMember,
    settings: Settings,
) -> dict[str, Any]:
    from hub.models import CircleWatchDevice

    plan = await _effective_circle_plan(session, circle, settings)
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

    watch_rows = list(
        (
            await session.execute(
                select(CircleWatchDevice)
                .where(
                    CircleWatchDevice.circle_id == circle.id,
                    CircleWatchDevice.is_active.is_(True),
                )
                .order_by(CircleWatchDevice.paired_at)
            )
        ).scalars()
    )
    watches_by_member: dict[str, list[CircleWatchDevice]] = {}
    for w in watch_rows:
        watches_by_member.setdefault(w.member_id, []).append(w)

    places_rows = list(
        (
            await session.execute(
                select(GeofenceZone)
                .where(GeofenceZone.tenant_id == circle.tenant_id)
                .order_by(GeofenceZone.name)
            )
        ).scalars()
    )
    events_rows = list(
        (
            await session.execute(
                select(CircleCheckinEvent)
                .where(CircleCheckinEvent.circle_id == circle.id)
                .order_by(desc(CircleCheckinEvent.created_at))
                .limit(30)
            )
        ).scalars()
    )

    group = await session.get(ClientGroup, circle.group_id)
    max_members = int(plan["max_members"])
    member_count = len(members_rows)

    return {
        "id": circle.id,
        "name": circle.name,
        "invite_code": circle.invite_code,
        "invite_code_rotated_at": circle.invite_code_rotated_at.isoformat(),
        "client_group": group.slug if group else "family",
        "plan": {
            "tier": plan["tier"],
            "title": plan["title"],
            "max_members": max_members,
            "max_places": plan["max_places"],
            "history_hours": plan["history_hours"],
        },
        "member_count": member_count,
        "max_members": max_members,
        "seats_remaining": max(0, max_members - member_count),
        "is_full": member_count >= max_members,
        "is_payer": viewer_member.role == "owner",
        "my_role": viewer_member.role,
        "my_member_id": viewer_member.id,
        "my_node_id": viewer_member.node_id,
        "my_sharing_enabled": viewer_member.sharing_enabled,
        "members": [
            _serialize_member(m, nodes_by_id.get(m.node_id or ""), watches_by_member.get(m.id))
            for m in members_rows
        ],
        "places": [
            {
                "id": z.id,
                "name": z.name,
                "lat": z.lat,
                "lon": z.lon,
                "radius_m": z.radius_m,
                "alert_on_enter": z.alert_on_enter,
                "alert_on_exit": z.alert_on_exit,
                "max_speed_mph": z.max_speed_mph,
                "severity": z.severity,
                "enabled": z.enabled,
            }
            for z in places_rows
        ],
        "recent_events": [
            {
                "id": ev.id,
                "member_id": ev.member_id,
                "kind": ev.kind,
                "message": ev.message,
                "lat": ev.lat,
                "lon": ev.lon,
                "place_name": ev.place_name,
                "created_at": ev.created_at.isoformat(),
            }
            for ev in events_rows
        ],
        "created_at": circle.created_at.isoformat(),
    }


def _find_stripe_plan_for_tier(settings: Settings, tier: str) -> tuple[str, dict[str, Any]] | None:
    target = tier.strip().lower()
    for product_id, plan in settings.stripe_product_plans.items():
        if isinstance(plan, dict) and str(plan.get("tier") or "").strip().lower() == target:
            if plan.get("price_id"):
                return product_id, plan
    return None


# -- Request Schemas ---------------------------------------------------------


class CreateCircleRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    display_name: str | None = Field(default=None, max_length=120)
    platform: str = Field(default="ios", max_length=24)


class JoinCircleRequest(BaseModel):
    invite_code: str = Field(..., min_length=4, max_length=16)
    display_name: str | None = Field(default=None, max_length=120)
    platform: str = Field(default="ios", max_length=24)


class UpdateCircleRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)


class UpdateMyMemberRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    sharing_enabled: bool | None = None
    avatar_color: str | None = Field(default=None, max_length=16)


class UpdateDriverSafetyRequest(BaseModel):
    teen_driver_enabled: bool | None = None
    max_speed_mph: float | None = Field(default=None, ge=20.0, le=100.0)
    speed_over_limit_mph: float | None = Field(default=None, ge=0.0, le=30.0)
    curfew_enabled: bool | None = None
    curfew_start: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    curfew_end: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")


class CircleCheckinRequest(BaseModel):
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lon: float | None = Field(default=None, ge=-180.0, le=180.0)
    accuracy_m: float | None = Field(default=None, ge=0.0, le=50000.0)
    altitude_m: float | None = None
    speed_mps: float | None = Field(default=None, ge=0.0, le=500.0)
    battery_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    charging: bool | None = None
    note: str | None = Field(default=None, max_length=240)
    kind: str = Field(default="checkin", max_length=24)  # checkin | sos
    source: str = Field(default="circle-app", max_length=64)


class CirclePlaceCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    radius_m: float = Field(default=200.0, ge=30.0, le=25000.0)
    alert_on_enter: bool = True
    alert_on_exit: bool = True
    max_speed_mph: float | None = Field(default=None, ge=5.0, le=85.0)
    severity: str = Field(default="INFO", max_length=16)


class CirclePlaceUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    radius_m: float | None = Field(default=None, ge=30.0, le=25000.0)
    alert_on_enter: bool | None = None
    alert_on_exit: bool | None = None
    max_speed_mph: float | None = Field(default=None, ge=5.0, le=85.0)
    clear_max_speed: bool = False
    enabled: bool | None = None


class CircleCheckoutRequest(BaseModel):
    plan: str = Field(..., pattern="^(family_circle|extended_circle)$")
    interval: str = Field(default="month", max_length=16)
    circle_id: str | None = Field(default=None, max_length=64)
    return_url: str | None = Field(default=None, max_length=500)


# -- Public Discovery & Invite Preview Endpoints -----------------------------


@router.get("/circles/plans")
async def get_circle_plans() -> dict:
    """Return canonical 1-payer Friends & Family Circle plans and billing availability."""
    settings = get_settings()
    paid_plans = []
    for tier in ("family_circle", "extended_circle"):
        spec = dict(CIRCLE_PLANS[tier])
        stripe_match = _find_stripe_plan_for_tier(settings, tier)
        spec["stripe_available"] = bool(settings.stripe_secret_key and stripe_match is not None)
        spec["stripe_product_id"] = stripe_match[0] if stripe_match else None
        spec["annual_available"] = True
        paid_plans.append(spec)
    return {
        "model": "one_payer_everyone_else_free",
        "trial_days": max(0, int(settings.stripe_trial_days or 0)),
        "free_plan": CIRCLE_PLANS["free"],
        "plans": paid_plans,
    }


@router.get("/circles/invite/{code}")
async def preview_circle_invite(
    code: str,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Safe public preview of a 6-character circle invite code (never exposes locations or emails)."""
    normalized = _normalize_invite_code(code)
    if len(normalized) != _INVITE_LEN:
        raise HTTPException(status_code=404, detail="Invite code must be 6 characters")

    circle = (
        await session.execute(
            select(FamilyCircle).where(
                FamilyCircle.invite_code == normalized,
                FamilyCircle.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if circle is None:
        raise HTTPException(status_code=404, detail="Circle invite code not found")

    settings = get_settings()
    plan = await _effective_circle_plan(session, circle, settings)
    members = list(
        (
            await session.execute(
                select(CircleMember).where(CircleMember.circle_id == circle.id)
            )
        ).scalars()
    )
    owner = next((m for m in members if m.role == "owner"), None)
    organizer_first = (owner.display_name.split()[0] if owner and owner.display_name else "Your organizer")
    max_members = int(plan["max_members"])

    return {
        "valid": True,
        "invite_code": circle.invite_code,
        "circle_name": circle.name,
        "organizer_name": organizer_first,
        "plan_title": plan["title"],
        "member_count": len(members),
        "max_members": max_members,
        "seats_remaining": max(0, max_members - len(members)),
        "is_full": len(members) >= max_members,
        "joins_free": True,
    }


# -- Authenticated Circle CRUD & 1-Payer Join Endpoints ----------------------


@router.get("/circles")
async def list_my_circles(
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    """List all circles where the authenticated user is the payer OR a free invited member."""
    settings = get_settings()
    caller = await _resolve_caller(session, principal)

    stmt = (
        select(FamilyCircle, CircleMember)
        .join(CircleMember, CircleMember.circle_id == FamilyCircle.id)
        .where(FamilyCircle.is_active.is_(True))
    )
    if caller.account_id:
        stmt = stmt.where(
            (CircleMember.email == caller.email)
            | (CircleMember.user_account_id == caller.account_id)
        )
    else:
        stmt = stmt.where(CircleMember.email == caller.email)

    rows = (await session.execute(stmt.order_by(FamilyCircle.created_at))).all()

    seen_ids: set[str] = set()
    circles_out: list[dict[str, Any]] = []
    for circle, my_member in rows:
        if circle.id in seen_ids:
            continue
        seen_ids.add(circle.id)
        circles_out.append(
            await _serialize_circle_detail(session, circle, my_member, settings)
        )

    own_tier = await _resolve_tenant_circle_tier(session, caller.tenant_id, settings)
    return {
        "me": {
            "email": caller.email,
            "display_name": caller.display_name,
            "plan": CIRCLE_PLANS[own_tier],
        },
        "circles": circles_out,
        "total": len(circles_out),
    }


@router.post("/circles", status_code=status.HTTP_201_CREATED)
async def create_circle(
    body: CreateCircleRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    """Create a new 1-payer Friends & Family Circle with a 6-character invite code."""
    settings = get_settings()
    caller = await _resolve_caller(session, principal)
    own_tier = await _resolve_tenant_circle_tier(session, caller.tenant_id, settings)
    plan = CIRCLE_PLANS[own_tier]

    owned_count = len(
        (
            await session.execute(
                select(FamilyCircle.id).where(
                    FamilyCircle.tenant_id == caller.tenant_id,
                    FamilyCircle.is_active.is_(True),
                )
            )
        ).all()
    )
    if owned_count >= int(plan["max_circles"]):
        raise HTTPException(
            status_code=403,
            detail=(
                f"Your current {plan['title']} plan allows up to {plan['max_circles']} "
                f"circle(s). Upgrade to Family Circle ($4.99/mo) or Extended Circle ($8.99/mo) to create more."
            ),
        )

    name = body.name.strip()
    display_name = (body.display_name or caller.display_name).strip()[:120] or "Organizer"
    invite_code = await _generate_invite_code(session)

    group_slug = f"circle-{_slugify(name, 'family')}-{secrets.token_hex(2)}"
    group = ClientGroup(
        tenant_id=caller.tenant_id,
        slug=group_slug[:64],
        name=name,
        description=f"Meerkat Circle ({invite_code})",
    )
    session.add(group)
    await session.flush()

    circle = FamilyCircle(
        tenant_id=caller.tenant_id,
        group_id=group.id,
        owner_account_id=caller.account_id,
        name=name,
        invite_code=invite_code,
        plan_tier=own_tier,
        max_members=int(plan["max_members"]),
        is_active=True,
    )
    session.add(circle)
    await session.flush()

    node, token_row, raw_checkin_token = await _provision_member_node_and_token(
        session,
        circle=circle,
        group=group,
        display_name=display_name,
        platform=body.platform,
        actor=caller.email,
    )

    owner_member = CircleMember(
        circle_id=circle.id,
        user_account_id=caller.account_id,
        email=caller.email,
        display_name=display_name,
        avatar_color=_avatar_color_for(caller.email),
        role="owner",
        node_id=node.node_id,
        agent_token_id=token_row.id,
        sharing_enabled=True,
    )
    session.add(owner_member)
    await session.flush()

    session.add(
        CircleCheckinEvent(
            circle_id=circle.id,
            member_id=owner_member.id,
            kind="joined",
            message=f"{display_name} created {name}",
        )
    )
    await remote_repo.append_audit(
        session,
        tenant_id=caller.tenant_id,
        actor=caller.email,
        action="circle.created",
        target_type="family_circle",
        target_id=circle.id,
        details={"name": name, "invite_code": invite_code, "plan_tier": own_tier},
    )
    await session.commit()

    detail = await _serialize_circle_detail(session, circle, owner_member, settings)
    base_url = _public_base_url(request)
    return {
        "circle": detail,
        "checkin_token": raw_checkin_token,
        "node_id": node.node_id,
        "client_group": group.slug,
        "checkin_url": f"{base_url}/api/v1/agent/checkin",
    }


@router.post("/circles/join")
async def join_circle_by_code(
    body: JoinCircleRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    """Join an existing circle completely FREE using its 6-character invite code."""
    settings = get_settings()
    caller = await _resolve_caller(session, principal)
    normalized = _normalize_invite_code(body.invite_code)
    if len(normalized) != _INVITE_LEN:
        raise HTTPException(
            status_code=422, detail="Please enter a valid 6-character circle invite code."
        )

    circle = (
        await session.execute(
            select(FamilyCircle).where(
                FamilyCircle.invite_code == normalized,
                FamilyCircle.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if circle is None:
        raise HTTPException(
            status_code=404,
            detail="No circle matches that 6-character invite code. Double-check with your organizer.",
        )

    group = await session.get(ClientGroup, circle.group_id)
    if group is None:
        raise HTTPException(status_code=500, detail="Circle group configuration is missing")

    existing_member = (
        await session.execute(
            select(CircleMember).where(
                CircleMember.circle_id == circle.id,
                CircleMember.email == caller.email,
            )
        )
    ).scalar_one_or_none()

    base_url = _public_base_url(request)
    if existing_member is not None:
        # Idempotent rejoin: mint a fresh check-in token for this device
        if existing_member.agent_token_id:
            await agent_tokens_repo.revoke(session, circle.tenant_id, existing_member.agent_token_id)
        token_row, raw_token = await agent_tokens_repo.create(
            session,
            tenant_id=circle.tenant_id,
            group_id=group.id,
            name=f"circle:{circle.name[:40]}:{existing_member.display_name[:40]}",
            created_by=caller.email,
            expires_at=None,
        )
        existing_member.agent_token_id = token_row.id
        if body.display_name and body.display_name.strip():
            existing_member.display_name = body.display_name.strip()[:120]
        await session.commit()
        detail = await _serialize_circle_detail(session, circle, existing_member, settings)
        return {
            "joined": True,
            "already_member": True,
            "circle": detail,
            "checkin_token": raw_token,
            "node_id": existing_member.node_id,
            "client_group": group.slug,
            "checkin_url": f"{base_url}/api/v1/agent/checkin",
        }

    # Enforce 1-payer seat limit
    plan = await _effective_circle_plan(session, circle, settings)
    max_members = int(plan["max_members"])
    current_members = len(
        (
            await session.execute(
                select(CircleMember.id).where(CircleMember.circle_id == circle.id)
            )
        ).all()
    )
    if current_members >= max_members:
        raise HTTPException(
            status_code=403,
            detail=(
                f"'{circle.name}' has reached its {max_members}-person limit on the {plan['title']} plan. "
                "Ask the circle organizer to upgrade to Family Circle (up to 6 people, $4.99/mo) "
                "or Extended Circle (up to 15 people, $8.99/mo)."
            ),
        )

    display_name = (body.display_name or caller.display_name).strip()[:120] or "Member"
    node, token_row, raw_checkin_token = await _provision_member_node_and_token(
        session,
        circle=circle,
        group=group,
        display_name=display_name,
        platform=body.platform,
        actor=caller.email,
    )

    member = CircleMember(
        circle_id=circle.id,
        user_account_id=caller.account_id,
        email=caller.email,
        display_name=display_name,
        avatar_color=_avatar_color_for(f"{circle.id}:{caller.email}"),
        role="member",
        node_id=node.node_id,
        agent_token_id=token_row.id,
        sharing_enabled=True,
    )
    session.add(member)
    await session.flush()

    session.add(
        CircleCheckinEvent(
            circle_id=circle.id,
            member_id=member.id,
            kind="joined",
            message=f"{display_name} joined {circle.name} for free",
        )
    )
    await remote_repo.append_audit(
        session,
        tenant_id=circle.tenant_id,
        actor=caller.email,
        action="circle.member_joined",
        target_type="family_circle",
        target_id=circle.id,
        details={"member_email": caller.email, "display_name": display_name, "node_id": node.node_id},
    )
    await session.commit()

    await bus.publish(
        {
            "type": "node.telemetry",
            "node_id": node.node_id,
            "tenant_id": circle.tenant_id,
            "group_id": group.id,
        }
    )

    detail = await _serialize_circle_detail(session, circle, member, settings)
    return {
        "joined": True,
        "already_member": False,
        "circle": detail,
        "checkin_token": raw_checkin_token,
        "node_id": node.node_id,
        "client_group": group.slug,
        "checkin_url": f"{base_url}/api/v1/agent/checkin",
    }


@router.get("/circles/{circle_id}")
async def get_circle_detail(
    circle_id: str,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    """Fetch live Circle members, locations, Places geofences, and activity feed."""
    settings = get_settings()
    caller = await _resolve_caller(session, principal)
    circle, member = await _get_circle_and_membership(session, circle_id, caller)
    return await _serialize_circle_detail(session, circle, member, settings)


@router.patch("/circles/{circle_id}")
async def update_circle(
    circle_id: str,
    body: UpdateCircleRequest,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    settings = get_settings()
    caller = await _resolve_caller(session, principal)
    circle, member = await _get_circle_and_membership(session, circle_id, caller)
    if member.role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Only the circle organizer can rename the circle")
    circle.name = body.name.strip()
    group = await session.get(ClientGroup, circle.group_id)
    if group is not None:
        group.name = circle.name
    await session.commit()
    return await _serialize_circle_detail(session, circle, member, settings)


@router.delete("/circles/{circle_id}")
async def delete_circle(
    circle_id: str,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    caller = await _resolve_caller(session, principal)
    circle, member = await _get_circle_and_membership(session, circle_id, caller)
    if member.role != "owner":
        raise HTTPException(status_code=403, detail="Only the circle organizer can delete the circle")

    members = list(
        (
            await session.execute(
                select(CircleMember).where(CircleMember.circle_id == circle.id)
            )
        ).scalars()
    )
    for m in members:
        if m.agent_token_id:
            await agent_tokens_repo.revoke(session, circle.tenant_id, m.agent_token_id)

    circle.is_active = False
    await remote_repo.append_audit(
        session,
        tenant_id=circle.tenant_id,
        actor=caller.email,
        action="circle.deleted",
        target_type="family_circle",
        target_id=circle.id,
        details={"name": circle.name},
    )
    await session.commit()
    return {"deleted": circle_id}


@router.post("/circles/{circle_id}/invite/rotate")
async def rotate_invite_code(
    circle_id: str,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    """Generate a new 6-character invite code without removing existing members."""
    caller = await _resolve_caller(session, principal)
    circle, member = await _get_circle_and_membership(session, circle_id, caller)
    if member.role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Only the circle organizer can rotate the invite code")

    new_code = await _generate_invite_code(session)
    circle.invite_code = new_code
    circle.invite_code_rotated_at = datetime.now(timezone.utc)
    await remote_repo.append_audit(
        session,
        tenant_id=circle.tenant_id,
        actor=caller.email,
        action="circle.invite_rotated",
        target_type="family_circle",
        target_id=circle.id,
        details={"invite_code": new_code},
    )
    await session.commit()
    return {
        "circle_id": circle.id,
        "invite_code": circle.invite_code,
        "invite_code_rotated_at": circle.invite_code_rotated_at.isoformat(),
    }


@router.post("/circles/{circle_id}/device-token")
async def issue_member_checkin_token(
    circle_id: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    """Mint or refresh a scoped AgentEnrollmentToken for `/api/v1/agent/checkin` screen-off updates."""
    caller = await _resolve_caller(session, principal)
    circle, member = await _get_circle_and_membership(session, circle_id, caller)
    group = await session.get(ClientGroup, circle.group_id)
    if group is None:
        raise HTTPException(status_code=500, detail="Circle group missing")

    if member.agent_token_id:
        await agent_tokens_repo.revoke(session, circle.tenant_id, member.agent_token_id)

    token_row, raw_token = await agent_tokens_repo.create(
        session,
        tenant_id=circle.tenant_id,
        group_id=group.id,
        name=f"circle:{circle.name[:40]}:{member.display_name[:40]}",
        created_by=caller.email,
        expires_at=None,
    )
    member.agent_token_id = token_row.id
    await session.commit()

    base_url = _public_base_url(request)
    return {
        "circle_id": circle.id,
        "node_id": member.node_id,
        "client_group": group.slug,
        "checkin_token": raw_token,
        "checkin_url": f"{base_url}/api/v1/agent/checkin",
    }


@router.patch("/circles/{circle_id}/members/me")
async def update_my_membership(
    circle_id: str,
    body: UpdateMyMemberRequest,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    """Update own display name, avatar color, or toggle location sharing pause (ghost mode)."""
    caller = await _resolve_caller(session, principal)
    circle, member = await _get_circle_and_membership(session, circle_id, caller)

    node = await session.get(Node, member.node_id) if member.node_id else None
    if body.display_name is not None:
        clean_name = body.display_name.strip()[:120]
        if clean_name:
            member.display_name = clean_name
            if node is not None:
                node.hostname = clean_name
                labels = dict(node.labels) if isinstance(node.labels, dict) else {}
                labels["tracker_id"] = _initials_for(clean_name)
                node.labels = labels

    if body.avatar_color is not None and re.fullmatch(r"#[0-9a-fA-F]{6}", body.avatar_color.strip()):
        member.avatar_color = body.avatar_color.strip().lower()

    if body.sharing_enabled is not None and body.sharing_enabled != member.sharing_enabled:
        member.sharing_enabled = body.sharing_enabled
        session.add(
            CircleCheckinEvent(
                circle_id=circle.id,
                member_id=member.id,
                kind="sharing_resumed" if body.sharing_enabled else "sharing_paused",
                message=(
                    f"{member.display_name} resumed location sharing"
                    if body.sharing_enabled
                    else f"{member.display_name} paused location sharing"
                ),
            )
        )

    await session.commit()
    return {"member": _serialize_member(member, node)}


@router.delete("/circles/{circle_id}/members/{member_id}")
async def remove_or_leave_member(
    circle_id: str,
    member_id: str,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    """Leave a circle (self) or remove a member (owner/admin), revoking their check-in token."""
    caller = await _resolve_caller(session, principal)
    circle, actor_member = await _get_circle_and_membership(session, circle_id, caller)

    target = await session.get(CircleMember, member_id)
    if target is None or target.circle_id != circle.id:
        raise HTTPException(status_code=404, detail="Circle member not found")

    is_self = target.id == actor_member.id
    if not is_self and actor_member.role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Only the circle organizer can remove members")
    if target.role == "owner":
        raise HTTPException(
            status_code=400,
            detail="The circle organizer cannot leave without deleting the circle.",
        )

    if target.agent_token_id:
        await agent_tokens_repo.revoke(session, circle.tenant_id, target.agent_token_id)

    if target.node_id:
        node = await session.get(Node, target.node_id)
        if node is not None:
            await nodes_repo.delete(session, node)

    await session.delete(target)
    await remote_repo.append_audit(
        session,
        tenant_id=circle.tenant_id,
        actor=caller.email,
        action="circle.member_left" if is_self else "circle.member_removed",
        target_type="family_circle",
        target_id=circle.id,
        details={"member_email": target.email, "display_name": target.display_name},
    )
    await session.commit()
    return {"removed": member_id}


# -- Member Live Check-In, Places Geofencing, & Breadcrumb Trails ------------


@router.post("/circles/{circle_id}/checkin")
async def circle_member_checkin(
    circle_id: str,
    body: CircleCheckinRequest,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    """Foreground / one-tap check-in or SOS alert for a circle member."""
    caller = await _resolve_caller(session, principal)
    circle, member = await _get_circle_and_membership(session, circle_id, caller)

    node = await session.get(Node, member.node_id) if member.node_id else None
    if node is None:
        group = await session.get(ClientGroup, circle.group_id)
        if group is None:
            raise HTTPException(status_code=500, detail="Circle group missing")
        node, token_row, _ = await _provision_member_node_and_token(
            session,
            circle=circle,
            group=group,
            display_name=member.display_name,
            platform="ios",
            actor=caller.email,
        )
        member.node_id = node.node_id
        member.agent_token_id = token_row.id

    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    node.status = NodeStatus.ONLINE
    node.last_seen = now
    member.last_checkin_at = now

    telemetry = dict(node.last_telemetry) if isinstance(node.last_telemetry, dict) else {}
    telemetry["timestamp"] = now_iso
    if body.battery_pct is not None:
        telemetry["battery"] = {
            "pct": round(float(body.battery_pct), 1),
            "charging": bool(body.charging) if body.charging is not None else False,
        }
    node.last_telemetry = telemetry

    prev_loc = dict(node.last_location) if isinstance(node.last_location, dict) else None
    prev_zone = prev_loc.get("zone") if prev_loc else None
    zone_name: str | None = None
    driving_alert: dict[str, Any] | None = None
    loc: dict[str, Any] | None = None

    if body.lat is not None and body.lon is not None and (member.sharing_enabled or body.kind == "sos"):
        raw_loc = {
            "lat": float(body.lat),
            "lon": float(body.lon),
            "accuracy_m": body.accuracy_m,
            "altitude_m": body.altitude_m,
            "speed_mps": body.speed_mps,
            "source": body.source or "circle-app",
            "updated_at": now_iso,
        }
        loc = nodes_repo.sanitize_location(raw_loc)
        if loc is not None:
            node.last_location = loc
            inside_places = await evaluate_geofences(session, circle.tenant_id, node)
            if inside_places:
                zone_name = inside_places[0]
                loc = {**loc, "zone": zone_name}
                node.last_location = loc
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
            nodes_repo.append_location_breadcrumb(node, loc, battery_pct=body.battery_pct)

            if zone_name and zone_name != prev_zone:
                session.add(
                    CircleCheckinEvent(
                        circle_id=circle.id,
                        member_id=member.id,
                        kind="place_enter",
                        message=f"{member.display_name} arrived at {zone_name}",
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
                        message=f"{member.display_name} left {prev_zone}",
                        lat=loc["lat"],
                        lon=loc["lon"],
                        place_name=prev_zone,
                    )
                )
                from hub.services.family_care import evaluate_night_wandering

                await evaluate_night_wandering(
                    session,
                    member=member,
                    tenant_id=circle.tenant_id,
                    node=node,
                    prev_zone=prev_zone,
                    zone_name=zone_name,
                    loc=loc,
                    now_utc=now,
                )

    from hub.services.family_care import (
        evaluate_low_battery,
        mark_wellness_ok,
        record_emergency_event,
    )

    mark_wellness_ok(member, now)
    battery_alert = await evaluate_low_battery(
        session,
        member=member,
        tenant_id=circle.tenant_id,
        node=node,
        battery_pct=body.battery_pct,
        charging=body.charging,
        zone_name=zone_name or prev_zone,
        loc=loc,
        now_utc=now,
    )

    raw_kind = body.kind.strip().lower()
    kind = raw_kind if raw_kind in {"sos", "fall_alert", "crash_alert"} else "checkin"
    if kind in {"sos", "fall_alert", "crash_alert"}:
        await record_emergency_event(
            session,
            member=member,
            tenant_id=circle.tenant_id,
            node=node,
            kind=kind,
            note=body.note,
            lat=loc["lat"] if loc else None,
            lon=loc["lon"] if loc else None,
            zone_name=zone_name,
        )
    elif body.note and body.note.strip():
        place_suffix = f" at {zone_name}" if zone_name else ""
        session.add(
            CircleCheckinEvent(
                circle_id=circle.id,
                member_id=member.id,
                kind="checkin",
                message=f"{member.display_name} checked in{place_suffix}: {body.note.strip()}",
                lat=loc["lat"] if loc else None,
                lon=loc["lon"] if loc else None,
                place_name=zone_name,
            )
        )

    await session.commit()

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
        "kind": kind,
        "zone": zone_name,
        "driving_alert": driving_alert,
        "battery_alert": battery_alert,
        "checked_in_at": now_iso,
        "member": _serialize_member(member, node),
    }


@router.patch("/circles/{circle_id}/members/{member_id}/driver-safety")
async def update_member_driver_safety(
    circle_id: str,
    member_id: str,
    body: UpdateDriverSafetyRequest,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    """Configure Teen Driver Safety (speed cap, road speed-limit buffer, night curfew)."""
    caller = await _resolve_caller(session, principal)
    circle, actor = await _get_circle_and_membership(session, circle_id, caller)
    if actor.role not in {"owner", "admin"}:
        raise HTTPException(
            status_code=403,
            detail="Only the circle organizer can change Teen Driver Safety settings",
        )

    target = await session.get(CircleMember, member_id)
    if target is None or target.circle_id != circle.id:
        raise HTTPException(status_code=404, detail="Circle member not found")

    if body.teen_driver_enabled is not None:
        target.teen_driver_enabled = body.teen_driver_enabled
    if body.max_speed_mph is not None:
        target.max_speed_mph = round(float(body.max_speed_mph), 1)
    if body.speed_over_limit_mph is not None:
        target.speed_over_limit_mph = round(float(body.speed_over_limit_mph), 1)
    if body.curfew_enabled is not None:
        target.curfew_enabled = body.curfew_enabled
    if body.curfew_start is not None:
        target.curfew_start = body.curfew_start
    if body.curfew_end is not None:
        target.curfew_end = body.curfew_end

    await remote_repo.append_audit(
        session,
        tenant_id=circle.tenant_id,
        actor=caller.email,
        action="circle.driver_safety_updated",
        target_type="circle_member",
        target_id=target.id,
        details={
            "teen_driver_enabled": target.teen_driver_enabled,
            "max_speed_mph": target.max_speed_mph,
            "speed_over_limit_mph": target.speed_over_limit_mph,
            "curfew_enabled": target.curfew_enabled,
        },
    )
    await session.commit()
    node = await session.get(Node, target.node_id) if target.node_id else None
    return {"member": _serialize_member(target, node)}


@router.get("/circles/{circle_id}/members/{member_id}/driving")
async def get_member_driving_summary(
    circle_id: str,
    member_id: str,
    days: int = Query(default=7, ge=1, le=30),
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    """Return Teen Driver Safety Score (0-100), top speed, miles driven, and speeding events."""
    from hub.services.driving_safety import build_driving_summary

    caller = await _resolve_caller(session, principal)
    circle, _viewer = await _get_circle_and_membership(session, circle_id, caller)

    target = await session.get(CircleMember, member_id)
    if target is None or target.circle_id != circle.id:
        raise HTTPException(status_code=404, detail="Circle member not found")

    node = await session.get(Node, target.node_id) if target.node_id else None
    return await build_driving_summary(session, member=target, node=node, days=days)


@router.post("/circles/{circle_id}/places", status_code=status.HTTP_201_CREATED)
async def create_circle_place(
    circle_id: str,
    body: CirclePlaceCreateRequest,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    """Create a Place geofence (Home, School, Work) or Slow Zone for a circle."""
    settings = get_settings()
    caller = await _resolve_caller(session, principal)
    circle, member = await _get_circle_and_membership(session, circle_id, caller)
    if member.role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Only the circle organizer can manage Places")

    plan = await _effective_circle_plan(session, circle, settings)
    max_places = int(plan["max_places"])
    existing_places = list(
        (
            await session.execute(
                select(GeofenceZone).where(GeofenceZone.tenant_id == circle.tenant_id)
            )
        ).scalars()
    )
    if max_places != -1 and len(existing_places) >= max_places:
        raise HTTPException(
            status_code=403,
            detail=(
                f"The {plan['title']} plan includes {max_places} saved Place. "
                "Upgrade to Family Circle ($4.99/mo) for unlimited Places geofencing."
            ),
        )

    name = body.name.strip()
    if any(p.name.lower() == name.lower() for p in existing_places):
        raise HTTPException(status_code=409, detail=f"Place '{name}' already exists")

    sev = body.severity.strip().upper()
    if sev not in {"INFO", "WARNING", "HIGH", "CRITICAL"}:
        sev = "INFO"

    zone = GeofenceZone(
        tenant_id=circle.tenant_id,
        name=name,
        lat=body.lat,
        lon=body.lon,
        radius_m=body.radius_m,
        alert_on_enter=body.alert_on_enter,
        alert_on_exit=body.alert_on_exit,
        max_speed_mph=body.max_speed_mph,
        severity=sev,
        enabled=True,
    )
    session.add(zone)
    await remote_repo.append_audit(
        session,
        tenant_id=circle.tenant_id,
        actor=caller.email,
        action="circle.place_created",
        target_type="geofence",
        target_id=name,
        details={
            "circle_id": circle.id,
            "lat": body.lat,
            "lon": body.lon,
            "radius_m": body.radius_m,
            "max_speed_mph": body.max_speed_mph,
        },
    )
    await session.commit()

    return {
        "id": zone.id,
        "name": zone.name,
        "lat": zone.lat,
        "lon": zone.lon,
        "radius_m": zone.radius_m,
        "alert_on_enter": zone.alert_on_enter,
        "alert_on_exit": zone.alert_on_exit,
        "max_speed_mph": zone.max_speed_mph,
        "severity": zone.severity,
        "enabled": zone.enabled,
    }


@router.patch("/circles/{circle_id}/places/{place_id}")
async def update_circle_place(
    circle_id: str,
    place_id: str,
    body: CirclePlaceUpdateRequest,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    caller = await _resolve_caller(session, principal)
    circle, member = await _get_circle_and_membership(session, circle_id, caller)
    if member.role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Only the circle organizer can manage Places")

    zone = (
        await session.execute(
            select(GeofenceZone).where(
                GeofenceZone.id == place_id, GeofenceZone.tenant_id == circle.tenant_id
            )
        )
    ).scalar_one_or_none()
    if zone is None:
        raise HTTPException(status_code=404, detail="Place not found")

    if body.name is not None:
        zone.name = body.name.strip()
    if body.radius_m is not None:
        zone.radius_m = body.radius_m
    if body.alert_on_enter is not None:
        zone.alert_on_enter = body.alert_on_enter
    if body.alert_on_exit is not None:
        zone.alert_on_exit = body.alert_on_exit
    if body.clear_max_speed:
        zone.max_speed_mph = None
    elif body.max_speed_mph is not None:
        zone.max_speed_mph = body.max_speed_mph
    if body.enabled is not None:
        zone.enabled = body.enabled

    await session.commit()
    return {
        "id": zone.id,
        "name": zone.name,
        "lat": zone.lat,
        "lon": zone.lon,
        "radius_m": zone.radius_m,
        "alert_on_enter": zone.alert_on_enter,
        "alert_on_exit": zone.alert_on_exit,
        "max_speed_mph": zone.max_speed_mph,
        "severity": zone.severity,
        "enabled": zone.enabled,
    }


@router.delete("/circles/{circle_id}/places/{place_id}")
async def delete_circle_place(
    circle_id: str,
    place_id: str,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    caller = await _resolve_caller(session, principal)
    circle, member = await _get_circle_and_membership(session, circle_id, caller)
    if member.role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Only the circle organizer can manage Places")

    zone = (
        await session.execute(
            select(GeofenceZone).where(
                GeofenceZone.id == place_id, GeofenceZone.tenant_id == circle.tenant_id
            )
        )
    ).scalar_one_or_none()
    if zone is None:
        raise HTTPException(status_code=404, detail="Place not found")

    await session.delete(zone)
    await session.commit()
    return {"deleted": place_id}


@router.get("/circles/{circle_id}/members/{member_id}/history")
async def get_circle_member_history(
    circle_id: str,
    member_id: str,
    hours: int = Query(default=24, ge=1, le=720),
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    """Return GPS breadcrumb trail for a circle member, honoring sharing privacy & plan retention."""
    settings = get_settings()
    caller = await _resolve_caller(session, principal)
    circle, _viewer = await _get_circle_and_membership(session, circle_id, caller)

    target = await session.get(CircleMember, member_id)
    if target is None or target.circle_id != circle.id:
        raise HTTPException(status_code=404, detail="Circle member not found")

    plan = await _effective_circle_plan(session, circle, settings)
    max_hours = int(plan["history_hours"])
    effective_hours = min(hours, max_hours)

    if not target.sharing_enabled or not target.node_id:
        return {
            "member_id": target.id,
            "display_name": target.display_name,
            "hours": effective_hours,
            "max_hours": max_hours,
            "points": [],
            "total": 0,
            "sharing_enabled": target.sharing_enabled,
        }

    node = await session.get(Node, target.node_id)
    if node is None:
        return {
            "member_id": target.id,
            "display_name": target.display_name,
            "hours": effective_hours,
            "max_hours": max_hours,
            "points": [],
            "total": 0,
            "sharing_enabled": target.sharing_enabled,
        }

    labels = node.labels if isinstance(node.labels, dict) else {}
    raw_hist = labels.get("location_history")
    history = list(raw_hist) if isinstance(raw_hist, list) else []

    cutoff = datetime.now(timezone.utc) - timedelta(hours=effective_hours)
    points: list[dict[str, Any]] = []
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
        "member_id": target.id,
        "node_id": node.node_id,
        "display_name": target.display_name,
        "hours": effective_hours,
        "max_hours": max_hours,
        "points": points,
        "total": len(points),
        "current_location": node.last_location,
        "sharing_enabled": target.sharing_enabled,
    }


# -- 1-Payer Circle Billing Checkout -----------------------------------------


@router.post("/circles/billing/checkout")
async def create_circle_checkout(
    body: CircleCheckoutRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
    stripe: StripeGateway = Depends(get_stripe_gateway),
) -> dict:
    """Start 1-payer Stripe Checkout for Family Circle ($4.99/mo | $49/yr) or Extended Circle ($8.99/mo | $89/yr)."""
    settings = get_settings()
    caller = await _resolve_caller(session, principal)
    tenant = await session.get(Tenant, caller.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Workspace not found")

    if not settings.stripe_secret_key:
        raise HTTPException(
            status_code=503,
            detail="Stripe billing is not yet configured on this Hub.",
        )

    matched = _find_stripe_plan_for_tier(settings, body.plan)
    if matched is None:
        raise HTTPException(
            status_code=404,
            detail=(
                f"Stripe pricing for '{body.plan}' is not configured yet. "
                "Set STRIPE_FAMILY_CIRCLE_* / STRIPE_EXTENDED_CIRCLE_* or STRIPE_PRODUCT_PLANS_JSON."
            ),
        )
    product_id, plan_cfg = matched
    interval = (body.interval or "month").strip().lower()
    if interval in {"year", "yearly", "annual"}:
        price_id = str(plan_cfg.get("annual_price_id") or "")
        billing_interval = "year"
        if not price_id:
            raise HTTPException(status_code=404, detail="Annual Stripe price is not configured for this Circle plan")
    else:
        price_id = str(plan_cfg.get("price_id") or "")
        billing_interval = "month"
        if not price_id:
            raise HTTPException(status_code=404, detail="Monthly Stripe price is not configured for this Circle plan")

    base_redirect = (
        (body.return_url.strip() if body.return_url and body.return_url.startswith(("https://", "http://localhost", "http://127.0.0.1")) else "")
        or settings.circle_app_url.strip()
        or _public_base_url(request)
    ).rstrip("/")
    sep = "&" if "?" in base_redirect else "?"
    success_url = f"{base_redirect}{sep}checkout=success&plan={body.plan}"
    cancel_url = f"{base_redirect}{sep}checkout=canceled&plan={body.plan}"

    subscription = await billing_repo.get_subscription_for_tenant(session, tenant.id)
    trial_days = max(0, int(settings.stripe_trial_days or 0)) if subscription is None else 0
    idem = (idempotency_key or str(uuid.uuid4())).strip()

    try:
        stripe_session = await stripe.create_checkout_session(
            price_id=price_id,
            tenant_id=tenant.id,
            tenant_slug=tenant.slug,
            customer_name=tenant.name,
            customer_email=caller.email,
            stripe_customer_id=(subscription.stripe_customer_id if subscription else None),
            success_url=success_url,
            cancel_url=cancel_url,
            idempotency_key=idem,
            allow_promotion_codes=bool(settings.stripe_allow_promotion_codes),
            trial_period_days=trial_days,
        )
    except StripeAPIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    url = stripe_session.get("url")
    if not isinstance(url, str) or not url.startswith("https://checkout.stripe.com/"):
        raise HTTPException(status_code=502, detail="Stripe returned an invalid Checkout URL")

    return {
        "url": url,
        "plan": body.plan,
        "product_id": product_id,
        "interval": billing_interval,
        "trial_days": trial_days,
    }
