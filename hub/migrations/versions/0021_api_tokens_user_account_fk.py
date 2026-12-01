"""Add the missing api_tokens.user_account_id -> user_accounts.id foreign key.

0020_first_party_auth added the column and its index but not the constraint the
ApiToken model declares (ondelete=CASCADE), so `alembic check` reported drift
and deleting a user account left its personal API tokens behind.

Revision ID: 0021_api_tokens_user_account_fk
Revises: 0020_first_party_auth
Create Date: 2026-12-01 14:10:00.000000
"""
from __future__ import annotations

from alembic import op


revision = "0021_api_tokens_user_account_fk"
down_revision = "0020_first_party_auth"
branch_labels = None
depends_on = None

FK_NAME = "fk_api_tokens_user_account_id_user_accounts"


def upgrade() -> None:
    # Detach tokens that point at accounts which no longer exist, otherwise the
    # constraint cannot be created on databases that already ran 0020.
    op.execute(
        "UPDATE api_tokens SET user_account_id = NULL "
        "WHERE user_account_id IS NOT NULL "
        "AND user_account_id NOT IN (SELECT id FROM user_accounts)"
    )
    with op.batch_alter_table("api_tokens") as batch:
        batch.create_foreign_key(
            FK_NAME,
            "user_accounts",
            ["user_account_id"],
            ["id"],
            ondelete="CASCADE",
        )


def downgrade() -> None:
    with op.batch_alter_table("api_tokens") as batch:
        batch.drop_constraint(FK_NAME, type_="foreignkey")
