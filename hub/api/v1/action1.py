"""Action1 Patch Management & Vulnerability Remediation API routes."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from hub.api.v1.remote_access import _resolve_entitlement
from hub.config import Settings, get_settings
from hub.db.session import get_session
from hub.deps import (
    Principal,
    authenticate,
    get_tenant_id,
    get_tenant_license_manager,
    require_admin,
)
from hub.integrations.action1 import (
    ACTION1_FREE_ENDPOINTS,
    ACTION1_REGIONS,
    Action1Client,
    Action1Error,
    build_meerkat_deploy_script,
)
from hub.license_manager import LicenseManager
from hub.models import Tenant
from hub.repositories import agent_tokens as token_repo
from hub.repositories import groups as groups_repo
from hub.repositories import remote as remote_repo
from hub.repositories import tenant_settings as ts_repo
from hub.services.meshcentral import ensure_tenant_mesh, is_meshcentral_configured

router = APIRouter(prefix="/integrations/action1")


class Action1ConfigUpdate(BaseModel):
    region: str = Field(default="NorthAmerica", max_length=32)
    client_id: str = Field(default="", max_length=255)
    client_secret: str = Field(default="", max_length=512)
    default_org_id: str = Field(default="", max_length=128)


async def get_action1_client(
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
) -> Action1Client:
    settings = get_settings()
    row = await ts_repo.get_settings_row(session, tenant_id)
    creds, _source = ts_repo.resolve_action1_credentials(settings, row)
    try:
        return Action1Client(
            client_id=creds["client_id"],
            client_secret=creds["client_secret"],
            region=creds["region"],
            default_org_id=creds["org_id"],
        )
    except Action1Error as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


def _raise_action1(exc: Action1Error) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=str(exc))


def _status_payload(settings: Settings, creds: dict[str, str], source: str) -> dict[str, Any]:
    return {
        "configured": source != "none",
        "source": source,
        "region": creds["region"],
        "client_id": creds["client_id"] if source == "dashboard" else "",
        "has_client_secret": bool(creds["client_secret"]),
        "default_org_id": creds["org_id"] or None,
        "supported_regions": list(ACTION1_REGIONS.keys()),
        "free_endpoints_included": ACTION1_FREE_ENDPOINTS,
        "signup_url": (settings.action1_referral_url or "https://www.action1.com/free-edition/").strip(),
    }


def _resolve_hub_ws_url(request: Request, settings: Settings) -> str:
    scheme = (
        request.headers.get("x-forwarded-proto") or request.url.scheme or "https"
    ).split(",")[0].strip().lower()
    host = (
        request.headers.get("x-forwarded-host")
        or request.headers.get("host")
        or request.url.netloc
        or ""
    ).split(",")[0].strip()
    if not host or host == "testserver":
        base_domain = (settings.cloud_base_domain or "").strip().lstrip(".")
        if base_domain:
            return f"wss://app.{base_domain}/api/v1/agent/stream"
        host = host or "app.openmeerkat.com"
    ws_scheme = "wss" if scheme == "https" else "ws"
    return f"{ws_scheme}://{host}/api/v1/agent/stream"


@router.get("/status")
async def action1_status(
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    _: Principal = Depends(authenticate),
) -> dict:
    settings = get_settings()
    row = await ts_repo.get_settings_row(session, tenant_id)
    creds, source = ts_repo.resolve_action1_credentials(settings, row)
    return _status_payload(settings, creds, source)


@router.put("/config")
async def update_action1_config(
    req: Action1ConfigUpdate,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(require_admin),
) -> dict:
    """Save per-tenant Action1 API credentials from the Dashboard UI (overrides server env vars)."""
    region = req.region.strip() or "NorthAmerica"
    if region not in ACTION1_REGIONS:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported Action1 region '{region}'. Choose one of: {', '.join(ACTION1_REGIONS.keys())}",
        )
    row = await ts_repo.get_or_create_settings_row(session, tenant_id)
    row.action1_region = region
    row.action1_client_id = req.client_id.strip() or None
    if req.client_secret.strip():
        row.action1_client_secret = req.client_secret.strip()
    row.action1_org_id = req.default_org_id.strip() or None

    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="action1.config_updated",
        target_type="tenant_settings",
        target_id=tenant_id,
        details={
            "region": region,
            "has_client_id": bool(row.action1_client_id),
            "has_client_secret": bool(row.action1_client_secret),
            "default_org_id": row.action1_org_id,
        },
    )
    await session.commit()

    settings = get_settings()
    creds, source = ts_repo.resolve_action1_credentials(settings, row)
    return _status_payload(settings, creds, source)


@router.delete("/config")
async def clear_action1_config(
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(require_admin),
) -> dict:
    """Clear Dashboard-saved Action1 credentials (reverts to server env vars if present)."""
    row = await ts_repo.get_settings_row(session, tenant_id)
    if row is not None:
        row.action1_region = None
        row.action1_client_id = None
        row.action1_client_secret = None
        row.action1_org_id = None
        await remote_repo.append_audit(
            session,
            tenant_id=tenant_id,
            actor=principal.label,
            action="action1.config_cleared",
            target_type="tenant_settings",
            target_id=tenant_id,
            details={},
        )
        await session.commit()

    settings = get_settings()
    creds, source = ts_repo.resolve_action1_credentials(settings, row)
    return _status_payload(settings, creds, source)


@router.get("/organizations")
async def action1_organizations(
    client: Action1Client = Depends(get_action1_client),
    _: Principal = Depends(require_admin),
) -> dict:
    try:
        orgs = await client.list_organizations()
    except Action1Error as exc:
        raise _raise_action1(exc) from exc
    return {"organizations": orgs, "total": len(orgs)}


@router.get("/endpoints")
async def action1_endpoints(
    org_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    reboot_required: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    client: Action1Client = Depends(get_action1_client),
    _: Principal = Depends(authenticate),
) -> dict:
    try:
        return await client.list_endpoints(
            org_id, status=status_filter, reboot_required=reboot_required, limit=limit
        )
    except Action1Error as exc:
        raise _raise_action1(exc) from exc


@router.get("/updates")
async def action1_missing_updates(
    org_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    client: Action1Client = Depends(get_action1_client),
    _: Principal = Depends(authenticate),
) -> dict:
    try:
        return await client.list_missing_updates(org_id, limit=limit)
    except Action1Error as exc:
        raise _raise_action1(exc) from exc


@router.get("/vulnerabilities")
async def action1_vulnerabilities(
    org_id: str | None = Query(default=None),
    score: str = Query(default="Critical"),
    limit: int = Query(default=100, ge=1, le=500),
    client: Action1Client = Depends(get_action1_client),
    _: Principal = Depends(authenticate),
) -> dict:
    try:
        return await client.list_vulnerabilities(org_id, score=score, limit=limit)
    except Action1Error as exc:
        raise _raise_action1(exc) from exc


@router.get("/deployments")
async def action1_deployments(
    org_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    client: Action1Client = Depends(get_action1_client),
    _: Principal = Depends(authenticate),
) -> dict:
    try:
        return await client.list_deployments(org_id, limit=limit)
    except Action1Error as exc:
        raise _raise_action1(exc) from exc


@router.get("/deployments/{policy_id}/results")
async def action1_deployment_results(
    policy_id: str,
    org_id: str | None = Query(default=None),
    client: Action1Client = Depends(get_action1_client),
    _: Principal = Depends(authenticate),
) -> dict:
    try:
        return await client.get_deployment_results(policy_id, org_id)
    except Action1Error as exc:
        raise _raise_action1(exc) from exc


class DeployUpdatesRequest(BaseModel):
    org_id: str | None = None
    name: str = Field(default="OpenMeerkat Update Push", min_length=1, max_length=200)
    endpoint_ids: list[str] = Field(default_factory=list)
    group_ids: list[str] = Field(default_factory=list)
    packages: list[dict[str, Any]] = Field(default_factory=list)
    auto_reboot: bool = False
    reboot_timeout: int = Field(default=240, ge=30, le=3600)
    retry_minutes: int = Field(default=1440, ge=15, le=10080)


@router.post("/deploy-updates", status_code=status.HTTP_202_ACCEPTED)
async def action1_deploy_updates(
    body: DeployUpdatesRequest,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(require_admin),
    client: Action1Client = Depends(get_action1_client),
) -> dict:
    """Trigger an audited on-demand Action1 OS/software update deployment."""
    try:
        result = await client.deploy_updates(
            org_id=body.org_id,
            name=body.name,
            endpoint_ids=body.endpoint_ids,
            group_ids=body.group_ids,
            packages=body.packages or None,
            auto_reboot=body.auto_reboot,
            reboot_timeout=body.reboot_timeout,
            retry_minutes=body.retry_minutes,
        )
    except Action1Error as exc:
        raise _raise_action1(exc) from exc

    dep_id = str((result.get("deployment") or {}).get("id") or "pending")
    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="action1.deploy_updates",
        target_type="action1_org",
        target_id=result["org_id"],
        details={
            "deployment_id": dep_id,
            "name": body.name,
            "targets": result["targets"],
            "auto_reboot": body.auto_reboot,
            "scope": result["scope"],
        },
    )
    await session.commit()
    return {"ok": True, **result}


class MeerkatAgentScriptRequest(BaseModel):
    group_slug: str = Field(default="default", min_length=1, max_length=64)
    platform: Literal["Windows", "Linux", "macOS"] = "Windows"
    device_class: Literal["workstation", "server"] = "workstation"
    token_expires_days: int | None = Field(default=30, ge=1, le=365)
    include_meshagent: bool = False


class DeployMeerkatAgentRequest(MeerkatAgentScriptRequest):
    org_id: str | None = None
    name: str = Field(default="Deploy OpenMeerkat Edge Agent", min_length=1, max_length=200)
    endpoint_ids: list[str] = Field(default_factory=list)
    group_ids: list[str] = Field(default_factory=list)
    retry_minutes: int = Field(default=1440, ge=15, le=10080)


async def _prepare_meerkat_agent_script(
    *,
    request: Request,
    session: AsyncSession,
    tenant_id: str,
    principal: Principal,
    lm: LicenseManager,
    body: MeerkatAgentScriptRequest,
) -> dict[str, Any]:
    settings = get_settings()
    group = await groups_repo.get_by_slug(session, tenant_id, body.group_slug)
    if group is None:
        all_groups = await groups_repo.list_groups(session, tenant_id)
        if body.group_slug == "default" and all_groups:
            group = all_groups[0]
        elif body.group_slug == "default":
            group = await groups_repo.get_or_create(session, tenant_id, "default")
        else:
            raise HTTPException(
                status_code=404,
                detail=f"Client group '{body.group_slug}' not found in this workspace.",
            )

    mesh_public_url: str | None = None
    mesh_group_hex: str | None = None
    if body.include_meshagent:
        entitled, _ent_src, _ts = await _resolve_entitlement(session, tenant_id, lm, principal)
        if not entitled:
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail=(
                    "Bundling MeshAgent requires Enterprise or the "
                    "Remote Access Add-on ($15/mo)."
                ),
            )
        if not is_meshcentral_configured(settings):
            raise HTTPException(
                status_code=503,
                detail="MeshCentral remote access server is not configured on this Hub.",
            )
        tenant = await session.get(Tenant, tenant_id)
        if tenant is None:
            raise HTTPException(status_code=404, detail="Tenant not found.")
        ts = await ensure_tenant_mesh(session, tenant, settings)
        mesh_public_url = settings.meshcentral_public_url
        mesh_group_hex = ts.mesh_group_hex

    expires_at = (
        datetime.now(timezone.utc) + timedelta(days=body.token_expires_days)
        if body.token_expires_days
        else None
    )
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    token_row, raw_token = await token_repo.create(
        session,
        tenant_id=tenant_id,
        group_id=group.id,
        name=f"action1-deploy-{body.platform.lower()}-{stamp}",
        created_by=principal.label,
        expires_at=expires_at,
    )

    hub_ws_url = _resolve_hub_ws_url(request, settings)
    norm_platform, language, script = build_meerkat_deploy_script(
        platform=body.platform,
        hub_ws_url=hub_ws_url,
        enrollment_token=raw_token,
        group_slug=group.slug,
        device_class=body.device_class,
        mesh_public_url=mesh_public_url,
        mesh_group_hex=mesh_group_hex,
    )
    return {
        "platform": norm_platform,
        "language": language,
        "group_slug": group.slug,
        "device_class": body.device_class,
        "token_id": token_row.id,
        "expires_at": expires_at.isoformat() if expires_at else None,
        "hub_ws_url": hub_ws_url,
        "includes_meshagent": bool(mesh_public_url and mesh_group_hex),
        "script": script,
    }


@router.post("/meerkat-script")
async def action1_generate_meerkat_script(
    body: MeerkatAgentScriptRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(require_admin),
    lm: LicenseManager = Depends(get_tenant_license_manager),
) -> dict:
    """Mint a tenant-scoped enrollment token and render a ready-to-paste Action1 deployment script.

    Works even without Action1 API credentials saved, so admins can paste directly into
    Action1's Script Library or Software Repository (including ETP-signed Action1 tenants).
    """
    try:
        prepared = await _prepare_meerkat_agent_script(
            request=request,
            session=session,
            tenant_id=tenant_id,
            principal=principal,
            lm=lm,
            body=body,
        )
    except Action1Error as exc:
        raise _raise_action1(exc) from exc

    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="action1.meerkat_script_generated",
        target_type="client_group",
        target_id=prepared["group_slug"],
        details={
            "platform": prepared["platform"],
            "device_class": prepared["device_class"],
            "token_id": prepared["token_id"],
            "includes_meshagent": prepared["includes_meshagent"],
        },
    )
    await session.commit()
    return prepared


@router.post("/deploy-meerkat-agent", status_code=status.HTTP_202_ACCEPTED)
async def action1_deploy_meerkat_agent(
    body: DeployMeerkatAgentRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(require_admin),
    lm: LicenseManager = Depends(get_tenant_license_manager),
    client: Action1Client = Depends(get_action1_client),
) -> dict:
    """Push the OpenMeerkat Edge Agent (and optional tenant-isolated MeshAgent) via Action1."""
    try:
        prepared = await _prepare_meerkat_agent_script(
            request=request,
            session=session,
            tenant_id=tenant_id,
            principal=principal,
            lm=lm,
            body=body,
        )
        result = await client.run_script(
            org_id=body.org_id,
            name=body.name,
            script_text=prepared["script"],
            platform=prepared["platform"],
            endpoint_ids=body.endpoint_ids,
            group_ids=body.group_ids,
            retry_minutes=body.retry_minutes,
        )
    except Action1Error as exc:
        await session.rollback()
        detail = str(exc)
        if "403" in detail or "400" in detail or "signature" in detail.lower():
            detail = (
                f"{detail} — If your Action1 tenant enforces ETP script signing or restricts "
                "API script pushes, use 'Generate Script for Action1 Script Library' below."
            )
        raise HTTPException(status_code=exc.status_code, detail=detail) from exc

    dep_id = str((result.get("deployment") or {}).get("id") or "pending")
    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="action1.deploy_meerkat_agent",
        target_type="action1_org",
        target_id=result["org_id"],
        details={
            "deployment_id": dep_id,
            "name": body.name,
            "platform": prepared["platform"],
            "group_slug": prepared["group_slug"],
            "token_id": prepared["token_id"],
            "includes_meshagent": prepared["includes_meshagent"],
            "targets": result["targets"],
        },
    )
    await session.commit()
    return {
        "ok": True,
        "token_id": prepared["token_id"],
        "group_slug": prepared["group_slug"],
        "device_class": prepared["device_class"],
        "expires_at": prepared["expires_at"],
        "hub_ws_url": prepared["hub_ws_url"],
        "includes_meshagent": prepared["includes_meshagent"],
        "script": prepared["script"],
        **result,
    }
