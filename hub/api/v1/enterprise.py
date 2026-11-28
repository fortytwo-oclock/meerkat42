"""Push device registration and Enterprise API routes (Geofencing, OIDC SSO, SIEM Audit Export)."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hub.config import get_settings
from hub.db.session import get_session
from hub.deps import (
    Principal,
    authenticate,
    authenticate_presented,
    get_license_manager,
    get_tenant_id,
    get_tenant_license_manager,
    require_admin,
    require_owner,
)
from hub.ee import require_enterprise_feature
from hub.ee.audit_export import fetch_audit_events, render_ndjson
from hub.ee.oidc import (
    OidcError,
    build_authorization_request,
    exchange_code_and_verify,
    public_sso_config,
)
from hub.license_manager import LicenseManager
from hub.models import GeofenceZone, PushDevice, Tenant
from hub.repositories import remote as remote_repo
from hub.repositories import tenant_settings as ts_repo
from hub.repositories import tokens as tokens_repo
from hub.tenant_routing import extract_subdomain_slug

router = APIRouter()

_PUSH_PLATFORMS = {"ios", "android", "macos", "windows"}
_SEVERITIES = {"INFO", "WARNING", "HIGH", "CRITICAL"}
_HOSTNAME_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)


class PushDeviceRegister(BaseModel):
    platform: str = Field(..., min_length=2, max_length=32)
    device_token: str = Field(..., min_length=8, max_length=512)
    device_name: str = Field(default="Meerkat42 App", max_length=200)


class GeofenceCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    radius_m: float = Field(default=250.0, gt=5.0, le=500_000.0)
    alert_on_exit: bool = True
    alert_on_enter: bool = False
    severity: str = "WARNING"


# -- Mobile / Desktop Push Notification Devices (Community & Enterprise) ------


@router.post("/push/devices")
async def register_push_device(
    req: PushDeviceRegister,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(authenticate),
) -> dict:
    platform = req.platform.strip().lower()
    if platform not in _PUSH_PLATFORMS:
        raise HTTPException(
            status_code=400,
            detail=f"platform must be one of {sorted(_PUSH_PLATFORMS)}",
        )
    token = req.device_token.strip()
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    now = datetime.now(timezone.utc)

    existing = (
        await session.execute(
            select(PushDevice).where(
                PushDevice.tenant_id == tenant_id,
                PushDevice.token_hash == digest,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        existing.device_name = req.device_name.strip() or existing.device_name
        existing.platform = platform
        existing.principal_label = principal.label
        existing.enabled = True
        existing.last_seen_at = now
        device = existing
    else:
        device = PushDevice(
            tenant_id=tenant_id,
            principal_label=principal.label,
            platform=platform,
            device_name=req.device_name.strip() or "Meerkat42 App",
            token_hash=digest,
            device_token=token,
            enabled=True,
            last_seen_at=now,
        )
        session.add(device)
    await session.flush()
    await session.commit()
    return {
        "id": device.id,
        "platform": device.platform,
        "device_name": device.device_name,
        "principal": device.principal_label,
        "enabled": device.enabled,
    }


@router.get("/push/devices")
async def list_push_devices(
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(authenticate),
) -> dict:
    from hub.models.auth import Role

    stmt = select(PushDevice).where(PushDevice.tenant_id == tenant_id)
    if not principal.can(Role.ADMIN):
        stmt = stmt.where(PushDevice.principal_label == principal.label)
    rows = await session.execute(stmt.order_by(PushDevice.last_seen_at.desc()))
    devices = [
        {
            "id": d.id,
            "platform": d.platform,
            "device_name": d.device_name,
            "principal": d.principal_label,
            "enabled": d.enabled,
            "last_seen_at": d.last_seen_at,
        }
        for d in rows.scalars()
    ]
    return {"devices": devices, "total": len(devices)}


@router.delete("/push/devices/{device_id}")
async def delete_push_device(
    device_id: str,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(authenticate),
) -> dict:
    from hub.models.auth import Role

    device = (
        await session.execute(
            select(PushDevice).where(
                PushDevice.id == device_id, PushDevice.tenant_id == tenant_id
            )
        )
    ).scalar_one_or_none()
    if device is None:
        raise HTTPException(status_code=404, detail="Push device not found")
    if not principal.can(Role.ADMIN) and device.principal_label != principal.label:
        raise HTTPException(status_code=403, detail="Cannot remove another principal's push device")
    await session.delete(device)
    await session.commit()
    return {"deleted": device_id}


# -- Enterprise Geofencing Zones (`geofencing` license feature) ---------------


@router.get("/geofences")
async def list_geofences(
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    lm: LicenseManager = Depends(get_tenant_license_manager),
    _: Principal = Depends(authenticate),
) -> dict:
    require_enterprise_feature(lm, "geofencing")
    rows = await session.execute(
        select(GeofenceZone)
        .where(GeofenceZone.tenant_id == tenant_id)
        .order_by(GeofenceZone.name)
    )
    zones = [
        {
            "id": z.id,
            "name": z.name,
            "lat": z.lat,
            "lon": z.lon,
            "radius_m": z.radius_m,
            "alert_on_exit": z.alert_on_exit,
            "alert_on_enter": z.alert_on_enter,
            "severity": z.severity,
            "enabled": z.enabled,
        }
        for z in rows.scalars()
    ]
    return {"geofences": zones, "total": len(zones)}


@router.post("/geofences")
async def create_geofence(
    req: GeofenceCreate,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    lm: LicenseManager = Depends(get_tenant_license_manager),
    principal: Principal = Depends(require_admin),
) -> dict:
    require_enterprise_feature(lm, "geofencing")
    sev = req.severity.strip().upper()
    if sev not in _SEVERITIES:
        raise HTTPException(status_code=400, detail=f"severity must be one of {sorted(_SEVERITIES)}")
    name = req.name.strip()
    existing = (
        await session.execute(
            select(GeofenceZone).where(
                GeofenceZone.tenant_id == tenant_id, GeofenceZone.name == name
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail=f"Geofence '{name}' already exists")

    zone = GeofenceZone(
        tenant_id=tenant_id,
        name=name,
        lat=req.lat,
        lon=req.lon,
        radius_m=req.radius_m,
        alert_on_exit=req.alert_on_exit,
        alert_on_enter=req.alert_on_enter,
        severity=sev,
        enabled=True,
    )
    session.add(zone)
    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="geofence.created",
        target_type="geofence",
        target_id=name,
        details={"lat": req.lat, "lon": req.lon, "radius_m": req.radius_m},
    )
    await session.commit()
    return {
        "id": zone.id,
        "name": zone.name,
        "lat": zone.lat,
        "lon": zone.lon,
        "radius_m": zone.radius_m,
        "alert_on_exit": zone.alert_on_exit,
        "alert_on_enter": zone.alert_on_enter,
        "severity": zone.severity,
        "enabled": zone.enabled,
    }


@router.delete("/geofences/{geofence_id}")
async def delete_geofence(
    geofence_id: str,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    lm: LicenseManager = Depends(get_tenant_license_manager),
    principal: Principal = Depends(require_admin),
) -> dict:
    require_enterprise_feature(lm, "geofencing")
    zone = (
        await session.execute(
            select(GeofenceZone).where(
                GeofenceZone.id == geofence_id, GeofenceZone.tenant_id == tenant_id
            )
        )
    ).scalar_one_or_none()
    if zone is None:
        raise HTTPException(status_code=404, detail="Geofence not found")
    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="geofence.deleted",
        target_type="geofence",
        target_id=zone.name,
        details={},
    )
    await session.delete(zone)
    await session.commit()
    return {"deleted": geofence_id}


# -- Enterprise OIDC SSO (`sso_oidc` license feature) -------------------------


class OidcConfigUpdate(BaseModel):
    enabled: bool = True
    provider_name: str = Field(default="Enterprise SSO", max_length=120)
    issuer_url: str = Field(default="", max_length=500)
    client_id: str = Field(default="", max_length=255)
    client_secret: str = Field(default="", max_length=512)
    clear_secret: bool = False
    redirect_uri: str = Field(default="", max_length=500)
    scopes: str = Field(default="openid email profile", max_length=255)
    allowed_domain: str = Field(default="", max_length=255)


class OidcCallbackRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=2048)
    state: str = Field(..., min_length=8, max_length=512)


async def _resolve_optional_tenant(
    request: Request,
    session: AsyncSession,
    authorization: str | None,
    x_admin_token: str | None,
    x_tenant_slug: str | None,
) -> str:
    presented = None
    if authorization and authorization.lower().startswith("bearer "):
        presented = authorization[7:].strip()
    elif x_admin_token:
        presented = x_admin_token.strip()

    slug = (x_tenant_slug or "").strip().lower() or (
        extract_subdomain_slug(request.headers.get("host"), get_settings()) or ""
    )
    if presented:
        try:
            principal = await authenticate_presented(
                session,
                presented=presented,
                default_tenant_id=request.app.state.default_tenant_id,
                tenant_slug=slug or None,
            )
            return principal.tenant_id
        except HTTPException:
            pass
    if slug:
        row = await session.execute(select(Tenant.id).where(Tenant.slug == slug))
        found = row.scalar_one_or_none()
        if found:
            return found
    return request.app.state.default_tenant_id


def _format_sso_response(
    base_settings,
    row,
    lm: LicenseManager,
) -> dict:
    eff, source = ts_repo.resolve_oidc_settings(base_settings, row)
    base_info = public_sso_config(eff, lm)
    if source == "dashboard" and row is not None:
        base_info.update(
            {
                "source": "dashboard",
                "configured": ts_repo.has_db_oidc(row),
                "enabled": bool(lm.has_feature("sso_oidc") and row.oidc_enabled and ts_repo.has_db_oidc(row)),
                "toggle_enabled": bool(row.oidc_enabled),
                "provider_name": row.oidc_provider_name or "Enterprise SSO",
                "issuer_url": row.oidc_issuer_url or "",
                "client_id": row.oidc_client_id or "",
                "redirect_uri": row.oidc_redirect_uri or "",
                "scopes": row.oidc_scopes or base_settings.oidc_scopes,
                "allowed_domain": row.oidc_allowed_domain or "",
                "has_client_secret": bool(row.oidc_client_secret),
            }
        )
    else:
        base_info.update(
            {
                "source": source,
                "toggle_enabled": bool(base_info.get("configured")),
                "client_id": base_settings.oidc_client_id if source == "env" else "",
                "redirect_uri": base_settings.oidc_redirect_uri if source == "env" else "",
                "allowed_domain": "",
                "has_client_secret": bool(base_settings.oidc_client_secret) if source == "env" else False,
            }
        )
    return base_info


@router.get("/sso/config")
async def get_sso_config(
    request: Request,
    session: AsyncSession = Depends(get_session),
    authorization: str | None = Header(default=None),
    x_admin_token: str | None = Header(default=None),
    x_tenant_slug: str | None = Header(default=None),
) -> dict:
    tenant_id = await _resolve_optional_tenant(
        request, session, authorization, x_admin_token, x_tenant_slug
    )
    lm = await get_tenant_license_manager(session=session, tenant_id=tenant_id)
    row = await ts_repo.get_settings_row(session, tenant_id)
    return _format_sso_response(get_settings(), row, lm)


@router.put("/sso/config")
async def update_sso_config(
    req: OidcConfigUpdate,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    lm: LicenseManager = Depends(get_tenant_license_manager),
    principal: Principal = Depends(require_owner),
) -> dict:
    """Save per-tenant OIDC SSO configuration from the Dashboard UI (overrides server env vars)."""
    require_enterprise_feature(lm, "sso_oidc")

    issuer_url = req.issuer_url.strip()
    redirect_uri = req.redirect_uri.strip()
    if issuer_url and not issuer_url.startswith(("https://", "http://")):
        raise HTTPException(status_code=422, detail="issuer_url must start with https:// or http://")
    if redirect_uri and not redirect_uri.startswith(("https://", "http://")):
        raise HTTPException(status_code=422, detail="redirect_uri must start with https:// or http://")

    row = await ts_repo.get_or_create_settings_row(session, tenant_id)
    row.oidc_enabled = bool(req.enabled)
    row.oidc_provider_name = req.provider_name.strip() or "Enterprise SSO"
    row.oidc_issuer_url = issuer_url or None
    row.oidc_client_id = req.client_id.strip() or None
    if req.clear_secret:
        row.oidc_client_secret = None
    elif req.client_secret.strip():
        row.oidc_client_secret = req.client_secret.strip()
    row.oidc_redirect_uri = redirect_uri or None
    row.oidc_scopes = req.scopes.strip() or "openid email profile"
    row.oidc_allowed_domain = req.allowed_domain.strip().lower().lstrip("@") or None

    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="sso.config_updated",
        target_type="tenant_settings",
        target_id=tenant_id,
        details={
            "enabled": row.oidc_enabled,
            "provider_name": row.oidc_provider_name,
            "issuer_url": row.oidc_issuer_url,
            "has_client_secret": bool(row.oidc_client_secret),
        },
    )
    await session.commit()
    return _format_sso_response(get_settings(), row, lm)


@router.delete("/sso/config")
async def clear_sso_config(
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    lm: LicenseManager = Depends(get_tenant_license_manager),
    principal: Principal = Depends(require_owner),
) -> dict:
    """Clear Dashboard OIDC override (reverts to Hub env vars if configured)."""
    row = await ts_repo.get_settings_row(session, tenant_id)
    if row is not None:
        row.oidc_enabled = False
        row.oidc_provider_name = None
        row.oidc_issuer_url = None
        row.oidc_client_id = None
        row.oidc_client_secret = None
        row.oidc_redirect_uri = None
        row.oidc_scopes = None
        row.oidc_allowed_domain = None
        await remote_repo.append_audit(
            session,
            tenant_id=tenant_id,
            actor=principal.label,
            action="sso.config_cleared",
            target_type="tenant_settings",
            target_id=tenant_id,
            details={},
        )
        await session.commit()
    return _format_sso_response(get_settings(), row, lm)


@router.get("/sso/login-url")
async def get_sso_login_url(
    request: Request,
    session: AsyncSession = Depends(get_session),
    authorization: str | None = Header(default=None),
    x_admin_token: str | None = Header(default=None),
    x_tenant_slug: str | None = Header(default=None),
) -> dict:
    tenant_id = await _resolve_optional_tenant(
        request, session, authorization, x_admin_token, x_tenant_slug
    )
    lm = await get_tenant_license_manager(session=session, tenant_id=tenant_id)
    require_enterprise_feature(lm, "sso_oidc")
    row = await ts_repo.get_settings_row(session, tenant_id)
    eff, _ = ts_repo.resolve_oidc_settings(get_settings(), row)
    try:
        return build_authorization_request(eff)
    except (ValueError, OidcError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sso/callback")
async def sso_callback(
    req: OidcCallbackRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    authorization: str | None = Header(default=None),
    x_admin_token: str | None = Header(default=None),
    x_tenant_slug: str | None = Header(default=None),
) -> dict:
    """Complete OIDC PKCE flow: verify ID token via JWKS and issue a scoped Meerkat42 API token."""
    tenant_id = await _resolve_optional_tenant(
        request, session, authorization, x_admin_token, x_tenant_slug
    )
    lm = await get_tenant_license_manager(session=session, tenant_id=tenant_id)
    require_enterprise_feature(lm, "sso_oidc")
    row = await ts_repo.get_settings_row(session, tenant_id)
    eff, _ = ts_repo.resolve_oidc_settings(get_settings(), row)
    try:
        verified = await exchange_code_and_verify(
            eff,
            code=req.code,
            state=req.state,
        )
    except OidcError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    identity = verified["identity"]
    if row is not None and row.oidc_allowed_domain:
        allowed = row.oidc_allowed_domain.strip().lower()
        if not identity.lower().endswith(f"@{allowed}"):
            raise HTTPException(
                status_code=403,
                detail=f"SSO account '{identity}' is not in allowed domain '@{allowed}'.",
            )

    role = verified["role"]
    tok, raw = await tokens_repo.create(
        session,
        tenant_id=tenant_id,
        name=f"sso:{identity}"[:200],
        role=role,
        group_id=None,
        created_by="oidc-sso",
    )
    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=identity,
        action="sso.login",
        target_type="api_token",
        target_id=tok.id,
        details={"sub": verified["sub"], "role": role.value},
    )
    await session.commit()
    return {
        "token": raw,
        "token_id": tok.id,
        "identity": identity,
        "role": role.value,
    }


# -- Enterprise Custom Ingest Hostname (`white_label` license feature) --------


class CustomIngestUpdate(BaseModel):
    hostname: str = Field(..., min_length=4, max_length=255)


def _edge_cname_target() -> str:
    raw = get_settings().edge_ingest_url.strip()
    return raw.replace("https://", "").replace("http://", "").split("/")[0] or "ingest.openmeerkat.com"


async def _sync_custom_host_to_edge(
    hostname: str, *, tenant_slug: str, delete: bool = False
) -> bool:
    settings = get_settings()
    secret = settings.edge_admin_secret.strip()
    if not secret:
        return False
    edge_base = settings.edge_ingest_url.strip().rstrip("/")
    url = f"{edge_base}/admin/custom-hosts/{hostname}"
    headers = {"Authorization": f"Bearer {secret}"}
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            if delete:
                resp = await client.delete(url, headers=headers)
            else:
                resp = await client.put(
                    url,
                    headers=headers,
                    json={
                        "tenant": tenant_slug,
                        "origin": settings.cloud_primary_url.strip().rstrip("/"),
                    },
                )
            return resp.is_success
    except Exception:
        return False


@router.get("/custom-ingest")
async def get_custom_ingest(
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    lm: LicenseManager = Depends(get_tenant_license_manager),
    _: Principal = Depends(authenticate),
) -> dict:
    row = await ts_repo.get_settings_row(session, tenant_id)
    licensed = lm.has_feature("white_label")
    return {
        "licensed": licensed,
        "hostname": row.custom_ingest_hostname if row else None,
        "status": row.custom_ingest_status if row else None,
        "cname_target": _edge_cname_target(),
        "edge_sync_available": bool(get_settings().edge_admin_secret.strip()),
    }


@router.put("/custom-ingest")
async def update_custom_ingest(
    req: CustomIngestUpdate,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    lm: LicenseManager = Depends(get_tenant_license_manager),
    principal: Principal = Depends(require_owner),
) -> dict:
    """Register a customer's white-label ingest hostname (e.g. ingest.customer.com)."""
    require_enterprise_feature(lm, "white_label")
    hostname = req.hostname.strip().lower().rstrip(".")
    if not _HOSTNAME_RE.match(hostname) or hostname.endswith(".openmeerkat.com") or hostname == "openmeerkat.com":
        raise HTTPException(
            status_code=422,
            detail="Provide a valid custom domain hostname you control (e.g. ingest.yourdomain.com).",
        )

    tenant = await session.get(Tenant, tenant_id)
    tenant_slug = tenant.slug if tenant else "default"
    row = await ts_repo.get_or_create_settings_row(session, tenant_id)
    previous_host = row.custom_ingest_hostname

    synced = await _sync_custom_host_to_edge(hostname, tenant_slug=tenant_slug, delete=False)
    if previous_host and previous_host != hostname:
        await _sync_custom_host_to_edge(previous_host, tenant_slug=tenant_slug, delete=True)

    row.custom_ingest_hostname = hostname
    row.custom_ingest_status = "edge_routed_pending_dns" if synced else "pending_dns"

    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="custom_ingest.updated",
        target_type="tenant_settings",
        target_id=hostname,
        details={"edge_synced": synced},
    )
    await session.commit()

    return {
        "licensed": True,
        "hostname": row.custom_ingest_hostname,
        "status": row.custom_ingest_status,
        "cname_target": _edge_cname_target(),
        "edge_synced": synced,
        "edge_sync_available": bool(get_settings().edge_admin_secret.strip()),
    }


