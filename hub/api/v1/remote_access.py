"""Multi-tenant MeshCentral Remote Access & Web Terminal API + Add-on billing."""
from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from hub.api.v1.billing import get_stripe_gateway
from hub.billing.gateway import StripeAPIError, StripeGateway
from hub.config import Settings, get_settings
from hub.db.session import get_session
from hub.deps import (
    Principal,
    authenticate,
    get_tenant_id,
    get_tenant_license_manager,
    is_platform_admin,
    require_admin,
    require_owner,
)
from hub.license_manager import LicenseManager
from hub.models import Tenant, TenantSettings
from hub.repositories import billing as billing_repo
from hub.repositories import nodes as nodes_repo
from hub.repositories import remote as remote_repo
from hub.services.meshcentral import (
    MeshCentralError,
    build_console_url,
    build_install_commands,
    build_session_url,
    ensure_tenant_mesh,
    get_or_create_tenant_settings,
    is_meshcentral_configured,
    list_tenant_nodes,
    normalize_mesh_node_suffix,
)

router = APIRouter()

ADDON_MONTHLY_USD = 15.0
ADDON_YEARLY_USD = 150.0


class RemoteAccessAddonCheckoutRequest(BaseModel):
    interval: Literal["month", "year"] = "month"


class RemoteSessionRequest(BaseModel):
    mode: Literal["desktop", "terminal", "files"] = "desktop"


class LinkMeshNodeRequest(BaseModel):
    mesh_node_id: str = Field(min_length=8, max_length=160)


async def _resolve_entitlement(
    session: AsyncSession,
    tenant_id: str,
    lm: LicenseManager,
    principal: Principal,
) -> tuple[bool, str, TenantSettings | None]:
    """Return (entitled, source, tenant_settings).

    Included automatically for Enterprise (or any license carrying `remote_access`),
    active Remote Access Stripe add-on subscribers, or platform admins.
    """
    ts = await session.get(TenantSettings, tenant_id)
    if lm.has_feature("remote_access"):
        return True, "enterprise", ts
    if ts is not None and ts.remote_access_enabled:
        return True, "addon", ts
    if await is_platform_admin(principal, session):
        return True, "platform_admin", ts
    return False, "none", ts


async def _require_remote_access_entitlement(
    session: AsyncSession,
    tenant_id: str,
    lm: LicenseManager,
    principal: Principal,
) -> tuple[str, TenantSettings | None]:
    entitled, source, ts = await _resolve_entitlement(session, tenant_id, lm, principal)
    if not entitled:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=(
                "Remote Control & Web Terminal requires Enterprise or the "
                "Remote Access Add-on ($15/mo)."
            ),
        )
    return source, ts


def _stripe_addon_available(settings: Settings) -> bool:
    return bool(
        settings.stripe_secret_key
        and settings.stripe_remote_access_product_id
        and settings.stripe_remote_access_monthly_price_id
    )


@router.get("/remote-access/status")
async def remote_access_status(
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(authenticate),
    lm: LicenseManager = Depends(get_tenant_license_manager),
) -> dict:
    """Return MeshCentral availability, tenant isolation state, and add-on pricing."""
    settings = get_settings()
    entitled, source, ts = await _resolve_entitlement(session, tenant_id, lm, principal)
    configured = is_meshcentral_configured(settings)
    provisioned = bool(ts and ts.mesh_group_id and ts.mesh_group_hex and ts.mesh_username)
    install_commands = (
        build_install_commands(ts.mesh_group_hex, settings)
        if (configured and entitled and provisioned and ts and ts.mesh_group_hex)
        else None
    )
    return {
        "configured": configured,
        "entitled": entitled,
        "source": source,
        "server_url": settings.meshcentral_public_url.strip().rstrip("/") if configured else "",
        "tenant_mesh_provisioned": provisioned,
        "mesh_group_id": ts.mesh_group_id if (entitled and ts) else None,
        "mesh_username": ts.mesh_username if (entitled and ts) else None,
        "install_commands": install_commands,
        "addon": {
            "name": "Remote Control & Web Terminal",
            "included_in": ["enterprise", "dedicated"],
            "monthly_usd": ADDON_MONTHLY_USD,
            "yearly_usd": ADDON_YEARLY_USD,
            "monthly_label": "$15/mo",
            "yearly_label": "$150/yr",
            "annual_available": bool(settings.stripe_remote_access_yearly_price_id),
            "stripe_available": _stripe_addon_available(settings),
            "trial_days": max(0, int(settings.stripe_trial_days or 0)),
        },
    }


