"""Platform Super-Admin API for cross-tenant user, account, billing & usage oversight.

Strictly gated by `require_platform_admin` (root ADMIN_TOKEN or active OWNER listed
in PLATFORM_ADMIN_EMAILS). Regular tenant owners receive 403 Forbidden.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from hub.config import get_settings
from hub.db.session import get_session
from hub.deps import Principal, require_platform_admin
from hub.license_manager import LicenseManager
from hub.models import (
    AlertEvent,
    AuditEvent,
    BillingSubscription,
    ClientGroup,
    InstalledPlugin,
    LicenseRecord,
    Node,
    StripeWebhookEvent,
    Tenant,
    UserAccount,
)
from hub.models.alert import AlertState
from hub.repositories import licenses as license_repo
from hub.repositories import remote as remote_repo

router = APIRouter()

# Monthly reference price USD per tier for quick estimated MRR calculations.
_TIER_PRICE_USD: dict[str, float] = {
    "community": 0.0,
    "free": 0.0,
    "home": 5.0,
    "power": 12.0,
    "pro": 12.0,
    "team": 29.0,
    "msp": 29.0,
    "enterprise": 99.0,
    "dedicated": 199.0,
}

_TIER_PRESETS: dict[str, dict[str, Any]] = {
    "community": {
        "tier": "community",
        "max_nodes": 3,
        "features": ["host_metrics", "docker_stats", "basic_alerts"],
    },
    "home": {
        "tier": "home",
        "max_nodes": 10,
        "features": [
            "host_metrics",
            "docker_stats",
            "basic_alerts",
            "workstation_metrics",
            "mobile_metrics",
            "live_stream",
            "device_checkin",
        ],
    },
    "power": {
        "tier": "power",
        "max_nodes": 30,
        "features": [
            "host_metrics",
            "docker_stats",
            "basic_alerts",
            "workstation_metrics",
            "mobile_metrics",
            "live_stream",
            "device_checkin",
            "vault_backup",
        ],
    },
    "team": {
        "tier": "team",
        "max_nodes": 100,
        "features": [
            "host_metrics",
            "docker_stats",
            "basic_alerts",
            "workstation_metrics",
            "mobile_metrics",
            "live_stream",
            "device_checkin",
            "multi_tenant",
            "vault_backup",
            "audit_export",
        ],
    },
    "enterprise": {
        "tier": "enterprise",
        "max_nodes": -1,
        "features": ["*"],
    },
    "dedicated": {
        "tier": "dedicated",
        "max_nodes": -1,
        "features": ["*"],
    },
}


class SetTenantTierRequest(BaseModel):
    tier: str = Field(min_length=2, max_length=32)
    duration_days: int = Field(default=365, ge=1, le=3650)
    reason: str | None = Field(default=None, max_length=240)


class SetTenantStatusRequest(BaseModel):
    is_active: bool


@router.get("/platform-admin/overview")
async def platform_admin_overview(
    session: AsyncSession = Depends(get_session),
    _: Principal = Depends(require_platform_admin),
) -> dict:
    """Return cross-tenant KPIs, workspace usage, user directory, audit feed & webhooks."""
    now = datetime.now(timezone.utc)
    cutoff_7d = now - timedelta(days=7)
    cutoff_24h = now - timedelta(hours=24)

    tenants = (
        await session.execute(select(Tenant).order_by(Tenant.created_at.desc()))
    ).scalars().all()
    users = (
        await session.execute(select(UserAccount).order_by(UserAccount.created_at.desc()))
    ).scalars().all()
    groups = (await session.execute(select(ClientGroup))).scalars().all()
    nodes = (await session.execute(select(Node))).scalars().all()
    licenses = (await session.execute(select(LicenseRecord))).scalars().all()
    subs = (await session.execute(select(BillingSubscription))).scalars().all()
    plugins = (
        await session.execute(select(InstalledPlugin).where(InstalledPlugin.enabled.is_(True)))
    ).scalars().all()
    firing_alerts = (
        await session.execute(
            select(AlertEvent).where(AlertEvent.state == AlertState.FIRING)
        )
    ).scalars().all()
    recent_audit = (
        await session.execute(
            select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(40)
        )
    ).scalars().all()
    recent_webhooks = (
        await session.execute(
            select(StripeWebhookEvent)
            .order_by(StripeWebhookEvent.received_at.desc())
            .limit(20)
        )
    ).scalars().all()

    tenant_by_id = {t.id: t for t in tenants}
    group_to_tenant = {g.id: g.tenant_id for g in groups}
    groups_per_tenant: dict[str, int] = {}
    for g in groups:
        groups_per_tenant[g.tenant_id] = groups_per_tenant.get(g.tenant_id, 0) + 1

    # Nodes aggregation per tenant & platform/class
    nodes_total_per_tenant: dict[str, int] = {}
    nodes_online_per_tenant: dict[str, int] = {}
    node_to_tenant: dict[str, str] = {}
    nodes_by_platform: dict[str, int] = {}
    nodes_by_class: dict[str, int] = {}
    online_nodes = 0
    stale_nodes = 0
    offline_nodes = 0

    for n in nodes:
        tid = group_to_tenant.get(n.group_id, "")
        node_to_tenant[n.node_id] = tid
        if tid:
            nodes_total_per_tenant[tid] = nodes_total_per_tenant.get(tid, 0) + 1
        st = str(getattr(n.status, "value", n.status) or "").upper()
        if st == "ONLINE":
            online_nodes += 1
            if tid:
                nodes_online_per_tenant[tid] = nodes_online_per_tenant.get(tid, 0) + 1
        elif st == "STALE":
            stale_nodes += 1
        else:
            offline_nodes += 1

        plat = str(n.platform or "linux").lower()
        nodes_by_platform[plat] = nodes_by_platform.get(plat, 0) + 1
        dclass = str(getattr(n.device_class, "value", n.device_class) or "server").lower()
        nodes_by_class[dclass] = nodes_by_class.get(dclass, 0) + 1

    alerts_per_tenant: dict[str, int] = {}
    for ev in firing_alerts:
        tid = node_to_tenant.get(ev.node_id, "")
        if tid:
            alerts_per_tenant[tid] = alerts_per_tenant.get(tid, 0) + 1

    plugins_per_tenant: dict[str, int] = {}
    for pl in plugins:
        plugins_per_tenant[pl.tenant_id] = plugins_per_tenant.get(pl.tenant_id, 0) + 1

    # Latest active license per tenant
    license_by_tenant: dict[str, LicenseRecord] = {}
    for rec in licenses:
        if rec.is_active:
            license_by_tenant[rec.tenant_id] = rec

    sub_by_tenant: dict[str, BillingSubscription] = {}
    for sub in subs:
        sub_by_tenant[sub.tenant_id] = sub

    users_per_tenant: dict[str, list[UserAccount]] = {}
    for u in users:
        users_per_tenant.setdefault(u.tenant_id, []).append(u)

    tier_breakdown: dict[str, int] = {}
    estimated_mrr_usd = 0.0
    active_subscriptions = 0
    trialing_subscriptions = 0

    tenant_rows: list[dict[str, Any]] = []
    for t in tenants:
        t_users = users_per_tenant.get(t.id, [])
        lic_rec = license_by_tenant.get(t.id)
        lm = LicenseManager()
        lm.load_from_record(lic_rec.raw_token if lic_rec else None, {})
        active_tier = str(lm.claims.get("tier") or (lic_rec.tier if lic_rec else "community")).lower()
        max_nodes = lm.claims.get("max_nodes", 3)

        tier_breakdown[active_tier] = tier_breakdown.get(active_tier, 0) + 1

        sub = sub_by_tenant.get(t.id)
        sub_status = str(sub.status).lower() if sub else "none"
        if sub_status == "active":
            active_subscriptions += 1
            estimated_mrr_usd += _TIER_PRICE_USD.get(active_tier, 0.0)
        elif sub_status == "trialing":
            trialing_subscriptions += 1

        last_login: datetime | None = None
        for u in t_users:
            if u.last_login_at and (last_login is None or u.last_login_at > last_login):
                last_login = u.last_login_at

        tenant_rows.append(
            {
                "id": t.id,
                "slug": t.slug,
                "name": t.name,
                "is_active": bool(t.is_active),
                "created_at": t.created_at.isoformat() if t.created_at else None,
                "owner_emails": [u.email for u in t_users if str(getattr(u.role, "value", u.role)).lower() == "owner"],
                "users_count": len(t_users),
                "last_login_at": last_login.isoformat() if last_login else None,
                "nodes_total": nodes_total_per_tenant.get(t.id, 0),
                "nodes_online": nodes_online_per_tenant.get(t.id, 0),
                "groups_count": groups_per_tenant.get(t.id, 0),
                "plugins_count": plugins_per_tenant.get(t.id, 0),
                "active_alerts": alerts_per_tenant.get(t.id, 0),
                "active_tier": active_tier,
                "max_nodes": max_nodes,
                "subscription_status": sub_status,
                "stripe_customer_id": sub.stripe_customer_id if sub else None,
                "current_period_end": (
                    sub.current_period_end.isoformat()
                    if sub and sub.current_period_end
                    else None
                ),
            }
        )

    user_rows = []
    recent_signups_7d = 0
    mfa_enabled_users = 0
    for u in users:
        if u.totp_enabled_at is not None:
            mfa_enabled_users += 1
        created = u.created_at
        if created:
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            if created >= cutoff_7d:
                recent_signups_7d += 1
        t = tenant_by_id.get(u.tenant_id)
        user_rows.append(
            {
                "id": u.id,
                "email": u.email,
                "display_name": u.display_name,
                "role": str(getattr(u.role, "value", u.role)),
                "totp_enabled": u.totp_enabled_at is not None,
                "email_verified": u.email_verified_at is not None,
                "is_active": bool(u.is_active),
                "tenant_id": u.tenant_id,
                "tenant_slug": t.slug if t else "",
                "tenant_name": t.name if t else "",
                "created_at": u.created_at.isoformat() if u.created_at else None,
                "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
            }
        )

    webhook_failures_24h = 0
    webhook_rows = []
    for wh in recent_webhooks:
        rec_at = wh.received_at
        if rec_at and rec_at.tzinfo is None:
            rec_at = rec_at.replace(tzinfo=timezone.utc)
        if wh.status == "FAILED" and rec_at and rec_at >= cutoff_24h:
            webhook_failures_24h += 1
        webhook_rows.append(
            {
                "event_id": wh.event_id,
                "event_type": wh.event_type,
                "status": wh.status,
                "livemode": bool(wh.livemode),
                "error": wh.error,
                "received_at": wh.received_at.isoformat() if wh.received_at else None,
                "processed_at": wh.processed_at.isoformat() if wh.processed_at else None,
            }
        )

    audit_rows = []
    for a in recent_audit:
        t = tenant_by_id.get(a.tenant_id)
        audit_rows.append(
            {
                "id": a.id,
                "tenant_slug": t.slug if t else a.tenant_id,
                "actor": a.actor,
                "action": a.action,
                "target_type": a.target_type,
                "target_id": a.target_id,
                "details": a.details or {},
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
        )

    settings = get_settings()
    stripe_mode = (
        "live"
        if settings.stripe_secret_key.startswith("sk_live_")
        else "test"
        if settings.stripe_secret_key.startswith("sk_test_")
        else "unconfigured"
    )

    return {
        "generated_at": now.isoformat(),
        "kpis": {
            "total_tenants": len(tenants),
            "active_tenants": sum(1 for t in tenants if t.is_active),
            "total_users": len(users),
            "mfa_enabled_users": mfa_enabled_users,
            "recent_signups_7d": recent_signups_7d,
            "total_nodes": len(nodes),
            "online_nodes": online_nodes,
            "stale_nodes": stale_nodes,
            "offline_nodes": offline_nodes,
            "active_subscriptions": active_subscriptions,
            "trialing_subscriptions": trialing_subscriptions,
            "estimated_mrr_usd": round(estimated_mrr_usd, 2),
            "installed_plugins_count": len(plugins),
            "active_alerts_count": len(firing_alerts),
            "webhook_failures_24h": webhook_failures_24h,
            "stripe_mode": stripe_mode,
        },
        "tier_breakdown": tier_breakdown,
        "nodes_by_platform": nodes_by_platform,
        "nodes_by_class": nodes_by_class,
        "tenants": tenant_rows,
        "users": user_rows,
        "recent_audit": audit_rows,
        "recent_webhooks": webhook_rows,
    }


@router.post("/platform-admin/tenants/{tenant_id}/tier")
async def set_tenant_tier(
    tenant_id: str,
    body: SetTenantTierRequest,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(require_platform_admin),
) -> dict:
    """Grant or change a tenant's active license tier (e.g. comp a friend to Enterprise)."""
    tier_key = body.tier.strip().lower()
    preset = _TIER_PRESETS.get(tier_key)
    if preset is None:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported tier '{body.tier}'. Choose from: {sorted(_TIER_PRESETS)}",
        )
    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Tenant not found")

    settings = get_settings()
    if tier_key == "community":
        # Deactivate existing paid/comped licenses so tenant reverts cleanly to Community
        rows = (
            await session.execute(
                select(LicenseRecord).where(
                    LicenseRecord.tenant_id == tenant.id,
                    LicenseRecord.is_active.is_(True),
                )
            )
        ).scalars().all()
        for rec in rows:
            rec.is_active = False
    else:
        expires_at = datetime.now(timezone.utc) + timedelta(days=body.duration_days)
        if settings.license_signing_private_key:
            from hub.billing.issuer import issue_license

            token, claims = issue_license(
                settings.license_signing_private_key,
                subject=tenant.id,
                customer_name=tenant.name,
                plan=preset,
                expires_at=expires_at,
                expected_public_key_b64=settings.ed25519_public_key,
            )
            await license_repo.set_active(
                session, tenant.id, raw_token=token, claims=claims
            )
        else:
            claims = {
                "sub": tenant.id,
                "customer": tenant.name,
                "tier": preset["tier"],
                "max_nodes": preset["max_nodes"],
                "features": preset["features"],
                "exp": int(expires_at.timestamp()),
            }
            await license_repo.set_active(
                session,
                tenant.id,
                raw_token=f"comp:{tier_key}:{tenant.id}",
                claims=claims,
            )

    await remote_repo.append_audit(
        session,
        tenant_id=tenant.id,
        actor=principal.label,
        action="platform_admin.set_tier",
        target_type="tenant",
        target_id=tenant.id,
        details={
            "tier": tier_key,
            "duration_days": body.duration_days,
            "reason": body.reason or "Platform admin grant",
        },
    )
    await session.commit()
    return {
        "ok": True,
        "tenant_id": tenant.id,
        "slug": tenant.slug,
        "active_tier": tier_key,
        "max_nodes": preset["max_nodes"],
    }