@router.delete("/custom-ingest")
async def delete_custom_ingest(
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    lm: LicenseManager = Depends(get_tenant_license_manager),
    principal: Principal = Depends(require_owner),
) -> dict:
    row = await ts_repo.get_settings_row(session, tenant_id)
    if row is not None and row.custom_ingest_hostname:
        tenant = await session.get(Tenant, tenant_id)
        tenant_slug = tenant.slug if tenant else "default"
        old = row.custom_ingest_hostname
        await _sync_custom_host_to_edge(old, tenant_slug=tenant_slug, delete=True)
        row.custom_ingest_hostname = None
        row.custom_ingest_status = None
        await remote_repo.append_audit(
            session,
            tenant_id=tenant_id,
            actor=principal.label,
            action="custom_ingest.deleted",
            target_type="tenant_settings",
            target_id=old,
            details={},
        )
        await session.commit()
    return {
        "licensed": lm.has_feature("white_label"),
        "hostname": None,
        "status": None,
        "cname_target": _edge_cname_target(),
        "edge_sync_available": bool(get_settings().edge_admin_secret.strip()),
    }


# -- Enterprise SIEM Audit Export (`audit_export` license feature) ------------


@router.get("/audit/export")
async def export_audit_logs(
    format: str = Query(default="ndjson", pattern="^(ndjson|json)$"),
    limit: int = Query(default=1000, ge=1, le=10_000),
    since: datetime | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    lm: LicenseManager = Depends(get_tenant_license_manager),
    _: Principal = Depends(require_owner),
):
    require_enterprise_feature(lm, "audit_export")
    events = await fetch_audit_events(session, tenant_id, since=since, limit=limit)
    if format == "ndjson":
        return PlainTextResponse(
            content=render_ndjson(events),
            media_type="application/x-ndjson",
        )
    return {"events": events, "total": len(events)}
