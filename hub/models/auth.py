from __future__ import annotations

import enum
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from hub.db.base import Base, TZDateTime, created_at_col, uuid_pk


class Role(str, enum.Enum):
    OWNER = "owner"      # full control incl. token management
    ADMIN = "admin"      # all tenant operations
    VIEWER = "viewer"    # read-only, optionally scoped to one client group


# ordering for require_role() checks
ROLE_RANK = {Role.VIEWER: 0, Role.ADMIN: 1, Role.OWNER: 2}


class ApiToken(Base):
    """A bearer or HttpOnly session credential. The raw secret is shown once on
    creation; only its SHA-256 hash is stored."""

    __tablename__ = "api_tokens"

    id: Mapped[str] = uuid_pk()
    tenant_id: Mapped[str] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    user_account_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("user_accounts.id", ondelete="CASCADE"), index=True, default=None
    )
    name: Mapped[str] = mapped_column(String(200))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    role: Mapped[Role] = mapped_column(String(16), default=Role.VIEWER)
    # non-null only for VIEWER tokens scoped to a single client group
    group_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("client_groups.id", ondelete="CASCADE"), default=None
    )
    created_at: Mapped[datetime] = created_at_col()
    created_by: Mapped[str] = mapped_column(String(200), default="owner")
    expires_at: Mapped[Optional[datetime]] = mapped_column(TZDateTime, default=None)
    last_used_at: Mapped[Optional[datetime]] = mapped_column(TZDateTime, default=None)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(TZDateTime, default=None)


class AgentEnrollmentToken(Base):
    """Tenant/group-bound agent credential; only a SHA-256 digest is stored."""

    __tablename__ = "agent_enrollment_tokens"

    id: Mapped[str] = uuid_pk()
    tenant_id: Mapped[str] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    group_id: Mapped[str] = mapped_column(
        ForeignKey("client_groups.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[datetime] = created_at_col()
    created_by: Mapped[str] = mapped_column(String(200), default="owner")
    expires_at: Mapped[Optional[datetime]] = mapped_column(TZDateTime, default=None)
    last_used_at: Mapped[Optional[datetime]] = mapped_column(TZDateTime, default=None)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(TZDateTime, default=None)


class EmergencyAccessGrant(Base):
    """Short-lived break-glass credential; only its SHA-256 digest is stored."""

    __tablename__ = "emergency_access_grants"

    id: Mapped[str] = uuid_pk()
    tenant_id: Mapped[str] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_by: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = created_at_col()
    expires_at: Mapped[datetime] = mapped_column(TZDateTime, index=True)
    last_used_at: Mapped[Optional[datetime]] = mapped_column(TZDateTime, default=None)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(TZDateTime, default=None)


class UserAccount(Base):
    """First-party user account bound to a single isolated Tenant."""

    __tablename__ = "user_accounts"

    id: Mapped[str] = uuid_pk()
    tenant_id: Mapped[str] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    # Retained nullable for seamless backward-compatible DB upgrades from legacy Clerk installs.
    clerk_user_id: Mapped[Optional[str]] = mapped_column(
        String(128), unique=True, index=True, default=None
    )
    display_name: Mapped[str] = mapped_column(String(200), default="")
    password_hash: Mapped[str] = mapped_column(String(256))
    role: Mapped[Role] = mapped_column(String(16), default=Role.OWNER)
    is_active: Mapped[bool] = mapped_column(default=True)
    email_verified_at: Mapped[Optional[datetime]] = mapped_column(TZDateTime, default=None)
    totp_secret_encrypted: Mapped[Optional[str]] = mapped_column(Text, default=None)
    totp_enabled_at: Mapped[Optional[datetime]] = mapped_column(TZDateTime, default=None)
    totp_recovery_hashes: Mapped[Optional[list[str]]] = mapped_column(JSON, default=None)
    created_at: Mapped[datetime] = created_at_col()
    last_login_at: Mapped[Optional[datetime]] = mapped_column(TZDateTime, default=None)


class UserIdentity(Base):
    """Linked OAuth / OIDC identity (Google, Apple, Enterprise OIDC) for a UserAccount."""

    __tablename__ = "user_identities"
    __table_args__ = (
        UniqueConstraint("provider", "provider_subject", name="uq_user_identity_provider_sub"),
    )

    id: Mapped[str] = uuid_pk()
    user_account_id: Mapped[str] = mapped_column(
        ForeignKey("user_accounts.id", ondelete="CASCADE"), index=True
    )
    provider: Mapped[str] = mapped_column(String(32), index=True)  # google | apple | oidc
    provider_subject: Mapped[str] = mapped_column(String(255))
    email: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = created_at_col()


class AuthChallenge(Base):
    """Short-lived hashed challenge for magic links, 6-digit email OTP, password reset,
    and TOTP 2FA step-up."""

    __tablename__ = "auth_challenges"

    id: Mapped[str] = uuid_pk()
    purpose: Mapped[str] = mapped_column(String(32), index=True)  # magic_login | password_reset | mfa_stepup
    email: Mapped[str] = mapped_column(String(255), index=True)
    user_account_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("user_accounts.id", ondelete="CASCADE"), index=True, default=None
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    code_hash: Mapped[Optional[str]] = mapped_column(String(64), index=True, default=None)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime] = mapped_column(TZDateTime, index=True)
    consumed_at: Mapped[Optional[datetime]] = mapped_column(TZDateTime, default=None)
    ip_address: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = created_at_col()


class UserPasskey(Base):
    """WebAuthn / FIDO2 Passkey credential registered to a UserAccount."""

    __tablename__ = "user_passkeys"

    id: Mapped[str] = uuid_pk()
    user_account_id: Mapped[str] = mapped_column(
        ForeignKey("user_accounts.id", ondelete="CASCADE"), index=True
    )
    credential_id: Mapped[str] = mapped_column(String(512), unique=True, index=True)
    public_key_b64: Mapped[str] = mapped_column(Text)
    sign_count: Mapped[int] = mapped_column(Integer, default=0)
    transports: Mapped[list[str]] = mapped_column(JSON, default=list)
    aaguid: Mapped[str] = mapped_column(String(64), default="")
    label: Mapped[str] = mapped_column(String(200), default="Passkey")
    created_at: Mapped[datetime] = created_at_col()
    last_used_at: Mapped[Optional[datetime]] = mapped_column(TZDateTime, default=None)
