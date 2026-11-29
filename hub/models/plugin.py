"""SQLAlchemy model for tenant-installed open-source collector plugins."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import ForeignKey, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from hub.db.base import Base, TZDateTime, created_at_col, utcnow, uuid_pk


class InstalledPlugin(Base):
    """Tracks open-source marketplace or custom plugins enabled for a tenant."""

    __tablename__ = "installed_plugins"
    __table_args__ = (
        UniqueConstraint("tenant_id", "slug", name="uq_installed_plugins_tenant_slug"),
    )

    id: Mapped[str] = uuid_pk()
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    slug: Mapped[str] = mapped_column(String(80), index=True)
    name: Mapped[str] = mapped_column(String(160))
    source: Mapped[str] = mapped_column(String(32), default="registry")  # "registry" | "custom"
    manifest: Mapped[dict] = mapped_column(JSON, default=dict)
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(default=True)
    installed_by: Mapped[Optional[str]] = mapped_column(String(200), default=None)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = mapped_column(
        TZDateTime, default=utcnow, onupdate=utcnow
    )