@router.post("/remote-access/addon/checkout")
async def create_remote_access_addon_checkout(
    body: RemoteAccessAddonCheckoutRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(require_owner),
    lm: LicenseManager = Depends(get_tenant_license_manager),
    stripe: StripeGateway = Depends(get_stripe_gateway),
) -> dict:
    """Start Stripe Checkout for the $15/mo ($150/yr) Remote Access & Terminal Add-on."""
    settings = get_settings()
    entitled, source, _ = await _resolve_entitlement(session, tenant_id, lm, principal)
    if entitled and source in {"enterprise", "addon"}:
        return {"already_active": True, "source": source, "url": None}

    if not _stripe_addon_available(settings):
        raise HTTPException(
            status_code=503,
            detail="Remote Access Add-on Stripe billing is not configured on this Hub.",
        )

    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Tenant not found")

    if body.interval == "year":
        price_id = settings.stripe_remote_access_yearly_price_id.strip()
        if not price_id:
            raise HTTPException(status_code=404, detail="Annual pricing is not configured for Remote Access Add-on")
    else:
        price_id = settings.stripe_remote_access_monthly_price_id.strip()

    base = (settings.cloud_primary_url or str(request.base_url)).rstrip("/")
    success_url = f"{base}/portal?addon=remote_access&checkout=success"
    cancel_url = f"{base}/portal?addon=remote_access&checkout=canceled"

    existing_sub = await billing_repo.get_subscription_for_tenant(session, tenant.id)
    trial_days = max(0, int(settings.stripe_trial_days or 0))
    idem = (idempotency_key or str(uuid.uuid4())).strip()

    try:
        checkout = await stripe.create_checkout_session(
            price_id=price_id,
            tenant_id=tenant.id,
            tenant_slug=tenant.slug,
            customer_name=tenant.name,
            customer_email=existing_sub.customer_email if existing_sub else None,
            stripe_customer_id=existing_sub.stripe_customer_id if existing_sub else None,
            success_url=success_url,
            cancel_url=cancel_url,
            idempotency_key=idem,
            allow_promotion_codes=bool(settings.stripe_allow_promotion_codes),
            trial_period_days=trial_days,
        )
    except StripeAPIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    url = checkout.get("url")
    if not isinstance(url, str) or not url.startswith("https://checkout.stripe.com/"):
        raise HTTPException(status_code=502, detail="Stripe returned an invalid Checkout URL")

    return {
        "url": url,
        "interval": body.interval,
        "product_id": settings.stripe_remote_access_product_id,
        "trial_days": trial_days,
    }


@router.post("/remote-access/provision")
async def provision_tenant_remote_access(
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(require_admin),
    lm: LicenseManager = Depends(get_tenant_license_manager),
) -> dict:
    """Provision this tenant's isolated MeshCentral device group + scoped user."""
    settings = get_settings()
    await _require_remote_access_entitlement(session, tenant_id, lm, principal)
    if not is_meshcentral_configured(settings):
        raise HTTPException(status_code=503, detail="MeshCentral server is not configured on this Hub.")

    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Tenant not found")

    try:
        ts = await ensure_tenant_mesh(session, tenant, settings)
    except MeshCentralError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="remote_access.tenant_provisioned",
        target_type="tenant",
        target_id=tenant_id,
        details={"mesh_group_id": ts.mesh_group_id, "mesh_username": ts.mesh_username},
    )
    await session.commit()
    return {
        "ok": True,
        "mesh_group_id": ts.mesh_group_id,
        "mesh_group_hex": ts.mesh_group_hex,
        "mesh_username": ts.mesh_username,
        "install_commands": build_install_commands(ts.mesh_group_hex or "", settings),
    }


