"""Authentication, self-service customer account registration, login, and portal summary."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from hub.billing.delivery import send_transactional_email
from hub.config import get_settings
from hub.db.session import get_session
from hub.deps import (
    Principal,
    authenticate,
    get_tenant_id,
    get_tenant_license_manager,
)
from hub.license_manager import LicenseManager
from hub.models import (
    AgentEnrollmentToken,
    ClientGroup,
    Node,
    Role,
    Tenant,
    UserAccount,
)
from hub.repositories import billing as billing_repo
from hub.repositories import remote as remote_repo
from hub.repositories import tokens as tokens_repo
from hub.tenant_routing import build_routing_info

router = APIRouter()

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SLUG_CLEAN_RE = re.compile(r"[^a-z0-9]+")


def hash_password(password: str) -> str:
    """Hash password with stdlib scrypt + 16-byte cryptographic salt."""
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32
    )
    return f"scrypt${base64.b64encode(salt).decode('ascii')}${base64.b64encode(derived).decode('ascii')}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_b64, digest_b64 = stored.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
    except Exception:
        return False
    actual = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32
    )
    return hmac.compare_digest(actual, expected)


def _normalize_email(raw: str) -> str:
    email = raw.strip().lower()
    if not _EMAIL_RE.match(email) or len(email) > 254:
        raise HTTPException(status_code=422, detail="Please enter a valid email address.")
    return email


async def _allocate_tenant_slug(session: AsyncSession, seed: str) -> str:
    base = _SLUG_CLEAN_RE.sub("-", seed.strip().lower()).strip("-")[:40]
    if len(base) < 3:
        base = "fleet"
    reserved = {"app", "api", "www", "mail", "docs", "status", "admin", "portal", "default"}
    candidate = f"{base}-hq" if base in reserved else base
    for _ in range(10):
        existing = (
            await session.execute(select(Tenant.id).where(Tenant.slug == candidate))
        ).scalar_one_or_none()
        if existing is None:
            return candidate
        candidate = f"{base[:32]}-{secrets.token_hex(3)}"
    return f"fleet-{secrets.token_hex(5)}"


class RegisterRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=8, max_length=128)
    workspace_name: str | None = Field(default=None, max_length=200)
    display_name: str | None = Field(default=None, max_length=200)


class LoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=1, max_length=128)


@router.get("/auth/me")
async def current_principal(
    principal: Principal = Depends(authenticate),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Return the authenticated identity needed for role-aware dashboard controls."""
    from hub.deps import is_platform_admin

    return {
        "label": principal.label,
        "role": principal.role.value,
        "tenant_id": principal.tenant_id,
        "group_id": principal.group_id,
        "is_platform_admin": await is_platform_admin(principal, session),
    }


