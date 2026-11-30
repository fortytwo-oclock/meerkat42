"""First-party authentication: Google/Apple OAuth PKCE, Email Magic Links + 6-digit OTP,
WebAuthn Passkeys, per-user TOTP Authenticator 2FA, hardened Email+Password, HttpOnly
session cookies, mobile browser handoff, and portal summary."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlparse

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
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
    is_platform_admin,
)
from hub.first_party_auth import (
    FirstPartyAuthError,
    build_apple_authorize_url,
    build_google_authorize_url,
    build_totp_uri,
    check_rate_limit,
    clear_session_cookie,
    consume_recovery_code,
    encrypt_secret,
    exchange_apple_code,
    exchange_google_code,
    generate_recovery_codes,
    generate_totp_secret,
    is_apple_signin_configured,
    is_google_oauth_configured,
    passkey_login_options,
    passkey_registration_options,
    passkey_verify_login,
    passkey_verify_registration,
    pkce_challenge,
    resolve_webauthn_rp,
    set_session_cookie,
    sha256_hex,
    transient_pop,
    transient_set,
    verify_user_totp_code,
)
from hub.license_manager import LicenseManager
from hub.models import (
    AgentEnrollmentToken,
    ApiToken,
    AuthChallenge,
    ClientGroup,
    Node,
    Role,
    Tenant,
    UserAccount,
    UserIdentity,
    UserPasskey,
)
from hub.repositories import billing as billing_repo
from hub.repositories import remote as remote_repo
from hub.repositories import tokens as tokens_repo
from hub.tenant_routing import build_routing_info

router = APIRouter()

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SLUG_CLEAN_RE = re.compile(r"[^a-z0-9]+")
_DUMMY_SCRYPT_SALT = b"omk-timing-salt!"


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


def _dummy_password_work(password: str) -> None:
    """Constant-time work factor when an email is unknown to prevent timing enumeration."""
    hashlib.scrypt(
        password.encode("utf-8"), salt=_DUMMY_SCRYPT_SALT, n=2**14, r=8, p=1, dklen=32
    )


def _normalize_email(raw: str) -> str:
    email = raw.strip().lower()
    if not _EMAIL_RE.match(email) or len(email) > 254:
        raise HTTPException(status_code=422, detail="Please enter a valid email address.")
    return email


def _client_ip(request: Request) -> str:
    xff = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if xff:
        return xff[:64]
    return (request.client.host if request.client else "unknown")[:64]


def _public_origin(request: Request) -> str:
    settings = get_settings()
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
    if host:
        return f"{proto}://{host}".rstrip("/")
    return (settings.cloud_primary_url or str(request.base_url)).rstrip("/")


async def _allocate_tenant_slug(session: AsyncSession, seed: str) -> str:
    base = _SLUG_CLEAN_RE.sub("-", seed.strip().lower()).strip("-")[:40]
    if len(base) < 3:
        base = "fleet"
    reserved = {"app", "api", "www", "mail", "docs", "status", "admin", "portal", "default", "remote"}
    candidate = f"{base}-hq" if base in reserved else base
    for _ in range(10):
        existing = (
            await session.execute(select(Tenant.id).where(Tenant.slug == candidate))
        ).scalar_one_or_none()
        if existing is None:
            return candidate
        candidate = f"{base[:32]}-{secrets.token_hex(3)}"
    return f"fleet-{secrets.token_hex(5)}"


async def _resolve_principal_account(
    session: AsyncSession,
    principal: Principal,
) -> UserAccount | None:
    if principal.user_account_id:
        acct = (
            await session.execute(
                select(UserAccount).where(
                    UserAccount.id == principal.user_account_id,
                    UserAccount.tenant_id == principal.tenant_id,
                    UserAccount.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if acct is not None:
            return acct

    candidate = (principal.label or "").strip()
    if ":" in candidate:
        candidate = candidate.split(":", 1)[1].strip().lower()
    if "@" in candidate:
        return (
            await session.execute(
                select(UserAccount).where(
                    UserAccount.tenant_id == principal.tenant_id,
                    UserAccount.email == candidate,
                    UserAccount.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
    return None


async def _provision_or_link_account(
    session: AsyncSession,
    *,
    email: str,
    display_name: str = "",
    workspace_name: str | None = None,
    provider: str | None = None,
    provider_subject: str | None = None,
    email_verified: bool = True,
) -> tuple[UserAccount, Tenant, bool]:
    """Resolve an existing UserAccount (by OAuth identity or verified email) or
    auto-provision a fresh isolated Tenant + Default Group + Owner UserAccount."""
    now = datetime.now(timezone.utc)
    clean_email = _normalize_email(email)
    account: UserAccount | None = None
    is_new_user = False

    if provider and provider_subject:
        ident = (
            await session.execute(
                select(UserIdentity).where(
                    UserIdentity.provider == provider,
                    UserIdentity.provider_subject == provider_subject,
                )
            )
        ).scalar_one_or_none()
        if ident is not None:
            account = await session.get(UserAccount, ident.user_account_id)

    if account is None:
        by_email = (
            await session.execute(
                select(UserAccount).where(UserAccount.email == clean_email)
            )
        ).scalar_one_or_none()
        if by_email is not None:
            if provider and not email_verified:
                raise HTTPException(
                    status_code=403,
                    detail="Please verify your email address before linking this sign-in method.",
                )
            account = by_email

    if account is None:
        is_new_user = True
        local_part = clean_email.split("@", 1)[0]
        resolved_name = (display_name or local_part).strip()[:200] or local_part
        resolved_ws = (workspace_name or f"{resolved_name}'s Workspace").strip()[:200]
        slug = await _allocate_tenant_slug(session, workspace_name or local_part)

        tenant = Tenant(slug=slug, name=resolved_ws, is_active=True)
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
            email=clean_email,
            display_name=resolved_name,
            # Unusable high-entropy password for passwordless/OAuth-first accounts
            password_hash=hash_password(secrets.token_urlsafe(32)),
            role=Role.OWNER,
            is_active=True,
            email_verified_at=now if email_verified else None,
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
        if email_verified and account.email_verified_at is None:
            account.email_verified_at = now
        if display_name and not account.display_name:
            account.display_name = display_name.strip()[:200]

    if provider and provider_subject:
        existing_ident = (
            await session.execute(
                select(UserIdentity).where(
                    UserIdentity.provider == provider,
                    UserIdentity.provider_subject == provider_subject,
                )
            )
        ).scalar_one_or_none()
        if existing_ident is None:
            session.add(
                UserIdentity(
                    user_account_id=account.id,
                    provider=provider,
                    provider_subject=provider_subject,
                    email=clean_email,
                )
            )
            await session.flush()

    return account, tenant, is_new_user


async def _issue_user_session(
    session: AsyncSession,
    *,
    account: UserAccount,
    tenant: Tenant,
    request: Request,
    response: Response | None,
    background: BackgroundTasks | None,
    source: str,
    is_new_user: bool = False,
) -> dict:
    """Mint a user-bound ApiToken (with TTL), set HttpOnly cookie, audit, and return session payload."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(days=max(1, int(settings.session_ttl_days)))
    role = Role(account.role) if not isinstance(account.role, Role) else account.role

    tok, raw_token = await tokens_repo.create(
        session,
        tenant_id=tenant.id,
        name=f"{source}:{account.email}",
        role=role,
        group_id=None,
        created_by=account.email,
        user_account_id=account.id,
        expires_at=expires_at,
    )
    await remote_repo.append_audit(
        session,
        tenant_id=tenant.id,
        actor=account.email,
        action=f"account.{source}_register" if is_new_user else f"account.{source}_login",
        target_type="user_account",
        target_id=account.id,
        details={"token_id": tok.id, "source": source},
    )
    await session.commit()

    if response is not None:
        set_session_cookie(response, raw_token, request)

    if is_new_user and background is not None:
        portal_url = f"{settings.cloud_primary_url.rstrip('/')}/portal"
        background.add_task(
            send_transactional_email,
            to_email=account.email,
            subject="Welcome to OpenMeerkat — Your Workspace Is Ready",
            body=(
                f"Hi {account.display_name},\n\n"
                f"Your OpenMeerkat workspace '{tenant.name}' ({tenant.slug}) is ready.\n\n"
                f"Open your Customer Portal to add your first device or manage security settings:\n"
                f"{portal_url}\n\n"
                "Always on lookout,\nThe OpenMeerkat Team\n"
            ),
            settings=settings,
        )

    return {
        "token": raw_token,
        "email": account.email,
        "display_name": account.display_name,
        "is_new_user": is_new_user,
        "totp_enabled": account.totp_enabled_at is not None,
        "principal": {
            "label": tok.name,
            "role": role.value,
            "tenant_id": tenant.id,
            "group_id": None,
            "user_account_id": account.id,
        },
        "tenant": {
            "id": tenant.id,
            "slug": tenant.slug,
            "name": tenant.name,
        },
    }


