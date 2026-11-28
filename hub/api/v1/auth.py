"""Authentication, self-service customer account registration, login, and portal summary."""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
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
) -> dict:
    """Return the authenticated identity needed for role-aware dashboard controls."""
    return {
        "label": principal.label,
        "role": principal.role.value,
        "tenant_id": principal.tenant_id,
        "group_id": principal.group_id,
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

