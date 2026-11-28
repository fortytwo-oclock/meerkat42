"""Repository & resolution helpers for per-tenant Dashboard-managed settings.

Precedence across all features:
  1. Per-tenant database configuration (`tenant_settings`) set via Dashboard UI
  2. Self-hosted environment variables (`OIDC_*`, `ACTION1_*`) or signed license claims
"""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from hub.config import Settings
from hub.models.tenant import TenantSettings


async def get_settings_row(
    session: AsyncSession, tenant_id: str
) -> TenantSettings | None:
    return await session.get(TenantSettings, tenant_id)


async def get_or_create_settings_row(
    session: AsyncSession, tenant_id: str
) -> TenantSettings:
    row = await session.get(TenantSettings, tenant_id)
    if row is None:
        row = TenantSettings(tenant_id=tenant_id)
        session.add(row)
        await session.flush()
    return row


def has_db_oidc(row: TenantSettings | None) -> bool:
    return bool(
        row is not None
        and row.oidc_issuer_url
        and row.oidc_client_id
        and row.oidc_redirect_uri
    )


def resolve_oidc_settings(
    base: Settings, row: TenantSettings | None
) -> tuple[Settings, str]:
    """Return effective Settings for OIDC and its source ('dashboard' | 'env' | 'none')."""
    if row is not None and (row.oidc_issuer_url or row.oidc_client_id or row.oidc_enabled):
        if not row.oidc_enabled:
            # Tenant explicitly saved OIDC config in Dashboard with enabled=False
            disabled = base.model_copy(
                update={
                    "oidc_provider_name": row.oidc_provider_name or "",
                    "oidc_issuer_url": "",
                    "oidc_client_id": "",
                    "oidc_client_secret": "",
                    "oidc_redirect_uri": "",
                    "oidc_scopes": row.oidc_scopes or base.oidc_scopes,
                }
            )
            return disabled, "dashboard"
        merged = base.model_copy(
            update={
                "oidc_provider_name": (row.oidc_provider_name or "").strip(),
                "oidc_issuer_url": (row.oidc_issuer_url or "").strip(),
                "oidc_client_id": (row.oidc_client_id or "").strip(),
                "oidc_client_secret": (row.oidc_client_secret or "").strip(),
                "oidc_redirect_uri": (row.oidc_redirect_uri or "").strip(),
                "oidc_scopes": (row.oidc_scopes or base.oidc_scopes).strip(),
                "oidc_authorization_endpoint": "",
                "oidc_token_endpoint": "",
                "oidc_jwks_uri": "",
            }
        )
        return merged, "dashboard"

    if base.oidc_issuer_url.strip() and base.oidc_client_id.strip() and base.oidc_redirect_uri.strip():
        return base, "env"

    return base, "none"


def resolve_action1_credentials(
    base: Settings, row: TenantSettings | None
) -> tuple[dict[str, str], str]:
    """Return effective Action1 credentials dict and source ('dashboard' | 'env' | 'none')."""
    if row is not None and row.action1_client_id and row.action1_client_secret:
        return (
            {
                "client_id": row.action1_client_id.strip(),
                "client_secret": row.action1_client_secret.strip(),
                "region": (row.action1_region or "NorthAmerica").strip(),
                "org_id": (row.action1_org_id or "").strip(),
            },
            "dashboard",
        )
    if base.action1_client_id.strip() and base.action1_client_secret.strip():
        return (
            {
                "client_id": base.action1_client_id.strip(),
                "client_secret": base.action1_client_secret.strip(),
                "region": base.action1_region,
                "org_id": base.action1_org_id,
            },
            "env",
        )
    return (
        {
            "client_id": (row.action1_client_id or "") if row else "",
            "client_secret": "",
            "region": (row.action1_region or base.action1_region) if row else base.action1_region,
            "org_id": (row.action1_org_id or "") if row else "",
        },
        "none",
    )
