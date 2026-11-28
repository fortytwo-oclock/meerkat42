from __future__ import annotations

import re

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hub.config import get_settings
from hub.db.session import get_session
from hub.deps import (
    Principal,
    get_tenant_id,
    get_tenant_license_manager,
    require_owner,
)
from hub.ee import require_enterprise_feature
from hub.license_manager import LicenseManager
from hub.models import Tenant
from hub.repositories import remote as remote_repo
from hub.repositories import tenant_settings as ts_repo
from hub.tenant_routing import extract_subdomain_slug

router = APIRouter()
_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


class BrandingUpdateRequest(BaseModel):
    product_name: str = Field(default="", max_length=120)
    logo_url: str = Field(default="", max_length=500)
    primary_color: str = Field(default="", max_length=32)


async def _resolve_public_tenant_id(
    request: Request,
    session: AsyncSession,
    x_tenant_slug: str | None,
) -> str:
    slug = (x_tenant_slug or "").strip().lower()
    if not slug:
        slug = extract_subdomain_slug(request.headers.get("host"), get_settings()) or ""
    if slug:
        row = await session.execute(select(Tenant.id).where(Tenant.slug == slug))
        found = row.scalar_one_or_none()
        if found:
            return found
    return request.app.state.default_tenant_id


@router.get("/branding")
async def branding(
    request: Request,
    session: AsyncSession = Depends(get_session),
    x_tenant_slug: str | None = Header(default=None),
) -> dict:
    """Public: white-label assets driven by Dashboard TenantSettings (first) or license claims.

    Consumed by the dashboard shell before auth so the login/landing chrome is branded.
    """
    tenant_id = await _resolve_public_tenant_id(request, session, x_tenant_slug)
    lm = await get_tenant_license_manager(session=session, tenant_id=tenant_id)
    claims = lm.claims
    white_label = lm.has_feature("white_label")
    row = await ts_repo.get_settings_row(session, tenant_id) if white_label else None

    has_db_branding = bool(
        row is not None
        and (row.brand_product_name or row.brand_logo_url or row.brand_primary_color)
    )
    has_claim_branding = bool(
        white_label
        and (
            claims.get("white_label_name")
            or claims.get("white_label_logo")
            or claims.get("white_label_color")
        )
    )
    source = "dashboard" if has_db_branding else ("license" if has_claim_branding else "default")

    product_name = (
        (row.brand_product_name if row and row.brand_product_name else None)
        or (claims.get("white_label_name") if white_label else None)
        or "Control Plane"
    )
    logo_url = (
        (row.brand_logo_url if row and row.brand_logo_url else None)
        or (claims.get("white_label_logo") if white_label else None)
    )
    primary_color = (
        (row.brand_primary_color if row and row.brand_primary_color else None)
        or (claims.get("white_label_color") if white_label else None)
    )

    return {
        "white_label": white_label,
        "source": source,
        "product_name": product_name,
        "logo_url": logo_url,
        "primary_color": primary_color,
        "customer_name": claims.get("customer_name"),
        "tier": claims.get("tier"),
    }


@router.put("/branding")
async def update_branding(
    req: BrandingUpdateRequest,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    lm: LicenseManager = Depends(get_tenant_license_manager),
    principal: Principal = Depends(require_owner),
) -> dict:
    """Save per-tenant White-Label branding from the Dashboard UI (Enterprise `white_label`)."""
    require_enterprise_feature(lm, "white_label")

    product_name = req.product_name.strip()
    logo_url = req.logo_url.strip()
    primary_color = req.primary_color.strip()

    if logo_url and not (logo_url.startswith("https://") or logo_url.startswith("http://")):
        raise HTTPException(
            status_code=422,
            detail="logo_url must start with https:// or http:// (or be blank to clear)",
        )
    if primary_color and not _HEX_COLOR_RE.match(primary_color):
        raise HTTPException(
            status_code=422,
            detail="primary_color must be a 6-digit hex color like #10b981 (or blank to clear)",
        )

    row = await ts_repo.get_or_create_settings_row(session, tenant_id)
    row.brand_product_name = product_name or None
    row.brand_logo_url = logo_url or None
    row.brand_primary_color = primary_color or None

    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=principal.label,
        action="branding.updated",
        target_type="tenant_settings",
        target_id=tenant_id,
        details={
            "product_name": row.brand_product_name,
            "has_logo_url": bool(row.brand_logo_url),
            "primary_color": row.brand_primary_color,
        },
    )
    await session.commit()

    claims = lm.claims
    has_db = bool(row.brand_product_name or row.brand_logo_url or row.brand_primary_color)
    return {
        "white_label": True,
        "source": "dashboard" if has_db else "default",
        "product_name": row.brand_product_name or claims.get("white_label_name") or "Control Plane",
        "logo_url": row.brand_logo_url or claims.get("white_label_logo"),
        "primary_color": row.brand_primary_color or claims.get("white_label_color"),
        "customer_name": claims.get("customer_name"),
        "tier": claims.get("tier"),
    }