@router.post("/auth/register", status_code=status.HTTP_201_CREATED)
async def register_account(
    body: RegisterRequest,
    background: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Create a self-service account with an isolated Tenant and randomized Owner token."""
    email = _normalize_email(body.email)
    existing = (
        await session.execute(select(UserAccount.id).where(UserAccount.email == email))
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail="An account with this email already exists. Please sign in instead.",
        )

    local_part = email.split("@", 1)[0]
    display_name = (body.display_name or local_part).strip()[:200] or local_part
    workspace_name = (body.workspace_name or f"{display_name}'s Workspace").strip()[:200]
    slug = await _allocate_tenant_slug(session, body.workspace_name or local_part)

    tenant = Tenant(slug=slug, name=workspace_name, is_active=True)
    session.add(tenant)
    await session.flush()

    default_group = ClientGroup(
        tenant_id=tenant.id,
        slug="default",
        name="Default",
        description="Default device group",
    )
    session.add(default_group)

    now = datetime.now(timezone.utc)
    account = UserAccount(
        tenant_id=tenant.id,
        email=email,
        display_name=display_name,
        password_hash=hash_password(body.password),
        role=Role.OWNER,
        is_active=True,
        last_login_at=now,
    )
    session.add(account)

    tok, raw_token = await tokens_repo.create(
        session,
        tenant_id=tenant.id,
        name=f"portal:{email}",
        role=Role.OWNER,
        group_id=None,
        created_by=email,
    )
    await remote_repo.append_audit(
        session,
        tenant_id=tenant.id,
        actor=email,
        action="account.register",
        target_type="tenant",
        target_id=tenant.id,
        details={"slug": tenant.slug, "token_id": tok.id},
    )
    await session.commit()

    settings = get_settings()
    portal_url = f"{settings.cloud_primary_url.rstrip('/')}/portal"
    background.add_task(
        send_transactional_email,
        to_email=email,
        subject="Welcome to OpenMeerkat — Your Workspace Is Ready",
        body=(
            f"Hi {display_name},\n\n"
            f"Your OpenMeerkat workspace '{workspace_name}' ({slug}) is ready.\n\n"
            f"Open your Customer Portal to add your first device or upgrade your plan:\n"
            f"{portal_url}\n\n"
            "Always on lookout,\nThe OpenMeerkat Team\n"
        ),
        settings=settings,
    )

    return {
        "token": raw_token,
        "email": account.email,
        "display_name": account.display_name,
        "principal": {
            "label": tok.name,
            "role": Role.OWNER.value,
            "tenant_id": tenant.id,
            "group_id": None,
        },
        "tenant": {
            "id": tenant.id,
            "slug": tenant.slug,
            "name": tenant.name,
        },
    }


@router.post("/auth/login")
async def login_account(
    body: LoginRequest,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Authenticate an email + password account and mint a randomized session token."""
    email = _normalize_email(body.email)
    account = (
        await session.execute(select(UserAccount).where(UserAccount.email == email))
    ).scalar_one_or_none()
    if account is None or not account.is_active or not verify_password(body.password, account.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    tenant = await session.get(Tenant, account.tenant_id)
    if tenant is None or not tenant.is_active:
        raise HTTPException(status_code=403, detail="Workspace is inactive.")

    role = Role(account.role) if not isinstance(account.role, Role) else account.role
    account.last_login_at = datetime.now(timezone.utc)
    tok, raw_token = await tokens_repo.create(
        session,
        tenant_id=tenant.id,
        name=f"portal:{email}",
        role=role,
        group_id=None,
        created_by=email,
    )
    await remote_repo.append_audit(
        session,
        tenant_id=tenant.id,
        actor=email,
        action="account.login",
        target_type="user_account",
        target_id=account.id,
        details={"token_id": tok.id},
    )
    await session.commit()

    return {
        "token": raw_token,
        "email": account.email,
        "display_name": account.display_name,
        "principal": {
            "label": tok.name,
            "role": role.value,
            "tenant_id": tenant.id,
            "group_id": None,
        },
        "tenant": {
            "id": tenant.id,
            "slug": tenant.slug,
            "name": tenant.name,
        },
    }


class ClerkExchangeRequest(BaseModel):
    token: str | None = Field(default=None, max_length=8192)
    workspace_name: str | None = Field(default=None, max_length=200)
    display_name: str | None = Field(default=None, max_length=200)


class MobileAuthStartRequest(BaseModel):
    device_name: str | None = Field(default=None, max_length=120)
    platform: str | None = Field(default=None, max_length=40)
    app: str | None = Field(default=None, max_length=32)
    callback_scheme: str | None = Field(default=None, max_length=32)
    web_return_url: str | None = Field(default=None, max_length=512)


class MobileAuthCompleteRequest(BaseModel):
    state: str = Field(min_length=12, max_length=128)
    clerk_token: str | None = Field(default=None, max_length=8192)


class MobileAuthPollRequest(BaseModel):
    state: str = Field(min_length=12, max_length=128)
    poll_token: str = Field(min_length=16, max_length=256)


# Short-lived mobile browser sign-in handoff store (Redis-backed when configured,
# in-memory fallback for single-node self-hosted & test environments).
_MOBILE_AUTH_SESSIONS: dict[str, dict] = {}
_MOBILE_AUTH_TTL_PENDING = 600
_MOBILE_AUTH_TTL_COMPLETED = 180


def _mobile_auth_redis_key(state: str, settings) -> str:
    return f"{settings.redis_prefix}:mobile_auth:{state}"


async def _mobile_auth_store_put(state: str, data: dict, ttl_seconds: int, settings) -> None:
    now = time.time()
    payload = {**data, "_expires_at": now + ttl_seconds}
    if settings.redis_url:
        try:
            import redis.asyncio as aioredis

            client = aioredis.from_url(settings.redis_url, decode_responses=True)
            try:
                await client.set(_mobile_auth_redis_key(state, settings), json.dumps(payload), ex=ttl_seconds)
                return
            finally:
                await client.aclose()
        except Exception:
            pass
    # Prune expired in-memory sessions opportunistically
    expired = [k for k, v in _MOBILE_AUTH_SESSIONS.items() if v.get("_expires_at", 0) <= now]
    for k in expired:
        _MOBILE_AUTH_SESSIONS.pop(k, None)
    _MOBILE_AUTH_SESSIONS[state] = payload


async def _mobile_auth_store_get(state: str, settings) -> dict | None:
    if settings.redis_url:
        try:
            import redis.asyncio as aioredis

            client = aioredis.from_url(settings.redis_url, decode_responses=True)
            try:
                raw = await client.get(_mobile_auth_redis_key(state, settings))
                if raw:
                    return json.loads(raw)
                return None
            finally:
                await client.aclose()
        except Exception:
            pass
    item = _MOBILE_AUTH_SESSIONS.get(state)
    if not item:
        return None
    if item.get("_expires_at", 0) <= time.time():
        _MOBILE_AUTH_SESSIONS.pop(state, None)
        return None
    return item


async def _mobile_auth_store_delete(state: str, settings) -> None:
    if settings.redis_url:
        try:
            import redis.asyncio as aioredis

            client = aioredis.from_url(settings.redis_url, decode_responses=True)
            try:
                await client.delete(_mobile_auth_redis_key(state, settings))
            finally:
                await client.aclose()
        except Exception:
            pass
    _MOBILE_AUTH_SESSIONS.pop(state, None)


async def _exchange_clerk_jwt_for_session(
    *,
    raw_jwt: str,
    session: AsyncSession,
    background: BackgroundTasks,
    workspace_name_override: str | None = None,
    display_name_override: str | None = None,
    token_prefix: str = "clerk",
) -> dict:
    """Verify a Clerk RS256 session JWT and mint a scoped Hub API token."""
    from hub.clerk_auth import (
        ClerkAuthError,
        is_clerk_configured,
        verify_clerk_session_token,
    )

    settings = get_settings()
    if not is_clerk_configured(settings):
        raise HTTPException(
            status_code=503,
            detail="Clerk authentication is not enabled on this Hub.",
        )

    try:
        clerk_user = await verify_clerk_session_token(raw_jwt, settings)
    except ClerkAuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    email = _normalize_email(clerk_user.email)
    now = datetime.now(timezone.utc)
    is_new_user = False

    # 1. Lookup by immutable Clerk user ID first
    account = (
        await session.execute(
            select(UserAccount).where(UserAccount.clerk_user_id == clerk_user.clerk_user_id)
        )
    ).scalar_one_or_none()

    # 2. Fallback: link an existing email/password account ONLY when Clerk verified the email
    if account is None:
        by_email = (
            await session.execute(select(UserAccount).where(UserAccount.email == email))
        ).scalar_one_or_none()
        if by_email is not None:
            if not clerk_user.email_verified:
                raise HTTPException(
                    status_code=403,
                    detail="Please verify your email address in Clerk before linking this existing account.",
                )
            if by_email.clerk_user_id and by_email.clerk_user_id != clerk_user.clerk_user_id:
                raise HTTPException(
                    status_code=409,
                    detail="This email is already linked to a different Clerk identity.",
                )
            by_email.clerk_user_id = clerk_user.clerk_user_id
            account = by_email

    # 3. Brand-new user -> auto-provision isolated Tenant + Default Group + Owner Account
    if account is None:
        is_new_user = True
        local_part = email.split("@", 1)[0]
        display_name = (
            display_name_override
            or clerk_user.display_name
            or local_part
        ).strip()[:200] or local_part
        workspace_seed = (
            workspace_name_override
            or clerk_user.org_slug
            or display_name
            or local_part
        )
        workspace_name = (
            workspace_name_override
            or f"{display_name}'s Workspace"
        ).strip()[:200]
        slug = await _allocate_tenant_slug(session, workspace_seed)

        tenant = Tenant(slug=slug, name=workspace_name, is_active=True)
        session.add(tenant)
        await session.flush()

        session.add(
            ClientGroup(
                tenant_id=tenant.id,
                slug="default",
                name="Default",
                description="Default device group",
            )
        )

        account = UserAccount(
            tenant_id=tenant.id,
            email=email,
            clerk_user_id=clerk_user.clerk_user_id,
            display_name=display_name,
            # Random high-entropy unusable password so Clerk-only users cannot be password-guessed
            password_hash=hash_password(secrets.token_urlsafe(32)),
            role=Role.OWNER,
            is_active=True,
            last_login_at=now,
        )
        session.add(account)
        await session.flush()
    else:
        if not account.is_active:
            raise HTTPException(status_code=403, detail="Account is disabled.")
        tenant = await session.get(Tenant, account.tenant_id)
        if tenant is None or not tenant.is_active:
            raise HTTPException(status_code=403, detail="Workspace is inactive.")
        account.last_login_at = now
        if clerk_user.display_name and not account.display_name:
            account.display_name = clerk_user.display_name[:200]

    role = Role(account.role) if not isinstance(account.role, Role) else account.role
    tok, raw_token = await tokens_repo.create(
        session,
        tenant_id=tenant.id,
        name=f"{token_prefix}:{email}",
        role=role,
        group_id=None,
        created_by=email,
    )
    await remote_repo.append_audit(
        session,
        tenant_id=tenant.id,
        actor=email,
        action="account.clerk_register" if is_new_user else "account.clerk_login",
        target_type="user_account",
        target_id=account.id,
        details={
            "clerk_user_id": clerk_user.clerk_user_id,
            "token_id": tok.id,
            "source": token_prefix,
        },
    )
    await session.commit()

    if is_new_user:
        portal_url = f"{settings.cloud_primary_url.rstrip('/')}/portal"
        background.add_task(
            send_transactional_email,
            to_email=email,
            subject="Welcome to OpenMeerkat — Your Workspace Is Ready",
            body=(
                f"Hi {account.display_name},\n\n"
                f"Your OpenMeerkat workspace '{tenant.name}' ({tenant.slug}) is ready.\n\n"
                f"Open your Customer Portal to add your first device or upgrade your plan:\n"
                f"{portal_url}\n\n"
                "Always on lookout,\nThe OpenMeerkat Team\n"
            ),
            settings=settings,
        )

    return {
        "token": raw_token,
        "email": account.email,
        "display_name": account.display_name,
        "clerk_user_id": account.clerk_user_id,
        "is_new_user": is_new_user,
        "principal": {
            "label": tok.name,
            "role": role.value,
            "tenant_id": tenant.id,
            "group_id": None,
        },
        "tenant": {
            "id": tenant.id,
            "slug": tenant.slug,
            "name": tenant.name,
        },
    }


@router.get("/auth/providers")
async def list_auth_providers() -> dict:
    """Public discovery endpoint letting web & mobile apps detect whether Clerk is enabled."""
    from hub.clerk_auth import derive_clerk_issuer, is_clerk_configured

    settings = get_settings()
    enabled = is_clerk_configured(settings)
    return {
        "clerk_enabled": enabled,
        "clerk_publishable_key": settings.clerk_publishable_key.strip() if enabled else "",
        "clerk_issuer": derive_clerk_issuer(settings) if enabled else "",
        "password_auth_enabled": True,
        "mobile_browser_auth_enabled": enabled,
    }


@router.post("/auth/clerk/exchange")
async def exchange_clerk_session(
    request: Request,
    background: BackgroundTasks,
    body: ClerkExchangeRequest | None = None,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Verify a Clerk RS256 session JWT and exchange it for a long-lived Hub session token."""
    raw_jwt = ""
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        raw_jwt = auth_header[7:].strip()
    if not raw_jwt and body and body.token:
        raw_jwt = body.token.strip()
    if not raw_jwt:
        raise HTTPException(status_code=401, detail="Missing Clerk session token.")

    return await _exchange_clerk_jwt_for_session(
        raw_jwt=raw_jwt,
        session=session,
        background=background,
        workspace_name_override=body.workspace_name if body else None,
        display_name_override=body.display_name if body else None,
        token_prefix="clerk",
    )


_ALLOWED_MOBILE_CALLBACK_SCHEMES = {"meerkat42", "meerkatcircle"}
_ALLOWED_WEB_SSO_HOSTS = {
    "meerkatcircle.app",
    "www.meerkatcircle.app",
    "meerkatcircle.com",
    "www.meerkatcircle.com",
    "circle.openmeerkat.com",
    "app.openmeerkat.com",
    "localhost",
    "127.0.0.1",
}


def _sanitize_web_return_url(raw: str | None) -> str:
    if not raw:
        return ""
    from urllib.parse import urlparse

    parsed = urlparse(raw.strip())
    host = (parsed.hostname or "").lower()
    if host not in _ALLOWED_WEB_SSO_HOSTS:
        return ""
    if parsed.scheme == "http" and host not in {"localhost", "127.0.0.1"}:
        return ""
    if parsed.scheme not in {"https", "http"}:
        return ""
    path = parsed.path or "/"
    netloc = parsed.netloc
    return f"{parsed.scheme}://{netloc}{path}"


def _resolve_mobile_auth_target(body: MobileAuthStartRequest | None) -> tuple[str, str]:
    app_name = (body.app if body and body.app else "meerkat").strip().lower()
    raw_scheme = (body.callback_scheme if body and body.callback_scheme else "").strip().lower()
    if raw_scheme in _ALLOWED_MOBILE_CALLBACK_SCHEMES:
        scheme = raw_scheme
    elif app_name == "circle":
        scheme = "meerkatcircle"
    else:
        scheme = "meerkat42"
    normalized_app = "circle" if (app_name == "circle" or scheme == "meerkatcircle") else "meerkat"
    return normalized_app, scheme


@router.post("/auth/mobile/start")
async def start_mobile_browser_auth(
    request: Request,
    body: MobileAuthStartRequest | None = None,
) -> dict:
    """Create a short-lived browser handoff session for native mobile/desktop/web Clerk sign-in."""
    from hub.clerk_auth import is_clerk_configured

    settings = get_settings()
    if not is_clerk_configured(settings):
        raise HTTPException(
            status_code=503,
            detail="Clerk authentication is not enabled on this Hub.",
        )

    state = secrets.token_urlsafe(24)
    poll_token = secrets.token_urlsafe(32)
    poll_hash = hashlib.sha256(poll_token.encode("utf-8")).hexdigest()
    app_name, callback_scheme = _resolve_mobile_auth_target(body)
    web_return_url = _sanitize_web_return_url(body.web_return_url if body else None)

    await _mobile_auth_store_put(
        state,
        {
            "status": "pending",
            "poll_token_hash": poll_hash,
            "device_name": (body.device_name if body else None) or "",
            "platform": (body.platform if body else None) or "",
            "app": app_name,
            "callback_scheme": callback_scheme,
            "web_return_url": web_return_url,
        },
        _MOBILE_AUTH_TTL_PENDING,
        settings,
    )

    # Always serve the Clerk Sign-In bridge from a first-party openmeerkat.com host
    base = (
        (
            (settings.circle_clerk_auth_url or settings.cloud_primary_url)
            if app_name == "circle"
            else settings.cloud_primary_url
        )
        or str(request.base_url)
    ).rstrip("/")
    app_qs = "&app=circle" if app_name == "circle" else ""
    return {
        "state": state,
        "poll_token": poll_token,
        "auth_url": f"{base}/auth/mobile?state={state}{app_qs}",
        "callback_scheme": callback_scheme,
        "app": app_name,
        "expires_in_seconds": _MOBILE_AUTH_TTL_PENDING,
    }


@router.post("/auth/mobile/complete")
async def complete_mobile_browser_auth(
    request: Request,
    body: MobileAuthCompleteRequest,
    background: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Complete a pending mobile/web browser handoff using a verified Clerk session JWT."""
    settings = get_settings()
    pending = await _mobile_auth_store_get(body.state, settings)
    if pending is None:
        raise HTTPException(
            status_code=404,
            detail="This sign-in link has expired. Return to the OpenMeerkat app and start sign-in again.",
        )
    if pending.get("status") != "pending":
        raise HTTPException(
            status_code=409,
            detail="This sign-in request was already completed.",
        )

    raw_jwt = ""
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        raw_jwt = auth_header[7:].strip()
    if not raw_jwt and body.clerk_token:
        raw_jwt = body.clerk_token.strip()
    if not raw_jwt:
        raise HTTPException(status_code=401, detail="Missing Clerk session token.")

    platform = str(pending.get("platform") or "mobile").strip().lower()[:24] or "mobile"
    callback_scheme = str(pending.get("callback_scheme") or "meerkat42").strip().lower()
    if callback_scheme not in _ALLOWED_MOBILE_CALLBACK_SCHEMES:
        callback_scheme = "meerkat42"
    web_return_url = _sanitize_web_return_url(pending.get("web_return_url"))
    exchanged = await _exchange_clerk_jwt_for_session(
        raw_jwt=raw_jwt,
        session=session,
        background=background,
        token_prefix=f"clerk-{platform}",
    )

    await _mobile_auth_store_put(
        body.state,
        {
            "status": "completed",
            "poll_token_hash": pending["poll_token_hash"],
            "token": exchanged["token"],
            "email": exchanged["email"],
            "display_name": exchanged["display_name"],
            "tenant": exchanged["tenant"],
            "callback_scheme": callback_scheme,
        },
        _MOBILE_AUTH_TTL_COMPLETED,
        settings,
    )

    if web_return_url:
        sep = "&" if "?" in web_return_url else "?"
        redirect_url = f"{web_return_url}{sep}auth_state={body.state}"
    else:
        redirect_url = f"{callback_scheme}://auth?state={body.state}"

    return {
        "ok": True,
        "email": exchanged["email"],
        "display_name": exchanged["display_name"],
        "tenant": exchanged["tenant"],
        "redirect_url": redirect_url,
    }


@router.post("/auth/mobile/poll")
async def poll_mobile_browser_auth(body: MobileAuthPollRequest) -> dict:
    """Redeem a completed mobile browser sign-in session (one-time-use, secret poll_token bound)."""
    settings = get_settings()
    record = await _mobile_auth_store_get(body.state, settings)
    if record is None:
        raise HTTPException(
            status_code=404,
            detail="Sign-in session expired. Please try again.",
        )

    expected_hash = str(record.get("poll_token_hash") or "")
    actual_hash = hashlib.sha256(body.poll_token.encode("utf-8")).hexdigest()
    if not expected_hash or not hmac.compare_digest(actual_hash, expected_hash):
        raise HTTPException(status_code=401, detail="Invalid mobile auth session.")

    if record.get("status") != "completed":
        return {"status": "pending"}

    # Burn one-time credentials immediately on redemption
    await _mobile_auth_store_delete(body.state, settings)
    return {
        "status": "completed",
        "token": record["token"],
        "email": record["email"],
        "display_name": record.get("display_name") or "",
        "tenant": record["tenant"],
    }


@router.get("/auth/portal")
async def portal_summary(
    request: Request,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
    tenant_id: str = Depends(get_tenant_id),
    lm: LicenseManager = Depends(get_tenant_license_manager),
) -> dict:
    """Return workspace, plan, billing, device quota, and MCP summary for /portal."""
    settings = get_settings()
    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Tenant not found")

    routing = build_routing_info(
        tenant.slug,
        tenant.name,
        settings,
        request_base_url=str(request.base_url),
    )

    total_nodes = (
        await session.execute(
            select(func.count())
            .select_from(Node)
            .join(ClientGroup, Node.group_id == ClientGroup.id)
            .where(ClientGroup.tenant_id == tenant_id)
        )
    ).scalar_one()
    online_nodes = (
        await session.execute(
            select(func.count())
            .select_from(Node)
            .join(ClientGroup, Node.group_id == ClientGroup.id)
            .where(ClientGroup.tenant_id == tenant_id, Node.status == "ONLINE")
        )
    ).scalar_one()
    groups_count = (
        await session.execute(
            select(func.count())
            .select_from(ClientGroup)
            .where(ClientGroup.tenant_id == tenant_id)
        )
    ).scalar_one()
    active_agent_tokens = (
        await session.execute(
            select(func.count())
            .select_from(AgentEnrollmentToken)
            .where(
                AgentEnrollmentToken.tenant_id == tenant_id,
                AgentEnrollmentToken.revoked_at.is_(None),
            )
        )
    ).scalar_one()

    subscription = await billing_repo.get_subscription_for_tenant(session, tenant_id)
    tier_order = {"home": 0, "power": 1, "team": 2, "enterprise": 3}
    plans = []
    for product_id, plan in settings.stripe_product_plans.items():
        if not isinstance(plan, dict) or not plan.get("price_id"):
            continue
        plans.append(
            {
                "product_id": product_id,
                "tier": plan.get("tier"),
                "max_nodes": plan.get("max_nodes"),
                "features": plan.get("features", []),
                "annual_available": bool(plan.get("annual_price_id")),
            }
        )
    plans.sort(key=lambda p: tier_order.get(str(p.get("tier") or ""), 99))

    return {
        "principal": {
            "label": principal.label,
            "role": principal.role.value,
            "tenant_id": principal.tenant_id,
            "group_id": principal.group_id,
        },
        "tenant": {
            "id": tenant.id,
            "slug": tenant.slug,
            "name": tenant.name,
            "mode": routing["mode"],
            "vanity_subdomain_url": routing["vanity_subdomain_url"],
            "mcp_endpoint": routing["mcp_endpoint"],
        },
        "license": {
            "active_tier": lm.claims.get("tier") or "community",
            "customer_name": lm.claims.get("customer_name") or tenant.name,
            "max_nodes": lm.max_nodes,
            "current_nodes_count": total_nodes,
            "is_unlimited": lm.is_unlimited,
            "expires_at": lm.claims.get("exp"),
            "enterprise_features": lm.enterprise_entitlements(),
        },
        "fleet": {
            "total_nodes": total_nodes,
            "online_nodes": online_nodes,
            "groups_count": groups_count,
            "active_agent_tokens": active_agent_tokens,
        },
        "billing": {
            "stripe_configured": bool(settings.stripe_secret_key and plans),
            "has_subscription": subscription is not None,
            "subscription_status": subscription.status if subscription else None,
            "plans": plans,
        },
    }


class DeleteAccountRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)


@router.delete("/auth/account")
async def delete_own_account(
    body: DeleteAccountRequest,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(authenticate),
) -> dict:
    """Self-service in-app account deletion (required by Apple App Store & Google Play)."""
    from hub.models import ApiToken

    accounts = list(
        (
            await session.execute(
                select(UserAccount).where(
                    UserAccount.tenant_id == tenant_id,
                    UserAccount.is_active.is_(True),
                )
            )
        ).scalars()
    )
    # Match principal label (`portal:<email>` or `<email>`) or password-verified owner account
    candidate_email = principal.label
    if ":" in candidate_email:
        candidate_email = candidate_email.split(":", 1)[1].strip().lower()
    account = next(
        (a for a in accounts if a.email.lower() == candidate_email),
        None,
    )
    if account is None:
        for a in accounts:
            if verify_password(body.password, a.password_hash):
                account = a
                break
    if account is None or not verify_password(body.password, account.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid password. Please confirm your current password to delete your account.",
        )

    now = datetime.now(timezone.utc)
    # Revoke all API tokens issued for this user
    user_tokens = list(
        (
            await session.execute(
                select(ApiToken).where(
                    ApiToken.tenant_id == tenant_id,
                    ApiToken.revoked_at.is_(None),
                )
            )
        ).scalars()
    )
    for tok in user_tokens:
        if (
            (tok.created_by and tok.created_by.lower() == account.email.lower())
            or (tok.name and account.email.lower() in tok.name.lower())
            or len(accounts) == 1
        ):
            tok.revoked_at = now

    email = account.email
    await remote_repo.append_audit(
        session,
        tenant_id=tenant_id,
        actor=email,
        action="account.deleted",
        target_type="user_account",
        target_id=account.id,
        details={"email": email},
    )
    await session.delete(account)
    await session.commit()
    return {"deleted": True, "email": email}

