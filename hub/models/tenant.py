from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hub.db.base import Base, TZDateTime, created_at_col, utcnow, uuid_pk

if TYPE_CHECKING:
    from hub.models.license import LicenseRecord
    from hub.models.node import ClientGroup


class Tenant(Base):
    """Top-level isolation unit.

    Self-hosted mode runs with exactly one tenant (`default`). Cloud creates one
    tenant per paying customer / MSP account.
    """

    __tablename__ = "tenants"

    id: Mapped[str] = uuid_pk()
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = mapped_column(
        TZDateTime, default=utcnow, onupdate=utcnow
    )

    groups: Mapped[list["ClientGroup"]] = relationship(
        back_populates="tenant", cascade="all, delete-orphan"
    )
    licenses: Mapped[list["LicenseRecord"]] = relationship(
        back_populates="tenant", cascade="all, delete-orphan"
    )


class TenantSettings(Base):
    """Per-tenant Dashboard-managed Enterprise & Integration configuration.

    Overrides self-hosted environment variables (OIDC_*, ACTION1_*) and signed
    license white-label claims when configured from the UI.
    """

    __tablename__ = "tenant_settings"

    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )

    # White-Label Branding (`white_label` Enterprise feature)
    brand_product_name: Mapped[Optional[str]] = mapped_column(String(120), default=None)
    brand_logo_url: Mapped[Optional[str]] = mapped_column(String(500), default=None)
    brand_primary_color: Mapped[Optional[str]] = mapped_column(String(32), default=None)

    # Per-Tenant OIDC / SSO (`sso_oidc` Enterprise feature)
    oidc_enabled: Mapped[bool] = mapped_column(default=False)
    oidc_provider_name: Mapped[Optional[str]] = mapped_column(String(120), default=None)
    oidc_issuer_url: Mapped[Optional[str]] = mapped_column(String(500), default=None)
    oidc_client_id: Mapped[Optional[str]] = mapped_column(String(255), default=None)
    oidc_client_secret: Mapped[Optional[str]] = mapped_column(Text, default=None)
    oidc_redirect_uri: Mapped[Optional[str]] = mapped_column(String(500), default=None)
    oidc_scopes: Mapped[Optional[str]] = mapped_column(String(255), default=None)
    oidc_allowed_domain: Mapped[Optional[str]] = mapped_column(String(255), default=None)

    # Custom Edge Ingest Hostname (`white_label` Enterprise feature)
    custom_ingest_hostname: Mapped[Optional[str]] = mapped_column(String(255), default=None)
    custom_ingest_status: Mapped[Optional[str]] = mapped_column(String(32), default=None)

    # Per-Tenant Action1 RMM API Credentials
    action1_region: Mapped[Optional[str]] = mapped_column(String(32), default=None)
    action1_client_id: Mapped[Optional[str]] = mapped_column(String(255), default=None)
    action1_client_secret: Mapped[Optional[str]] = mapped_column(Text, default=None)
    action1_org_id: Mapped[Optional[str]] = mapped_column(String(128), default=None)

    # Per-Tenant Isolated MeshCentral Remote Access Add-on
    remote_access_enabled: Mapped[bool] = mapped_column(default=False)
    remote_access_subscription_id: Mapped[Optional[str]] = mapped_column(String(128), default=None)
    mesh_group_id: Mapped[Optional[str]] = mapped_column(String(128), default=None)
    mesh_group_hex: Mapped[Optional[str]] = mapped_column(String(128), default=None)
    mesh_username: Mapped[Optional[str]] = mapped_column(String(128), default=None)

    updated_at: Mapped[datetime] = mapped_column(
        TZDateTime, default=utcnow, onupdate=utcnow
    )
