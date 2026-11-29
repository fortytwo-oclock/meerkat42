"""1-Payer Friends & Family Circle models."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from hub.db.base import Base, TZDateTime, created_at_col, utcnow, uuid_pk


class FamilyCircle(Base):
    """A private Friends & Family location-sharing circle backed by a Hub ClientGroup.

    Follows a 1-payer model: the owner's tenant holds the subscription/entitlement
    (Family Circle up to 6 people, Extended Circle up to 15 people) and everyone
    else joins completely free using the 6-character `invite_code`.
    """

    __tablename__ = "family_circles"

    id: Mapped[str] = uuid_pk()
    tenant_id: Mapped[str] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    group_id: Mapped[str] = mapped_column(
        ForeignKey("client_groups.id", ondelete="CASCADE"), index=True
    )
    owner_account_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("user_accounts.id", ondelete="SET NULL"), default=None, index=True
    )
    name: Mapped[str] = mapped_column(String(120))
    invite_code: Mapped[str] = mapped_column(String(6), unique=True, index=True)
    invite_code_rotated_at: Mapped[datetime] = mapped_column(TZDateTime, default=utcnow)
    plan_tier: Mapped[str] = mapped_column(String(32), default="free")
    max_members: Mapped[int] = mapped_column(Integer, default=2)
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = mapped_column(
        TZDateTime, default=utcnow, onupdate=utcnow
    )


class CircleMember(Base):
    """A person participating in a FamilyCircle (1 payer owner + free invited members)."""

    __tablename__ = "circle_members"
    __table_args__ = (
        UniqueConstraint("circle_id", "email", name="uq_circle_member_email"),
    )

    id: Mapped[str] = uuid_pk()
    circle_id: Mapped[str] = mapped_column(
        ForeignKey("family_circles.id", ondelete="CASCADE"), index=True
    )
    user_account_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("user_accounts.id", ondelete="SET NULL"), default=None, index=True
    )
    email: Mapped[str] = mapped_column(String(255), index=True)
    display_name: Mapped[str] = mapped_column(String(120))
    avatar_color: Mapped[str] = mapped_column(String(16), default="#10b981")
    role: Mapped[str] = mapped_column(String(16), default="member")  # owner | admin | member
    node_id: Mapped[Optional[str]] = mapped_column(String(128), default=None, index=True)
    agent_token_id: Mapped[Optional[str]] = mapped_column(String(36), default=None)
    sharing_enabled: Mapped[bool] = mapped_column(default=True)
    teen_driver_enabled: Mapped[bool] = mapped_column(default=False)
    max_speed_mph: Mapped[Optional[float]] = mapped_column(Float, default=70.0)
    speed_over_limit_mph: Mapped[float] = mapped_column(Float, default=10.0)
    curfew_enabled: Mapped[bool] = mapped_column(default=False)
    curfew_start: Mapped[Optional[str]] = mapped_column(String(5), default="23:00")
    curfew_end: Mapped[Optional[str]] = mapped_column(String(5), default="05:00")
    joined_at: Mapped[datetime] = created_at_col()
    last_checkin_at: Mapped[Optional[datetime]] = mapped_column(TZDateTime, default=None)


class CircleCheckinEvent(Base):
    """Lightweight activity feed for circle arrivals, departures, check-ins, and SOS alerts."""

    __tablename__ = "circle_checkin_events"

    id: Mapped[str] = uuid_pk()
    circle_id: Mapped[str] = mapped_column(
        ForeignKey("family_circles.id", ondelete="CASCADE"), index=True
    )
    member_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("circle_members.id", ondelete="SET NULL"), default=None, index=True
    )
    kind: Mapped[str] = mapped_column(String(32), index=True)
    message: Mapped[str] = mapped_column(String(400))
    lat: Mapped[Optional[float]] = mapped_column(Float, default=None)
    lon: Mapped[Optional[float]] = mapped_column(Float, default=None)
    place_name: Mapped[Optional[str]] = mapped_column(String(128), default=None)
    created_at: Mapped[datetime] = created_at_col()
