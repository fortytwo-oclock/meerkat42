"""Shared FastAPI dependencies, auth/RBAC, and app-scoped singletons."""
from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from hub.config import get_settings
from hub.db.session import get_session
from hub.license_manager import LicenseManager
from hub.models.auth import ROLE_RANK, ApiToken, Role
from hub.timeseries import MetricStore

_LAST_USED_TOUCH_INTERVAL = timedelta(seconds=60)
_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def get_license_manager(request: Request) -> LicenseManager:
    """Default-tenant manager for the public, pre-auth branding endpoint."""
    return request.app.state.license_manager


def get_metric_store(request: Request) -> MetricStore:
    return request.app.state.metric_store


@dataclass(frozen=True)
class Principal:
    role: Role
    tenant_id: str
    group_id: str | None
    label: str  # for audit fields / logging
    user_account_id: str | None = None
    token_id: str | None = None

    def can(self, minimum: Role) -> bool:
        return ROLE_RANK[self.role] >= ROLE_RANK[minimum]


def token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _bearer(authorization: str | None, x_admin_token: str | None) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return x_admin_token


def _verify_cookie_csrf(request: Request) -> None:
    """Protect HttpOnly cookie sessions against cross-site request forgery by
    requiring same-origin Origin/Referer on mutating requests when present."""
    if request.method.upper() not in _MUTATING_METHODS:
        return
    origin = (request.headers.get("origin") or "").strip()
    referer = (request.headers.get("referer") or "").strip()
    source = origin or referer
    if not source:
        return
    src_host = (urlparse(source).hostname or "").lower()
    raw_host = (
        request.headers.get("x-forwarded-host")
        or request.headers.get("host")
        or ""
    ).split(",")[0].strip()
    req_host = (urlparse(f"https://{raw_host}").hostname or "").lower()
    if src_host and req_host and src_host != req_host:
        # Allow trusted first-party sibling subdomains (e.g. *.openmeerkat.com)
        if not (src_host.endswith(".openmeerkat.com") and req_host.endswith(".openmeerkat.com")):
            raise HTTPException(status_code=403, detail="Cross-site request blocked (CSRF origin mismatch)")


async def authenticate(
    request: Request,
    session: AsyncSession = Depends(get_session),
    authorization: str | None = Header(default=None),
    x_admin_token: str | None = Header(default=None),
    x_tenant_slug: str | None = Header(default=None),
) -> Principal:
    settings = get_settings()
    presented = _bearer(authorization, x_admin_token)
    via_cookie = False
    if not presented:
        cookie_val = request.cookies.get(settings.session_cookie_name)
        if cookie_val:
            presented = cookie_val.strip()
            via_cookie = True

    if via_cookie:
        _verify_cookie_csrf(request)

    effective_slug = x_tenant_slug
    if not effective_slug:
        from hub.tenant_routing import extract_subdomain_slug

        effective_slug = extract_subdomain_slug(
            request.headers.get("host"), settings
        )
    return await authenticate_presented(
        session,
        presented=presented,
        default_tenant_id=request.app.state.default_tenant_id,
        tenant_slug=effective_slug,
    )


async def authenticate_presented(
    session: AsyncSession,
    *,
    presented: str | None,
    default_tenant_id: str,
    tenant_slug: str | None = None,
) -> Principal:
    """Authenticate a raw credential for HTTP, cookie, or WebSocket transports."""
    settings = get_settings()
    tenant_id = default_tenant_id

    # 1. Root ADMIN_TOKEN -> owner
    if settings.admin_token and presented and hmac.compare_digest(
        presented, settings.admin_token
    ):
        if tenant_slug:
            from hub.models import Tenant

            row = await session.execute(
                select(Tenant.id).where(Tenant.slug == tenant_slug.strip().lower())
            )
            selected = row.scalar_one_or_none()
            if selected is None:
                raise HTTPException(status_code=404, detail="Tenant not found")
            tenant_id = selected
        return Principal(Role.OWNER, tenant_id, None, "admin-token")

    # 2. Issued API / session token
    if presented:
        row = await session.execute(
            select(ApiToken).where(
                ApiToken.token_hash == token_hash(presented),
                ApiToken.revoked_at.is_(None),
            )
        )
        tok = row.scalar_one_or_none()
        if tok is not None:
            now = datetime.now(timezone.utc)
            if tok.expires_at is not None:
                exp = tok.expires_at
                if exp.tzinfo is None:
                    exp = exp.replace(tzinfo=timezone.utc)
                if exp <= now:
                    raise HTTPException(status_code=401, detail="session token expired")

            # Throttle last_used_at updates (at most once per 60s) to avoid
            # write amplification and SQLite lock contention on read requests.
            should_touch = tok.last_used_at is None
            if tok.last_used_at is not None:
                last_used = tok.last_used_at
                if last_used.tzinfo is None:
                    last_used = last_used.replace(tzinfo=timezone.utc)
                should_touch = (now - last_used) >= _LAST_USED_TOUCH_INTERVAL
            if should_touch:
                from hub.db.session import session_scope

                async with session_scope() as touch:
                    await touch.execute(
                        ApiToken.__table__.update()
                        .where(ApiToken.id == tok.id)
                        .values(last_used_at=now)
                    )
            return Principal(
                Role(tok.role) if not isinstance(tok.role, Role) else tok.role,
                tok.tenant_id,
                tok.group_id,
                tok.name,
                user_account_id=tok.user_account_id,
                token_id=tok.id,
            )
        raise HTTPException(status_code=401, detail="invalid or revoked token")

    # 3. No credential presented. Open mode only if nothing is configured.
    tokens_exist = (
        await session.execute(select(func.count()).select_from(ApiToken))
    ).scalar_one()
    if not settings.admin_token and not tokens_exist:
        return Principal(Role.OWNER, tenant_id, None, "anonymous")

    raise HTTPException(status_code=401, detail="authentication required")