@router.get("/remote-access/nodes")
async def list_and_sync_mesh_nodes(
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(authenticate),
    lm: LicenseManager = Depends(get_tenant_license_manager),
) -> dict:
    """List MeshCentral devices strictly inside this tenant's isolated group & auto-match hostnames."""
    settings = get_settings()
    await _require_remote_access_entitlement(session, tenant_id, lm, principal)
    if not is_meshcentral_configured(settings):
        raise HTTPException(status_code=503, detail="MeshCentral server is not configured on this Hub.")

    ts = await session.get(TenantSettings, tenant_id)
    if ts is None or not ts.mesh_group_id:
        return {"mesh_nodes": [], "matched_count": 0}

    try:
        mesh_nodes = await list_tenant_nodes(ts.mesh_group_id, settings)
    except MeshCentralError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    # Auto-link unlinked OpenMeerkat nodes in THIS tenant by exact hostname match
    tenant_nodes = await nodes_repo.list_for_tenant(session, tenant_id)
    by_host = {
        (n.hostname or "").strip().lower(): n
        for n in tenant_nodes
        if (n.hostname or "").strip()
    }
    by_id = {n.node_id.strip().lower(): n for n in tenant_nodes}
    matched = 0
    for mn in mesh_nodes:
        key = mn["name"].strip().lower()
        target = by_host.get(key) or by_id.get(key)
        if target is None:
            continue
        labels = dict(target.labels or {})
        if labels.get("mesh_node_id") != mn["mesh_node_id"]:
            labels["mesh_node_id"] = mn["mesh_node_id"]
            target.labels = labels
            matched += 1
    if matched:
        await session.commit()

    return {"mesh_nodes": mesh_nodes, "matched_count": matched}


@router.post("/remote-access/nodes/{node_id}/install", status_code=status.HTTP_202_ACCEPTED)
async def install_meshagent_on_node(
    node_id: str,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(require_admin),
    lm: LicenseManager = Depends(get_tenant_license_manager),
) -> dict:
    """Dispatch `meshagent_install` over the OpenMeerkat Edge Agent to pair this device into the tenant's isolated Mesh."""
    settings = get_settings()
    await _require_remote_access_entitlement(session, tenant_id, lm, principal)
    if not is_meshcentral_configured(settings):
        raise HTTPException(status_code=503, detail="MeshCentral server is not configured on this Hub.")
    if not settings.remote_commands_enabled:
        raise HTTPException(status_code=503, detail="Remote commands are disabled on this Hub.")

    node = await nodes_repo.get_for_tenant(session, tenant_id, node_id)
    if node is None:
        raise HTTPException(status_code=404, detail="Node not found")

    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Tenant not found")

    try:
        ts = await ensure_tenant_mesh(session, tenant, settings)
    except MeshCentralError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    server_url = settings.meshcentral_public_url.strip().rstrip("/")
    row = await remote_repo.create(
        session,
        tenant_id=tenant_id,
        node_id=node_id,
        action="meshagent_install",
        payload={"server_url": server_url, "mesh_id_hex": ts.mesh_group_hex or ""},
        requested_by=principal.label,
        destructive=False,
        approval_required=False,
    )
    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="remote_access.agent_install_requested",
        target_type="node",
        target_id=node_id,
        details={"command_id": row.id, "mesh_group_id": ts.mesh_group_id},
    )
    await session.commit()
    return {
        "command_id": row.id,
        "status": row.status,
        "mesh_group_id": ts.mesh_group_id,
        "install_commands": build_install_commands(ts.mesh_group_hex or "", settings),
    }


