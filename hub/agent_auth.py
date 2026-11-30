from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hub.config import Settings
from hub.models import ApiToken, ClientGroup, Role
from hub.repositories import agent_tokens as token_repo


@dataclass(frozen=True)
class AgentIdentity:
    tenant_id: str
    group_slug: str | None
    label: str


async def authenticate_agent(
    session: AsyncSession,
    *,
    presented: str,
    default_tenant_id: str,
    settings: Settings,
) -> AgentIdentity | None:
    # 1. Legacy/self-hosted shared credential remains scoped to the default tenant.
    if settings.agent_bootstrap_token and presented and hmac.compare_digest(
        presented, settings.agent_bootstrap_token
    ):
        return AgentIdentity(default_tenant_id, None, "bootstrap-token")

    # 2. Dedicated room-scoped AgentEnrollmentToken (preferred for servers & MDM).
    if presented:
        match = await token_repo.authenticate(session, presented)
        if match is not None:
            token, group = match
            return AgentIdentity(token.tenant_id, group.slug, token.name)

        # 3. Signed-in mobile/desktop app session token (ApiToken with OWNER or ADMIN role).
        #    Allows Store/APK apps signed in via /api/v1/auth/login to immediately stream
        #    telemetry when "Monitor this device" is enabled without needing a separate token.
        #    VIEWER tokens are strictly refused from registering or streaming devices.
        digest = hashlib.sha256(presented.encode()).hexdigest()
        tok = (
            await session.execute(
                select(ApiToken).where(
                    ApiToken.token_hash == digest,
                    ApiToken.revoked_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if tok is not None:
            role = Role(tok.role) if not isinstance(tok.role, Role) else tok.role
            if role not in (Role.OWNER, Role.ADMIN):
                return None
            groups = list(
                (
                    await session.execute(
                        select(ClientGroup).where(ClientGroup.tenant_id == tok.tenant_id)
                    )
                ).scalars()
            )
            default_group = next((g for g in groups if g.slug == "default"), groups[0] if groups else None)
            return AgentIdentity(
                tok.tenant_id,
                default_group.slug if default_group else None,
                f"api-token:{tok.name}",
            )

        # Non-empty credential failed all checks -> never fall through to anonymous mode.
        return None

    # 4. Preserve zero-config local mode only while no credential mechanism or user exists.
    from sqlalchemy import func
    from hub.models.auth import UserAccount

    if settings.agent_bootstrap_token or settings.admin_token:
        return None
    if await token_repo.any_active(session):
        return None
    api_tok_count = (await session.execute(select(func.count()).select_from(ApiToken))).scalar_one()
    user_count = (await session.execute(select(func.count()).select_from(UserAccount))).scalar_one()
    if api_tok_count or user_count:
        return None
    return AgentIdentity(default_tenant_id, None, "anonymous-agent")