async def get_tenant_id(
    principal: Principal = Depends(authenticate),
) -> str:
    """Resolve tenant scope from the authenticated principal."""
    return principal.tenant_id


async def get_tenant_license_manager(
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
) -> LicenseManager:
    """Load and cryptographically re-verify the authenticated tenant's license."""
    from hub.repositories import licenses as license_repo

    record = await license_repo.get_active(session, tenant_id)
    manager = LicenseManager()
    manager.load_from_record(record.raw_token if record else None, {})
    return manager


def require_role(minimum: Role):
    async def _dep(principal: Principal = Depends(authenticate)) -> Principal:
        if not principal.can(minimum):
            raise HTTPException(
                status_code=403, detail=f"requires {minimum.value} role"
            )
        return principal

    return _dep


require_admin = require_role(Role.ADMIN)
require_owner = require_role(Role.OWNER)


async def require_configured_owner(
    principal: Principal = Depends(require_owner),
) -> Principal:
    """Owner access that refuses anonymous single-operator mode."""
    if principal.label == "anonymous":
        raise HTTPException(
            status_code=403,
            detail="this endpoint requires configured owner authentication",
        )
    return principal


async def viewer_scope(
    principal: Principal = Depends(authenticate),
    session: AsyncSession = Depends(get_session),
) -> str | None:
    """Group slug a viewer is locked to, or None for unscoped principals."""
    if principal.group_id is None:
        return None
    from hub.models import ClientGroup

    row = await session.execute(
        select(ClientGroup.slug).where(ClientGroup.id == principal.group_id)
    )
    return row.scalar_one_or_none()


async def is_platform_admin(
    principal: Principal,
    session: AsyncSession,
) -> bool:
    """Return True only for the root ADMIN_TOKEN or an active OWNER whose email
    is explicitly listed in PLATFORM_ADMIN_EMAILS."""
    if principal.role != Role.OWNER or principal.label == "anonymous":
        return False
    if principal.label == "admin-token":
        return True

    raw = (get_settings().platform_admin_emails or "").strip()
    if not raw:
        return False
    allowed = {part.strip().lower() for part in raw.split(",") if part.strip()}
    if not allowed:
        return False

    from hub.models.auth import UserAccount

    if principal.user_account_id:
        acct = (
            await session.execute(
                select(UserAccount).where(
                    UserAccount.id == principal.user_account_id,
                    UserAccount.tenant_id == principal.tenant_id,
                    UserAccount.is_active.is_(True),
                    UserAccount.role == Role.OWNER,
                )
            )
        ).scalar_one_or_none()
        return acct is not None and acct.email.strip().lower() in allowed

    candidate = principal.label.strip().lower()
    if ":" in candidate:
        candidate = candidate.split(":", 1)[1].strip()
    if candidate not in allowed:
        return False

    matched = (
        await session.execute(
            select(UserAccount.id).where(
                UserAccount.tenant_id == principal.tenant_id,
                UserAccount.email == candidate,
                UserAccount.is_active.is_(True),
                UserAccount.role == Role.OWNER,
            )
        )
    ).scalar_one_or_none()
    return matched is not None


async def require_platform_admin(
    principal: Principal = Depends(require_configured_owner),
    session: AsyncSession = Depends(get_session),
) -> Principal:
    """Enforce platform super-admin access for cross-tenant analytics & management."""
    if not await is_platform_admin(principal, session):
        raise HTTPException(
            status_code=403,
            detail="Platform administrator access required.",
        )
    return principal