@router.post("/remote-access/nodes/{node_id}/uninstall", status_code=status.HTTP_202_ACCEPTED)
async def uninstall_meshagent_on_node(
    node_id: str,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(require_admin),
    lm: LicenseManager = Depends(get_tenant_license_manager),
) -> dict:
    """Dispatch `meshagent_uninstall` to cleanly remove MeshAgent from a device."""
    settings = get_settings()
    await _require_remote_access_entitlement(session, tenant_id, lm, principal)
    node = await nodes_repo.get_for_tenant(session, tenant_id, node_id)
    if node is None:
        raise HTTPException(status_code=404, detail="Node not found")

    row = await remote_repo.create(
        session,
        tenant_id=tenant_id,
        node_id=node_id,
        action="meshagent_uninstall",
        payload={},
        requested_by=principal.label,
        destructive=True,
        approval_required=settings.remote_command_two_person_approval,
    )
    labels = dict(node.labels or {})
    labels.pop("mesh_node_id", None)
    node.labels = labels
    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="remote_access.agent_uninstall_requested",
        target_type="node",
        target_id=node_id,
        details={"command_id": row.id},
    )
    await session.commit()
    return {"command_id": row.id, "status": row.status, "approval_required": row.approval_required}


@router.post("/remote-access/nodes/{node_id}/link")
async def link_mesh_node(
    node_id: str,
    body: LinkMeshNodeRequest,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(require_admin),
    lm: LicenseManager = Depends(get_tenant_license_manager),
) -> dict:
    """Link an OpenMeerkat node to a MeshCentral device verified to belong to THIS tenant's Mesh group."""
    settings = get_settings()
    await _require_remote_access_entitlement(session, tenant_id, lm, principal)
    node = await nodes_repo.get_for_tenant(session, tenant_id, node_id)
    if node is None:
        raise HTTPException(status_code=404, detail="Node not found")

    ts = await session.get(TenantSettings, tenant_id)
    if ts is None or not ts.mesh_group_id:
        raise HTTPException(status_code=400, detail="Provision Remote Access for this workspace first.")

    try:
        want_suffix = normalize_mesh_node_suffix(body.mesh_node_id)
        tenant_mesh_nodes = await list_tenant_nodes(ts.mesh_group_id, settings)
    except MeshCentralError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    matched = next(
        (m for m in tenant_mesh_nodes if m["node_suffix"] == want_suffix or m["mesh_node_id"] == body.mesh_node_id.strip()),
        None,
    )
    if matched is None:
        raise HTTPException(
            status_code=404,
            detail="MeshCentral device not found inside this tenant's isolated device group.",
        )

    labels = dict(node.labels or {})
    labels["mesh_node_id"] = matched["mesh_node_id"]
    node.labels = labels
    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="remote_access.node_linked",
        target_type="node",
        target_id=node_id,
        details={"mesh_node_id": matched["mesh_node_id"]},
    )
    await session.commit()
    return {"ok": True, "node_id": node_id, "mesh_node_id": matched["mesh_node_id"]}


