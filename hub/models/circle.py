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
    # Family Care & Aging Parent Safety
    low_battery_alert_enabled: Mapped[bool] = mapped_column(default=True)
    low_battery_threshold: Mapped[int] = mapped_column(Integer, default=15)
    night_wander_enabled: Mapped[bool] = mapped_column(default=False)
    night_wander_start: Mapped[Optional[str]] = mapped_column(String(5), default="22:00")
    night_wander_end: Mapped[Optional[str]] = mapped_column(String(5), default="06:00")
    wellness_checkin_enabled: Mapped[bool] = mapped_column(default=False)
    wellness_cutoff_time: Mapped[Optional[str]] = mapped_column(String(5), default="11:00")
    last_wellness_ok_at: Mapped[Optional[datetime]] = mapped_column(TZDateTime, default=None)
    expected_place_name: Mapped[Optional[str]] = mapped_column(String(120), default=None)
    expected_by_time: Mapped[Optional[str]] = mapped_column(String(5), default=None)
    # Private In-Case-of-Emergency (ICE) Medical Card (visible only inside this Circle)
    ice_blood_type: Mapped[Optional[str]] = mapped_column(String(16), default=None)
    ice_allergies: Mapped[Optional[str]] = mapped_column(String(400), default=None)
    ice_medications: Mapped[Optional[str]] = mapped_column(String(400), default=None)
    ice_doctor_phone: Mapped[Optional[str]] = mapped_column(String(64), default=None)
    ice_notes: Mapped[Optional[str]] = mapped_column(String(500), default=None)
    joined_at: Mapped[datetime] = created_at_col()
    last_checkin_at: Mapped[Optional[datetime]] = mapped_column(TZDateTime, default=None)


class CircleWatchDevice(Base):
    """A standalone or companion smartwatch (Apple Watch, Wear OS, Garmin) paired to a CircleMember."""

    __tablename__ = "circle_watch_devices"

    id: Mapped[str] = uuid_pk()
    circle_id: Mapped[str] = mapped_column(
        ForeignKey("family_circles.id", ondelete="CASCADE"), index=True
    )
    member_id: Mapped[str] = mapped_column(
        ForeignKey("circle_members.id", ondelete="CASCADE"), index=True
    )
    label: Mapped[str] = mapped_column(String(120))
    platform: Mapped[str] = mapped_column(String(24), default="watchos")  # watchos | wearos | garmin
    node_id: Mapped[Optional[str]] = mapped_column(String(128), default=None, index=True)
    agent_token_id: Mapped[Optional[str]] = mapped_column(String(36), default=None, index=True)
    battery_pct: Mapped[Optional[float]] = mapped_column(Float, default=None)
    heart_rate_bpm: Mapped[Optional[int]] = mapped_column(Integer, default=None)
    last_lat: Mapped[Optional[float]] = mapped_column(Float, default=None)
    last_lon: Mapped[Optional[float]] = mapped_column(Float, default=None)
    last_zone: Mapped[Optional[str]] = mapped_column(String(128), default=None)
    last_seen: Mapped[Optional[datetime]] = mapped_column(TZDateTime, default=None)
    is_active: Mapped[bool] = mapped_column(default=True)
    paired_at: Mapped[datetime] = created_at_col()


class WatchPairingCode(Base):
    """Short-lived 6-character code to pair an Apple Watch, Wear OS watch, or Garmin without typing passwords."""

    __tablename__ = "watch_pairing_codes"

    id: Mapped[str] = uuid_pk()
    code: Mapped[str] = mapped_column(String(6), unique=True, index=True)
    circle_id: Mapped[str] = mapped_column(
        ForeignKey("family_circles.id", ondelete="CASCADE"), index=True
    )
    member_id: Mapped[str] = mapped_column(
        ForeignKey("circle_members.id", ondelete="CASCADE"), index=True
    )
    platform_hint: Mapped[Optional[str]] = mapped_column(String(24), default=None)
    label_hint: Mapped[Optional[str]] = mapped_column(String(120), default=None)
    created_by: Mapped[str] = mapped_column(String(255), default="")
    expires_at: Mapped[datetime] = mapped_column(TZDateTime)
    redeemed_at: Mapped[Optional[datetime]] = mapped_column(TZDateTime, default=None)
    created_at: Mapped[datetime] = created_at_col()


class CircleCheckinEvent(Base):
    """Lightweight activity feed for circle arrivals, departures, check-ins, safety, and SOS alerts."""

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
