"""Add first-party auth tables (user_identities, auth_challenges, user_passkeys) and
user_account_id / expires_at / TOTP columns on api_tokens and user_accounts.

Revision ID: 0020_first_party_auth
Revises: 0019_remote_access_meshcentral
Create Date: 2026-11-30 06:25:00.000000
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0020_first_party_auth"
down_revision = "0019_remote_access_meshcentral"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("api_tokens") as batch:
        batch.add_column(sa.Column("user_account_id", sa.String(36), nullable=True))
        batch.add_column(sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_index("ix_api_tokens_user_account_id", ["user_account_id"])

    with op.batch_alter_table("user_accounts") as batch:
        batch.add_column(sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("totp_secret_encrypted", sa.Text(), nullable=True))
        batch.add_column(sa.Column("totp_enabled_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("totp_recovery_hashes", sa.JSON(), nullable=True))

    op.create_table(
        "user_identities",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "user_account_id",
            sa.String(36),
            sa.ForeignKey("user_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("provider_subject", sa.String(255), nullable=False),
        sa.Column("email", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("provider", "provider_subject", name="uq_user_identity_provider_sub"),
    )
    op.create_index("ix_user_identities_user_account_id", "user_identities", ["user_account_id"])
    op.create_index("ix_user_identities_provider", "user_identities", ["provider"])

    op.create_table(
        "auth_challenges",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("purpose", sa.String(32), nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column(
            "user_account_id",
            sa.String(36),
            sa.ForeignKey("user_accounts.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("code_hash", sa.String(64), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ip_address", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_auth_challenges_purpose", "auth_challenges", ["purpose"])
    op.create_index("ix_auth_challenges_email", "auth_challenges", ["email"])
    op.create_index("ix_auth_challenges_user_account_id", "auth_challenges", ["user_account_id"])
    op.create_index("ix_auth_challenges_token_hash", "auth_challenges", ["token_hash"], unique=True)
    op.create_index("ix_auth_challenges_code_hash", "auth_challenges", ["code_hash"])
    op.create_index("ix_auth_challenges_expires_at", "auth_challenges", ["expires_at"])

    op.create_table(
        "user_passkeys",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "user_account_id",
            sa.String(36),
            sa.ForeignKey("user_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("credential_id", sa.String(512), nullable=False, unique=True),
        sa.Column("public_key_b64", sa.Text(), nullable=False),
        sa.Column("sign_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("transports", sa.JSON(), nullable=False),
        sa.Column("aaguid", sa.String(64), nullable=False, server_default=""),
        sa.Column("label", sa.String(200), nullable=False, server_default="Passkey"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_user_passkeys_user_account_id", "user_passkeys", ["user_account_id"])
    op.create_index("ix_user_passkeys_credential_id", "user_passkeys", ["credential_id"], unique=True)


def downgrade() -> None:
    op.drop_table("user_passkeys")
    op.drop_table("auth_challenges")
    op.drop_table("user_identities")
    with op.batch_alter_table("user_accounts") as batch:
        batch.drop_column("totp_recovery_hashes")
        batch.drop_column("totp_enabled_at")
        batch.drop_column("totp_secret_encrypted")
        batch.drop_column("email_verified_at")
    with op.batch_alter_table("api_tokens") as batch:
        batch.drop_index("ix_api_tokens_user_account_id")
        batch.drop_column("expires_at")
        batch.drop_column("user_account_id")