@router.post("/remote-access/nodes/{node_id}/session")
async def create_remote_session(
    node_id: str,
    body: RemoteSessionRequest,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(require_admin),
    lm: LicenseManager = Depends(get_tenant_license_manager),
) -> dict:
    """Mint a short-lived tenant-scoped MeshCentral session URL (Desktop / Terminal / Files)."""
    settings = get_settings()
    await _require_remote_access_entitlement(session, tenant_id, lm, principal)
    if not is_meshcentral_configured(settings):
        raise HTTPException(status_code=503, detail="MeshCentral server is not configured on this Hub.")

    node = await nodes_repo.get_for_tenant(session, tenant_id, node_id)
    if node is None:
        raise HTTPException(status_code=404, detail="Node not found")

    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Tenant not found")

    try:
        ts = await ensure_tenant_mesh(session, tenant, settings)
    except MeshCentralError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    labels = dict(node.labels or {})
    raw_mesh_node_id = str(labels.get("mesh_node_id") or "").strip()

    try:
        mesh_nodes = await list_tenant_nodes(ts.mesh_group_id or "", settings)
    except MeshCentralError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    matched: dict | None = None
    if raw_mesh_node_id:
        try:
            want_suffix = normalize_mesh_node_suffix(raw_mesh_node_id)
        except MeshCentralError:
            want_suffix = ""
        if want_suffix:
            matched = next(
                (
                    m
                    for m in mesh_nodes
                    if m["node_suffix"] == want_suffix
                    or m["mesh_node_id"] == raw_mesh_node_id
                ),
                None,
            )

    # If unlinked or stored mesh_node_id is stale/reinstalled, match inside THIS tenant's group by hostname/node_id
    if matched is None:
        target_keys = {
            k
            for k in (
                (node.hostname or "").strip().lower(),
                node.node_id.strip().lower(),
            )
            if k
        }
        matched = next(
            (m for m in mesh_nodes if m["name"].strip().lower() in target_keys),
            None,
        )

    if matched is None:
        detail = (
            "This device's MeshAgent ID was not found in your workspace's isolated MeshCentral group. "
            "Click 'Sync Mesh' to re-link it or re-install the Remote Agent."
            if raw_mesh_node_id
            else "MeshAgent is not paired with this device yet. Click 'Install Remote Agent' or sync Mesh devices first."
        )
        raise HTTPException(status_code=409, detail=detail)

    mesh_node_id = matched["mesh_node_id"]
    if labels.get("mesh_node_id") != mesh_node_id:
        labels["mesh_node_id"] = mesh_node_id
        node.labels = labels

    try:
        url = build_session_url(
            mesh_username=ts.mesh_username or "",
            mesh_node_id=mesh_node_id,
            mode=body.mode,
            settings=settings,
        )
        popout_url = build_session_url(
            mesh_username=ts.mesh_username or "",
            mesh_node_id=mesh_node_id,
            mode=body.mode,
            settings=settings,
            hide=5,
        )
    except MeshCentralError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="remote_access.session_started",
        target_type="node",
        target_id=node_id,
        details={
            "mode": body.mode,
            "mesh_node_id": mesh_node_id,
            "mesh_group_id": ts.mesh_group_id,
            "mesh_username": ts.mesh_username,
        },
    )
    await session.commit()
    return {
        "url": url,
        "popout_url": popout_url,
        "mode": body.mode,
        "node_id": node_id,
        "mesh_node_id": mesh_node_id,
        "mesh_group_id": ts.mesh_group_id,
        "online": bool(matched.get("online")),
    }


class ConsoleSessionRequest(BaseModel):
    compact: bool = True


@router.post("/remote-access/console-session")
async def create_remote_console_session(
    body: ConsoleSessionRequest | None = None,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(require_admin),
    lm: LicenseManager = Depends(get_tenant_license_manager),
) -> dict:
    """Mint a zero-login SSO URL for the tenant's full isolated MeshCentral console."""
    settings = get_settings()
    await _require_remote_access_entitlement(session, tenant_id, lm, principal)
    if not is_meshcentral_configured(settings):
        raise HTTPException(
            status_code=503,
            detail="MeshCentral server is not configured on this Hub.",
        )

    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Tenant not found")

    try:
        ts = await ensure_tenant_mesh(session, tenant, settings)
    except MeshCentralError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    compact = True if body is None else body.compact
    try:
        url = build_console_url(
            mesh_username=ts.mesh_username or "",
            settings=settings,
            hide=5 if compact else 0,
        )
        popout_url = build_console_url(
            mesh_username=ts.mesh_username or "",
            settings=settings,
            hide=0,
        )
    except MeshCentralError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="remote_access.console_opened",
        target_type="tenant",
        target_id=tenant_id,
        details={
            "mesh_group_id": ts.mesh_group_id,
            "mesh_username": ts.mesh_username,
            "compact": compact,
        },
    )
    await session.commit()
    return {
        "url": url,
        "popout_url": popout_url,
        "mesh_group_id": ts.mesh_group_id,
        "mesh_group_hex": ts.mesh_group_hex,
        "mesh_username": ts.mesh_username,
        "install_commands": build_install_commands(ts.mesh_group_hex or "", settings),
    }
