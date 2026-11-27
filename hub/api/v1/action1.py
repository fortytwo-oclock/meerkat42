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

router = APIRouter(prefix="/integrations/action1")


def get_action1_client() -> Action1Client:
    settings = get_settings()
    try:
        return Action1Client(
            client_id=settings.action1_client_id,
            client_secret=settings.action1_client_secret,
            region=settings.action1_region,
            default_org_id=settings.action1_org_id,
        )
    except Action1Error as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


def _raise_action1(exc: Action1Error) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=str(exc))


@router.get("/status")
async def action1_status(_: Principal = Depends(authenticate)) -> dict:
    settings = get_settings()
    return {
        "configured": bool(settings.action1_client_id and settings.action1_client_secret),
        "region": settings.action1_region,
        "default_org_id": settings.action1_org_id or None,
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
