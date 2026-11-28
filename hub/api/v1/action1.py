"""Action1 Patch Management & Vulnerability Remediation API routes."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from hub.config import get_settings
from hub.db.session import get_session
from hub.deps import Principal, authenticate, get_tenant_id, require_admin
from hub.integrations.action1 import ACTION1_REGIONS, Action1Client, Action1Error
from hub.repositories import remote as remote_repo
from hub.repositories import tenant_settings as ts_repo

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


@router.get("/status")
async def action1_status(
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    _: Principal = Depends(authenticate),
) -> dict:
    settings = get_settings()
    row = await ts_repo.get_settings_row(session, tenant_id)
    creds, source = ts_repo.resolve_action1_credentials(settings, row)
    return {
        "configured": source != "none",
        "source": source,
        "region": creds["region"],
        "client_id": creds["client_id"] if source == "dashboard" else "",
        "has_client_secret": bool(creds["client_secret"]),
        "default_org_id": creds["org_id"] or None,
        "supported_regions": list(ACTION1_REGIONS.keys()),
    }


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

    creds, source = ts_repo.resolve_action1_credentials(get_settings(), row)
    return {
        "configured": source != "none",
        "source": source,
        "region": creds["region"],
        "client_id": creds["client_id"] if source == "dashboard" else "",
        "has_client_secret": bool(creds["client_secret"]),
        "default_org_id": creds["org_id"] or None,
        "supported_regions": list(ACTION1_REGIONS.keys()),
    }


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

    creds, source = ts_repo.resolve_action1_credentials(get_settings(), row)
    return {
        "configured": source != "none",
        "source": source,
        "region": creds["region"],
        "client_id": "",
        "has_client_secret": bool(creds["client_secret"]),
        "default_org_id": creds["org_id"] or None,
        "supported_regions": list(ACTION1_REGIONS.keys()),
    }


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