@router.patch("/platform-admin/tenants/{tenant_id}/status")
async def set_tenant_status(
    tenant_id: str,
    body: SetTenantStatusRequest,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(require_platform_admin),
) -> dict:
    """Suspend or reactivate a customer workspace."""
    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Tenant not found")
    if tenant.id == principal.tenant_id and not body.is_active:
        raise HTTPException(
            status_code=400,
            detail="Cannot suspend your own platform admin workspace.",
        )

    tenant.is_active = body.is_active
    await remote_repo.append_audit(
        session,
        tenant_id=tenant.id,
        actor=principal.label,
        action="platform_admin.set_status",
        target_type="tenant",
        target_id=tenant.id,
        details={"is_active": body.is_active},
    )
    await session.commit()
    return {
        "ok": True,
        "tenant_id": tenant.id,
        "slug": tenant.slug,
        "is_active": bool(tenant.is_active),
    }


class SetRemoteAccessRequest(BaseModel):
    enabled: bool
    reason: str | None = Field(default=None, max_length=255)


@router.post("/platform-admin/tenants/{tenant_id}/remote-access")
async def set_tenant_remote_access(
    tenant_id: str,
    body: SetRemoteAccessRequest,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(require_platform_admin),
) -> dict:
    """Grant or revoke the MeshCentral Remote Access add-on for a tenant."""
    from hub.services.meshcentral import get_or_create_tenant_settings

    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Tenant not found")

    ts = await get_or_create_tenant_settings(session, tenant.id)
    ts.remote_access_enabled = bool(body.enabled)
    await remote_repo.append_audit(
        session,
        tenant_id=tenant.id,
        actor=principal.label,
        action="platform_admin.set_remote_access",
        target_type="tenant",
        target_id=tenant.id,
        details={
            "enabled": ts.remote_access_enabled,
            "reason": body.reason or "Platform admin override",
        },
    )
    await session.commit()
    return {
        "ok": True,
        "tenant_id": tenant.id,
        "slug": tenant.slug,
        "remote_access_enabled": ts.remote_access_enabled,
    }