# ---------------------------------------------------------------------------
# Discovery & Current Principal
# ---------------------------------------------------------------------------

@router.get("/auth/providers")
async def list_auth_providers() -> dict:
    """Public discovery endpoint telling web & native apps which first-party auth methods are active."""
    settings = get_settings()
    return {
        "google_enabled": is_google_oauth_configured(settings),
        "apple_enabled": is_apple_signin_configured(settings),
        "magic_link_enabled": bool(settings.auth_magic_link_enabled),
        "email_otp_enabled": bool(settings.auth_magic_link_enabled),
        "passkeys_enabled": bool(settings.auth_passkeys_enabled),
        "totp_enabled": True,
        "password_auth_enabled": True,
        "mobile_browser_auth_enabled": True,
    }


@router.get("/auth/me")
async def current_principal(
    principal: Principal = Depends(authenticate),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Return authenticated identity, account security state, and platform-admin flag."""
    account = await _resolve_principal_account(session, principal)
    passkey_count = 0
    identities: list[str] = []
    if account is not None:
        passkey_count = int(
            (
                await session.execute(
                    select(func.count())
                    .select_from(UserPasskey)
                    .where(UserPasskey.user_account_id == account.id)
                )
            ).scalar_one()
        )
        identities = list(
            (
                await session.execute(
                    select(UserIdentity.provider).where(
                        UserIdentity.user_account_id == account.id
                    )
                )
            ).scalars()
        )

    return {
        "label": principal.label,
        "role": principal.role.value,
        "tenant_id": principal.tenant_id,
        "group_id": principal.group_id,
        "user_account_id": account.id if account else principal.user_account_id,
        "email": account.email if account else None,
        "display_name": account.display_name if account else None,
        "email_verified": bool(account and account.email_verified_at is not None),
        "totp_enabled": bool(account and account.totp_enabled_at is not None),
        "passkey_count": passkey_count,
        "linked_providers": sorted(set(identities)),
        "is_platform_admin": await is_platform_admin(principal, session),
    }


@router.post("/auth/logout")
async def logout_session(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(authenticate),
) -> dict:
    """Revoke the current session ApiToken (if applicable) and clear the HttpOnly cookie."""
    if principal.token_id:
        await tokens_repo.revoke(session, principal.tenant_id, principal.token_id)
        await session.commit()
    clear_session_cookie(response, request)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Email + Password Registration, Login & Password Reset
# ---------------------------------------------------------------------------

class RegisterRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=8, max_length=128)
    workspace_name: str | None = Field(default=None, max_length=200)
    display_name: str | None = Field(default=None, max_length=200)


class LoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=1, max_length=128)


@router.post("/auth/register", status_code=status.HTTP_201_CREATED)
async def register_account(
    body: RegisterRequest,
    request: Request,
    response: Response,
    background: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Create a self-service account with an isolated Tenant and HttpOnly session cookie."""
    email = _normalize_email(body.email)
    await check_rate_limit(f"reg:ip:{_client_ip(request)}", limit=15, window_seconds=300)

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

    session.add(
        ClientGroup(
            tenant_id=tenant.id,
            slug="default",
            name="Default",
            description="Default device group",
        )
    )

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
    await session.flush()

    return await _issue_user_session(
        session,
        account=account,
        tenant=tenant,
        request=request,
        response=response,
        background=background,
        source="portal",
        is_new_user=True,
    )


@router.post("/auth/login")
async def login_account(
    body: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Authenticate an email + password account. If per-user TOTP 2FA is enabled,
    returns an mfa_stepup challenge instead of issuing a session immediately."""
    email = _normalize_email(body.email)
    ip = _client_ip(request)
    await check_rate_limit(f"login:email:{email}", limit=10, window_seconds=300)
    await check_rate_limit(f"login:ip:{ip}", limit=30, window_seconds=300)

    account = (
        await session.execute(select(UserAccount).where(UserAccount.email == email))
    ).scalar_one_or_none()
    if account is None:
        _dummy_password_work(body.password)
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    if not verify_password(body.password, account.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    if not account.is_active:
        raise HTTPException(status_code=403, detail="Account is disabled.")

    tenant = await session.get(Tenant, account.tenant_id)
    if tenant is None or not tenant.is_active:
        raise HTTPException(status_code=403, detail="Workspace is inactive.")

    # If Authenticator App 2FA is enabled, require TOTP / recovery-code step-up
    if account.totp_enabled_at is not None and account.totp_secret_encrypted:
        raw_mfa = secrets.token_urlsafe(32)
        challenge = AuthChallenge(
            purpose="mfa_stepup",
            email=account.email,
            user_account_id=account.id,
            token_hash=sha256_hex(raw_mfa),
            code_hash=None,
            attempts=0,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
            ip_address=ip,
        )
        session.add(challenge)
        await session.commit()
        return {
            "mfa_required": True,
            "mfa_token": raw_mfa,
            "email": account.email,
            "methods": ["totp", "recovery_code"],
        }

    account.last_login_at = datetime.now(timezone.utc)
    return await _issue_user_session(
        session,
        account=account,
        tenant=tenant,
        request=request,
        response=None if response is None else response,
        background=None,
        source="portal",
        is_new_user=False,
    )


class PasswordResetStartRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)


class PasswordResetConfirmRequest(BaseModel):
    email: str | None = Field(default=None, max_length=255)
    code: str | None = Field(default=None, max_length=16)
    token: str | None = Field(default=None, max_length=256)
    new_password: str = Field(min_length=8, max_length=128)


@router.post("/auth/password-reset/start")
async def start_password_reset(
    body: PasswordResetStartRequest,
    request: Request,
    background: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Send a password reset code & link via Mailflare (always returns ok to prevent enumeration)."""
    email = _normalize_email(body.email)
    ip = _client_ip(request)
    await check_rate_limit(f"pwreset:email:{email}", limit=5, window_seconds=300)
    await check_rate_limit(f"pwreset:ip:{ip}", limit=15, window_seconds=300)

    account = (
        await session.execute(select(UserAccount).where(UserAccount.email == email))
    ).scalar_one_or_none()
    if account is not None and account.is_active:
        raw_token = secrets.token_urlsafe(32)
        code = f"{secrets.randbelow(1_000_000):06d}"
        session.add(
            AuthChallenge(
                purpose="password_reset",
                email=email,
                user_account_id=account.id,
                token_hash=sha256_hex(raw_token),
                code_hash=sha256_hex(f"pwreset:{email}:{code}"),
                attempts=0,
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
                ip_address=ip,
            )
        )
        await session.commit()
        settings = get_settings()
        origin = _public_origin(request)
        reset_url = f"{origin}/login?reset_token={quote(raw_token)}"
        background.add_task(
            send_transactional_email,
            to_email=email,
            subject=f"OpenMeerkat Password Reset Code: {code}",
            body=(
                f"Use this 6-digit code to reset your OpenMeerkat password:\n\n"
                f"    {code}\n\n"
                f"Or open this link (valid for 15 minutes):\n{reset_url}\n\n"
                "If you didn't request this, you can safely ignore this email.\n"
            ),
            settings=settings,
        )
    return {"ok": True}


@router.post("/auth/password-reset/confirm")
async def confirm_password_reset(
    body: PasswordResetConfirmRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    await check_rate_limit(f"pwreset-v:ip:{_client_ip(request)}", limit=15, window_seconds=300)
    now = datetime.now(timezone.utc)
    challenge: AuthChallenge | None = None

    if body.token:
        challenge = (
            await session.execute(
                select(AuthChallenge).where(
                    AuthChallenge.purpose == "password_reset",
                    AuthChallenge.token_hash == sha256_hex(body.token.strip()),
                    AuthChallenge.consumed_at.is_(None),
                )
            )
        ).scalar_one_or_none()
    elif body.email and body.code:
        email = _normalize_email(body.email)
        clean_code = "".join(ch for ch in body.code if ch.isdigit())
        candidates = list(
            (
                await session.execute(
                    select(AuthChallenge)
                    .where(
                        AuthChallenge.purpose == "password_reset",
                        AuthChallenge.email == email,
                        AuthChallenge.consumed_at.is_(None),
                    )
                    .order_by(AuthChallenge.created_at.desc())
                    .limit(3)
                )
            ).scalars()
        )
        expected = sha256_hex(f"pwreset:{email}:{clean_code}")
        for cand in candidates:
            if cand.attempts >= 5:
                continue
            if cand.code_hash and hmac.compare_digest(cand.code_hash, expected):
                challenge = cand
                break
            cand.attempts += 1
        if challenge is None:
            await session.commit()

    if challenge is None:
        raise HTTPException(status_code=400, detail="Invalid or expired password reset code.")
    exp = challenge.expires_at if challenge.expires_at.tzinfo else challenge.expires_at.replace(tzinfo=timezone.utc)
    if exp <= now or challenge.attempts >= 5:
        raise HTTPException(status_code=400, detail="Password reset code has expired.")

    account = await session.get(UserAccount, challenge.user_account_id) if challenge.user_account_id else None
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found.")

    challenge.consumed_at = now
    account.password_hash = hash_password(body.new_password)
    if account.email_verified_at is None:
        account.email_verified_at = now

    # Revoke existing user session tokens on password reset
    toks = list(
        (
            await session.execute(
                select(ApiToken).where(
                    ApiToken.user_account_id == account.id,
                    ApiToken.revoked_at.is_(None),
                )
            )
        ).scalars()
    )
    for t in toks:
        t.revoked_at = now

    await session.commit()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Passwordless Email Magic Link + 6-Digit Email OTP (via Mailflare)
# ---------------------------------------------------------------------------

class MagicStartRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    workspace_name: str | None = Field(default=None, max_length=200)
    display_name: str | None = Field(default=None, max_length=200)
    mobile_state: str | None = Field(default=None, max_length=128)


class MagicVerifyRequest(BaseModel):
    token: str | None = Field(default=None, max_length=256)
    email: str | None = Field(default=None, max_length=255)
    code: str | None = Field(default=None, max_length=16)
    workspace_name: str | None = Field(default=None, max_length=200)
    display_name: str | None = Field(default=None, max_length=200)


@router.post("/auth/magic/start")
async def start_magic_login(
    body: MagicStartRequest,
    request: Request,
    background: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Send ONE Mailflare email containing both a 1-click Magic Link and a 6-digit OTP code."""
    settings = get_settings()
    if not settings.auth_magic_link_enabled:
        raise HTTPException(status_code=403, detail="Email magic link sign-in is disabled.")

    email = _normalize_email(body.email)
    ip = _client_ip(request)
    await check_rate_limit(f"magic:email:{email}", limit=6, window_seconds=300)
    await check_rate_limit(f"magic:ip:{ip}", limit=20, window_seconds=300)

    raw_token = secrets.token_urlsafe(32)
    code = f"{secrets.randbelow(1_000_000):06d}"
    existing = (
        await session.execute(select(UserAccount).where(UserAccount.email == email))
    ).scalar_one_or_none()

    session.add(
        AuthChallenge(
            purpose="magic_login",
            email=email,
            user_account_id=existing.id if existing else None,
            token_hash=sha256_hex(raw_token),
            code_hash=sha256_hex(f"magic:{email}:{code}"),
            attempts=0,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
            ip_address=ip,
        )
    )
    await session.commit()

    origin = _public_origin(request)
    if body.mobile_state:
        magic_url = f"{origin}/auth/mobile?state={quote(body.mobile_state)}&magic_token={quote(raw_token)}"
    else:
        magic_url = f"{origin}/login?magic_token={quote(raw_token)}"

    app_label = "Meerkat Circle" if "meerkatcircle" in origin.lower() else "OpenMeerkat"
    background.add_task(
        send_transactional_email,
        to_email=email,
        subject=f"Your {app_label} Sign-In Code: {code}",
        body=(
            f"Enter this 6-digit code to sign in to {app_label}:\n\n"
            f"    {code}\n\n"
            f"Or click this 1-click magic link (valid for 10 minutes):\n"
            f"{magic_url}\n\n"
            "If you didn't request this sign-in, you can safely ignore this email.\n"
        ),
        settings=settings,
    )
    return {"ok": True, "email": email, "expires_in_seconds": 600}


@router.post("/auth/magic/verify")
async def verify_magic_login(
    body: MagicVerifyRequest,
    request: Request,
    response: Response,
    background: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Verify either a clicked Magic Link token or a 6-digit Email OTP code."""
    ip = _client_ip(request)
    await check_rate_limit(f"magic-v:ip:{ip}", limit=20, window_seconds=300)
    now = datetime.now(timezone.utc)
    challenge: AuthChallenge | None = None

    if body.token:
        challenge = (
            await session.execute(
                select(AuthChallenge).where(
                    AuthChallenge.purpose == "magic_login",
                    AuthChallenge.token_hash == sha256_hex(body.token.strip()),
                    AuthChallenge.consumed_at.is_(None),
                )
            )
        ).scalar_one_or_none()
    elif body.email and body.code:
        email = _normalize_email(body.email)
        await check_rate_limit(f"magic-v:email:{email}", limit=10, window_seconds=300)
        clean_code = "".join(ch for ch in body.code if ch.isdigit())
        if len(clean_code) != 6:
            raise HTTPException(status_code=400, detail="Please enter the 6-digit code from your email.")
        expected = sha256_hex(f"magic:{email}:{clean_code}")
        candidates = list(
            (
                await session.execute(
                    select(AuthChallenge)
                    .where(
                        AuthChallenge.purpose == "magic_login",
                        AuthChallenge.email == email,
                        AuthChallenge.consumed_at.is_(None),
                    )
                    .order_by(AuthChallenge.created_at.desc())
                    .limit(3)
                )
            ).scalars()
        )
        for cand in candidates:
            if cand.attempts >= 5:
                continue
            if cand.code_hash and hmac.compare_digest(cand.code_hash, expected):
                challenge = cand
                break
            cand.attempts += 1
        if challenge is None:
            await session.commit()
    else:
        raise HTTPException(status_code=422, detail="Provide either a magic link token or email + 6-digit code.")

    if challenge is None:
        raise HTTPException(status_code=401, detail="Invalid or expired sign-in link/code.")
    exp = challenge.expires_at if challenge.expires_at.tzinfo else challenge.expires_at.replace(tzinfo=timezone.utc)
    if exp <= now or challenge.attempts >= 5:
        raise HTTPException(status_code=401, detail="This sign-in link/code has expired. Please request a new one.")

    challenge.consumed_at = now
    account, tenant, is_new = await _provision_or_link_account(
        session,
        email=challenge.email,
        display_name=body.display_name or "",
        workspace_name=body.workspace_name,
        email_verified=True,
    )
    return await _issue_user_session(
        session,
        account=account,
        tenant=tenant,
        request=request,
        response=response,
        background=background,
        source="magic",
        is_new_user=is_new,
    )


# ---------------------------------------------------------------------------
# First-Party Google & Apple OAuth 2.0 / OIDC PKCE
# ---------------------------------------------------------------------------

_ALLOWED_RETURN_HOSTS = {
    "app.openmeerkat.com",
    "openmeerkat.com",
    "meerkatcircle.app",
    "www.meerkatcircle.app",
    "meerkatcircle.com",
    "circle.openmeerkat.com",
    "localhost",
    "127.0.0.1",
}


def _sanitize_return_path(raw: str | None, fallback: str = "/portal") -> str:
    if not raw:
        return fallback
    val = raw.strip()
    if val.startswith("/") and not val.startswith("//"):
        return val
    parsed = urlparse(val)
    host = (parsed.hostname or "").lower()
    if host in _ALLOWED_RETURN_HOSTS and parsed.scheme in {"https", "http"}:
        if parsed.scheme == "http" and host not in {"localhost", "127.0.0.1"}:
            return fallback
        return val
    return fallback


@router.get("/auth/oauth/{provider}/start")
async def start_first_party_oauth(
    provider: str,
    request: Request,
    return_to: str | None = None,
    mobile_state: str | None = None,
) -> RedirectResponse:
    """Redirect browser to Google or Apple OIDC authorize endpoint with PKCE + state + nonce."""
    settings = get_settings()
    prov = provider.strip().lower()
    if prov == "google":
        if not is_google_oauth_configured(settings):
            raise HTTPException(status_code=503, detail="Google Sign-In is not configured on this Hub.")
    elif prov == "apple":
        if not is_apple_signin_configured(settings):
            raise HTTPException(status_code=503, detail="Sign in with Apple is not configured on this Hub.")
    else:
        raise HTTPException(status_code=404, detail="Unsupported OAuth provider.")

    origin = _public_origin(request)
    redirect_uri = f"{origin}/api/v1/auth/oauth/{prov}/callback"
    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)

    default_return = "/" if "meerkatcircle" in origin.lower() else "/portal"
    safe_return = _sanitize_return_path(return_to, fallback=default_return)

    await transient_set(
        "oauth",
        state,
        {
            "provider": prov,
            "code_verifier": verifier,
            "nonce": nonce,
            "redirect_uri": redirect_uri,
            "return_to": safe_return,
            "mobile_state": (mobile_state or "").strip(),
            "origin": origin,
        },
        ttl_seconds=600,
    )

    if prov == "google":
        auth_url = build_google_authorize_url(
            settings,
            redirect_uri=redirect_uri,
            state=state,
            code_challenge=pkce_challenge(verifier),
            nonce=nonce,
        )
    else:
        auth_url = build_apple_authorize_url(
            settings,
            redirect_uri=redirect_uri,
            state=state,
            nonce=nonce,
        )
    return RedirectResponse(url=auth_url, status_code=302)


async def _handle_oauth_callback(
    *,
    provider: str,
    code: str,
    state: str,
    user_name_hint: str,
    request: Request,
    background: BackgroundTasks,
    session: AsyncSession,
) -> RedirectResponse:
    settings = get_settings()
    prov = provider.strip().lower()
    saved = await transient_pop("oauth", state)
    if not saved or saved.get("provider") != prov:
        raise HTTPException(status_code=400, detail="OAuth sign-in session expired. Please try again.")

    try:
        if prov == "google":
            verified = await exchange_google_code(
                settings,
                code=code,
                redirect_uri=saved["redirect_uri"],
                code_verifier=saved["code_verifier"],
                expected_nonce=saved["nonce"],
            )
        elif prov == "apple":
            verified = await exchange_apple_code(
                settings,
                code=code,
                redirect_uri=saved["redirect_uri"],
                expected_nonce=saved["nonce"],
                user_name_hint=user_name_hint,
            )
        else:
            raise FirstPartyAuthError("Unsupported provider")
    except FirstPartyAuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    account, tenant, is_new = await _provision_or_link_account(
        session,
        email=verified.email,
        display_name=verified.display_name,
        provider=verified.provider,
        provider_subject=verified.subject,
        email_verified=verified.email_verified,
    )

    mobile_state = str(saved.get("mobile_state") or "").strip()
    target_url = str(saved.get("return_to") or "/portal")
    if mobile_state:
        target_url = f"/auth/mobile?state={quote(mobile_state)}&oauth_ok=1"

    redirect = RedirectResponse(url=target_url, status_code=302)
    await _issue_user_session(
        session,
        account=account,
        tenant=tenant,
        request=request,
        response=redirect,
        background=background,
        source=prov,
        is_new_user=is_new,
    )
    return redirect


@router.get("/auth/oauth/{provider}/callback")
async def oauth_callback_get(
    provider: str,
    request: Request,
    background: BackgroundTasks,
    code: str = "",
    state: str = "",
    error: str = "",
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    if error:
        return RedirectResponse(url=f"/login?oauth_error={quote(error)}", status_code=302)
    if not code or not state:
        raise HTTPException(status_code=400, detail="Missing OAuth code or state.")
    return await _handle_oauth_callback(
        provider=provider,
        code=code,
        state=state,
        user_name_hint="",
        request=request,
        background=background,
        session=session,
    )


@router.post("/auth/oauth/{provider}/callback")
async def oauth_callback_post(
    provider: str,
    request: Request,
    background: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    """Handle Apple Sign-In application/x-www-form-urlencoded form_post callbacks cleanly."""
    from urllib.parse import parse_qs

    raw_body = (await request.body()).decode("utf-8", errors="replace")
    parsed = parse_qs(raw_body, keep_blank_values=True)

    def _first(key: str) -> str:
        vals = parsed.get(key)
        return str(vals[0]) if vals else ""

    error = _first("error")
    if error:
        return RedirectResponse(url=f"/login?oauth_error={quote(error)}", status_code=303)
    code = _first("code")
    state = _first("state")
    name_hint = ""
    raw_user = _first("user")
    if raw_user:
        try:
            u = json.loads(raw_user)
            nm = u.get("name") or {}
            name_hint = f"{nm.get('firstName', '')} {nm.get('lastName', '')}".strip()
        except Exception:
            pass
    if not code or not state:
        raise HTTPException(status_code=400, detail="Missing OAuth code or state.")
    redirect = await _handle_oauth_callback(
        provider=provider,
        code=code,
        state=state,
        user_name_hint=name_hint,
        request=request,
        background=background,
        session=session,
    )
    redirect.status_code = 303
    return redirect


# ---------------------------------------------------------------------------
# WebAuthn / Passkeys (Face ID, Touch ID, Windows Hello, YubiKey)
# ---------------------------------------------------------------------------

class PasskeyRegisterVerifyRequest(BaseModel):
    challenge_id: str = Field(min_length=12, max_length=128)
    credential: dict
    label: str | None = Field(default="Passkey", max_length=200)


class PasskeyLoginOptionsRequest(BaseModel):
    email: str | None = Field(default=None, max_length=255)


class PasskeyLoginVerifyRequest(BaseModel):
    challenge_id: str = Field(min_length=12, max_length=128)
    credential: dict


@router.get("/auth/passkeys")
async def list_passkeys(
    principal: Principal = Depends(authenticate),
    session: AsyncSession = Depends(get_session),
) -> dict:
    account = await _resolve_principal_account(session, principal)
    if account is None:
        return {"passkeys": []}
    rows = list(
        (
            await session.execute(
                select(UserPasskey)
                .where(UserPasskey.user_account_id == account.id)
                .order_by(UserPasskey.created_at.desc())
            )
        ).scalars()
    )
    return {
        "passkeys": [
            {
                "id": p.id,
                "label": p.label,
                "transports": p.transports or [],
                "created_at": p.created_at.isoformat() if p.created_at else None,
                "last_used_at": p.last_used_at.isoformat() if p.last_used_at else None,
            }
            for p in rows
        ]
    }


@router.delete("/auth/passkeys/{passkey_id}")
async def delete_passkey(
    passkey_id: str,
    principal: Principal = Depends(authenticate),
    session: AsyncSession = Depends(get_session),
) -> dict:
    account = await _resolve_principal_account(session, principal)
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    pk = (
        await session.execute(
            select(UserPasskey).where(
                UserPasskey.id == passkey_id,
                UserPasskey.user_account_id == account.id,
            )
        )
    ).scalar_one_or_none()
    if pk is None:
        raise HTTPException(status_code=404, detail="Passkey not found.")
    await session.delete(pk)
    await session.commit()
    return {"deleted": passkey_id}


@router.post("/auth/passkey/register/options")
async def passkey_register_options_route(
    request: Request,
    principal: Principal = Depends(authenticate),
    session: AsyncSession = Depends(get_session),
) -> dict:
    account = await _resolve_principal_account(session, principal)
    if account is None:
        raise HTTPException(status_code=400, detail="Sign in with a user account before adding a passkey.")

    rp_id, rp_name, expected_origin = resolve_webauthn_rp(request)
    existing_ids = list(
        (
            await session.execute(
                select(UserPasskey.credential_id).where(UserPasskey.user_account_id == account.id)
            )
        ).scalars()
    )
    options, challenge_b64 = passkey_registration_options(
        rp_id=rp_id,
        rp_name=rp_name,
        user_id=account.id,
        user_email=account.email,
        user_display_name=account.display_name,
        exclude_credential_ids=existing_ids,
    )
    challenge_id = secrets.token_urlsafe(24)
    await transient_set(
        "webauthn_reg",
        challenge_id,
        {
            "user_account_id": account.id,
            "challenge": challenge_b64,
            "rp_id": rp_id,
            "origin": expected_origin,
        },
        ttl_seconds=300,
    )
    return {"challenge_id": challenge_id, "options": options}


@router.post("/auth/passkey/register/verify")
async def passkey_register_verify_route(
    body: PasskeyRegisterVerifyRequest,
    principal: Principal = Depends(authenticate),
    session: AsyncSession = Depends(get_session),
) -> dict:
    account = await _resolve_principal_account(session, principal)
    if account is None:
        raise HTTPException(status_code=401, detail="Account required.")
    saved = await transient_pop("webauthn_reg", body.challenge_id)
    if not saved or saved.get("user_account_id") != account.id:
        raise HTTPException(status_code=400, detail="Passkey registration challenge expired.")

    try:
        verified = passkey_verify_registration(
            credential=body.credential,
            expected_challenge_b64=saved["challenge"],
            expected_rp_id=saved["rp_id"],
            expected_origin=saved["origin"],
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Passkey verification failed: {exc}") from exc

    transports = []
    resp_obj = body.credential.get("response") if isinstance(body.credential, dict) else None
    if isinstance(resp_obj, dict) and isinstance(resp_obj.get("transports"), list):
        transports = [str(t) for t in resp_obj["transports"][:8]]

    pk = UserPasskey(
        user_account_id=account.id,
        credential_id=verified["credential_id"],
        public_key_b64=verified["public_key_b64"],
        sign_count=verified["sign_count"],
        transports=transports,
        aaguid=verified["aaguid"],
        label=(body.label or "Passkey").strip()[:200] or "Passkey",
    )
    session.add(pk)
    await remote_repo.append_audit(
        session,
        tenant_id=account.tenant_id,
        actor=account.email,
        action="account.passkey_added",
        target_type="user_passkey",
        target_id=pk.id,
        details={"label": pk.label},
    )
    await session.commit()
    return {"id": pk.id, "label": pk.label, "created_at": pk.created_at.isoformat()}


@router.post("/auth/passkey/login/options")
async def passkey_login_options_route(
    request: Request,
    body: PasskeyLoginOptionsRequest | None = None,
    session: AsyncSession = Depends(get_session),
) -> dict:
    await check_rate_limit(f"pk-opt:ip:{_client_ip(request)}", limit=30, window_seconds=300)
    rp_id, _, expected_origin = resolve_webauthn_rp(request)
    allow_ids: list[str] | None = None
    if body and body.email and body.email.strip():
        email = _normalize_email(body.email)
        account = (
            await session.execute(select(UserAccount).where(UserAccount.email == email))
        ).scalar_one_or_none()
        if account is not None:
            allow_ids = list(
                (
                    await session.execute(
                        select(UserPasskey.credential_id).where(
                            UserPasskey.user_account_id == account.id
                        )
                    )
                ).scalars()
            )
    options, challenge_b64 = passkey_login_options(rp_id=rp_id, allow_credential_ids=allow_ids or None)
    challenge_id = secrets.token_urlsafe(24)
    await transient_set(
        "webauthn_login",
        challenge_id,
        {"challenge": challenge_b64, "rp_id": rp_id, "origin": expected_origin},
        ttl_seconds=300,
    )
    return {"challenge_id": challenge_id, "options": options}


@router.post("/auth/passkey/login/verify")
async def passkey_login_verify_route(
    body: PasskeyLoginVerifyRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> dict:
    await check_rate_limit(f"pk-ver:ip:{_client_ip(request)}", limit=20, window_seconds=300)
    saved = await transient_pop("webauthn_login", body.challenge_id)
    if not saved:
        raise HTTPException(status_code=400, detail="Passkey sign-in challenge expired.")

    cred_id = str(body.credential.get("id") or body.credential.get("rawId") or "").strip()
    if not cred_id:
        raise HTTPException(status_code=400, detail="Missing passkey credential ID.")

    pk = (
        await session.execute(
            select(UserPasskey).where(UserPasskey.credential_id == cred_id)
        )
    ).scalar_one_or_none()
    if pk is None:
        raise HTTPException(status_code=401, detail="Passkey not recognized.")

    try:
        new_count = passkey_verify_login(
            credential=body.credential,
            expected_challenge_b64=saved["challenge"],
            expected_rp_id=saved["rp_id"],
            expected_origin=saved["origin"],
            credential_public_key_b64=pk.public_key_b64,
            current_sign_count=pk.sign_count,
        )
    except Exception as exc:
        raise HTTPException(status_code=401, detail=f"Passkey authentication failed: {exc}") from exc

    account = await session.get(UserAccount, pk.user_account_id)
    if account is None or not account.is_active:
        raise HTTPException(status_code=403, detail="Account is disabled.")
    tenant = await session.get(Tenant, account.tenant_id)
    if tenant is None or not tenant.is_active:
        raise HTTPException(status_code=403, detail="Workspace is inactive.")

    now = datetime.now(timezone.utc)
    pk.sign_count = new_count
    pk.last_used_at = now
    account.last_login_at = now
    return await _issue_user_session(
        session,
        account=account,
        tenant=tenant,
        request=request,
        response=response,
        background=None,
        source="passkey",
        is_new_user=False,
    )


# ---------------------------------------------------------------------------
# Per-User TOTP Authenticator Apps (1Password, Google Authenticator, Authy)
# ---------------------------------------------------------------------------

class TotpCodeRequest(BaseModel):
    code: str = Field(min_length=6, max_length=16)


class TotpStepUpVerifyRequest(BaseModel):
    mfa_token: str = Field(min_length=16, max_length=256)
    code: str = Field(min_length=6, max_length=16)


@router.post("/auth/totp/setup")
async def setup_user_totp(
    principal: Principal = Depends(authenticate),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Generate a new Base32 TOTP secret & otpauth:// URI for authenticator app enrollment."""
    account = await _resolve_principal_account(session, principal)
    if account is None:
        raise HTTPException(status_code=400, detail="Sign in with a user account to configure 2FA.")
    secret = generate_totp_secret()
    account.totp_secret_encrypted = encrypt_secret(secret)
    account.totp_enabled_at = None
    await session.commit()
    return {
        "secret": secret,
        "otpauth_uri": build_totp_uri(secret, account.email),
        "issuer": "OpenMeerkat",
        "email": account.email,
    }


@router.post("/auth/totp/confirm")
async def confirm_user_totp(
    body: TotpCodeRequest,
    principal: Principal = Depends(authenticate),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Confirm authenticator enrollment with a live 6-digit code and issue 10 recovery codes."""
    account = await _resolve_principal_account(session, principal)
    if account is None or not account.totp_secret_encrypted:
        raise HTTPException(status_code=400, detail="Run /auth/totp/setup first.")
    if not verify_user_totp_code(account.totp_secret_encrypted, body.code):
        raise HTTPException(status_code=400, detail="Invalid 6-digit authenticator code.")

    raw_codes, code_hashes = generate_recovery_codes(10)
    account.totp_enabled_at = datetime.now(timezone.utc)
    account.totp_recovery_hashes = code_hashes
    await remote_repo.append_audit(
        session,
        tenant_id=account.tenant_id,
        actor=account.email,
        action="account.totp_enabled",
        target_type="user_account",
        target_id=account.id,
        details={},
    )
    await session.commit()
    return {"enabled": True, "recovery_codes": raw_codes}


@router.post("/auth/totp/verify")
async def verify_login_totp(
    body: TotpStepUpVerifyRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Complete a password login mfa_stepup challenge with a 6-digit TOTP or recovery code."""
    await check_rate_limit(f"totp-v:ip:{_client_ip(request)}", limit=15, window_seconds=300)
    now = datetime.now(timezone.utc)
    challenge = (
        await session.execute(
            select(AuthChallenge).where(
                AuthChallenge.purpose == "mfa_stepup",
                AuthChallenge.token_hash == sha256_hex(body.mfa_token.strip()),
                AuthChallenge.consumed_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if challenge is None:
        raise HTTPException(status_code=401, detail="MFA challenge expired. Please sign in again.")
    exp = challenge.expires_at if challenge.expires_at.tzinfo else challenge.expires_at.replace(tzinfo=timezone.utc)
    if exp <= now or challenge.attempts >= 5:
        raise HTTPException(status_code=401, detail="MFA challenge expired or locked.")

    account = await session.get(UserAccount, challenge.user_account_id) if challenge.user_account_id else None
    if account is None or not account.totp_secret_encrypted:
        raise HTTPException(status_code=401, detail="Invalid MFA challenge.")

    ok = verify_user_totp_code(account.totp_secret_encrypted, body.code)
    used_recovery = False
    if not ok:
        ok, remaining = consume_recovery_code(account.totp_recovery_hashes, body.code)
        if ok:
            used_recovery = True
            account.totp_recovery_hashes = remaining

    if not ok:
        challenge.attempts += 1
        await session.commit()
        raise HTTPException(status_code=401, detail="Invalid authenticator or recovery code.")

    challenge.consumed_at = now
    account.last_login_at = now
    tenant = await session.get(Tenant, account.tenant_id)
    if tenant is None or not tenant.is_active:
        raise HTTPException(status_code=403, detail="Workspace is inactive.")

    result = await _issue_user_session(
        session,
        account=account,
        tenant=tenant,
        request=request,
        response=response,
        background=None,
        source="portal",
        is_new_user=False,
    )
    if used_recovery:
        result["recovery_codes_remaining"] = len(account.totp_recovery_hashes or [])
    return result


@router.delete("/auth/totp")
async def disable_user_totp(
    body: TotpCodeRequest,
    principal: Principal = Depends(authenticate),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Disable Authenticator App 2FA after verifying a current TOTP or recovery code."""
    account = await _resolve_principal_account(session, principal)
    if account is None or not account.totp_enabled_at or not account.totp_secret_encrypted:
        raise HTTPException(status_code=400, detail="Authenticator 2FA is not enabled.")
    ok = verify_user_totp_code(account.totp_secret_encrypted, body.code)
    if not ok:
        ok, _ = consume_recovery_code(account.totp_recovery_hashes, body.code)
    if not ok:
        raise HTTPException(status_code=401, detail="Invalid authenticator or recovery code.")

    account.totp_secret_encrypted = None
    account.totp_enabled_at = None
    account.totp_recovery_hashes = None
    await remote_repo.append_audit(
        session,
        tenant_id=account.tenant_id,
        actor=account.email,
        action="account.totp_disabled",
        target_type="user_account",
        target_id=account.id,
        details={},
    )
    await session.commit()
    return {"enabled": False}


# ---------------------------------------------------------------------------
# First-Party Mobile & Desktop Browser Sign-In Handoff
# ---------------------------------------------------------------------------

class MobileAuthStartRequest(BaseModel):
    device_name: str | None = Field(default=None, max_length=120)
    platform: str | None = Field(default=None, max_length=40)
    app: str | None = Field(default=None, max_length=32)
    callback_scheme: str | None = Field(default=None, max_length=32)
    web_return_url: str | None = Field(default=None, max_length=512)


class MobileAuthCompleteRequest(BaseModel):
    state: str = Field(min_length=12, max_length=128)


class MobileAuthPollRequest(BaseModel):
    state: str = Field(min_length=12, max_length=128)
    poll_token: str = Field(min_length=16, max_length=256)


_MOBILE_AUTH_SESSIONS: dict[str, dict] = {}
_MOBILE_AUTH_TTL_PENDING = 600
_MOBILE_AUTH_TTL_COMPLETED = 180
_ALLOWED_MOBILE_CALLBACK_SCHEMES = {"meerkat42", "meerkatcircle"}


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
                return json.loads(raw) if raw else None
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


async def _mobile_auth_store_pop(state: str, settings) -> dict | None:
    if settings.redis_url:
        try:
            import redis.asyncio as aioredis

            client = aioredis.from_url(settings.redis_url, decode_responses=True)
            try:
                raw = await client.getdel(_mobile_auth_redis_key(state, settings))
                return json.loads(raw) if raw else None
            finally:
                await client.aclose()
        except Exception:
            pass
    item = _MOBILE_AUTH_SESSIONS.pop(state, None)
    if not item or item.get("_expires_at", 0) <= time.time():
        return None
    return item


def _sanitize_web_return_url(raw: str | None) -> str:
    if not raw:
        return ""
    parsed = urlparse(raw.strip())
    host = (parsed.hostname or "").lower()
    if host not in _ALLOWED_RETURN_HOSTS:
        return ""
    if parsed.scheme == "http" and host not in {"localhost", "127.0.0.1"}:
        return ""
    if parsed.scheme not in {"https", "http"}:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path or '/'}"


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
    """Create a short-lived browser sign-in handoff session for native mobile/desktop apps."""
    settings = get_settings()
    state = secrets.token_urlsafe(24)
    poll_token = secrets.token_urlsafe(32)
    poll_hash = sha256_hex(poll_token)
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

    base = (
        (settings.circle_app_url if app_name == "circle" else settings.cloud_primary_url)
        or _public_origin(request)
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
    principal: Principal = Depends(authenticate),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Complete a pending mobile/desktop browser handoff using the caller's first-party session."""
    settings = get_settings()
    pending = await _mobile_auth_store_get(body.state, settings)
    if pending is None:
        raise HTTPException(
            status_code=404,
            detail="This sign-in link has expired. Return to the app and start sign-in again.",
        )
    if pending.get("status") != "pending":
        raise HTTPException(status_code=409, detail="This sign-in request was already completed.")

    account = await _resolve_principal_account(session, principal)
    if account is None:
        raise HTTPException(status_code=401, detail="Please sign in with an OpenMeerkat account first.")
    tenant = await session.get(Tenant, account.tenant_id)
    if tenant is None or not tenant.is_active:
        raise HTTPException(status_code=403, detail="Workspace is inactive.")

    platform = str(pending.get("platform") or "mobile").strip().lower()[:24] or "mobile"
    callback_scheme = str(pending.get("callback_scheme") or "meerkat42").strip().lower()
    if callback_scheme not in _ALLOWED_MOBILE_CALLBACK_SCHEMES:
        callback_scheme = "meerkat42"
    web_return_url = _sanitize_web_return_url(pending.get("web_return_url"))

    exchanged = await _issue_user_session(
        session,
        account=account,
        tenant=tenant,
        request=request,
        response=None,
        background=None,
        source=f"mobile-{platform}",
        is_new_user=False,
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
        raise HTTPException(status_code=404, detail="Sign-in session expired. Please try again.")

    expected_hash = str(record.get("poll_token_hash") or "")
    actual_hash = sha256_hex(body.poll_token)
    if not expected_hash or not hmac.compare_digest(actual_hash, expected_hash):
        raise HTTPException(status_code=401, detail="Invalid mobile auth session.")

    if record.get("status") != "completed":
        return {"status": "pending"}

    # Atomically pop one-time credentials on redemption
    popped = await _mobile_auth_store_pop(body.state, settings)
    if popped is None:
        raise HTTPException(status_code=404, detail="Sign-in session already redeemed.")
    return {
        "status": "completed",
        "token": popped["token"],
        "email": popped["email"],
        "display_name": popped.get("display_name") or "",
        "tenant": popped["tenant"],
    }


# ---------------------------------------------------------------------------
# Portal Summary & Self-Service Account Deletion
# ---------------------------------------------------------------------------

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
    password: str | None = Field(default=None, max_length=128)
    confirm_email: str | None = Field(default=None, max_length=255)


@router.delete("/auth/account")
async def delete_own_account(
    body: DeleteAccountRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(authenticate),
) -> dict:
    """Self-service account deletion scoped strictly to the caller's own UserAccount."""
    account = await _resolve_principal_account(session, principal)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sign in to your account to delete it.",
        )

    # Allow password confirmation OR exact email confirmation (for passwordless OAuth/Magic/Passkey accounts)
    pw_ok = bool(body.password and verify_password(body.password, account.password_hash))
    email_ok = bool(
        body.confirm_email
        and body.confirm_email.strip().lower() == account.email.strip().lower()
    )
    if not pw_ok and not email_ok:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Please confirm your current password or email address to delete your account.",
        )

    now = datetime.now(timezone.utc)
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
            tok.user_account_id == account.id
            or (tok.created_by and tok.created_by.lower() == account.email.lower())
            or (tok.name and account.email.lower() in tok.name.lower())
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
    clear_session_cookie(response, request)
    return {"deleted": True, "email": email}
