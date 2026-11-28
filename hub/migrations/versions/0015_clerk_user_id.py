"""Add clerk_user_id column to user_accounts for dual-mode Clerk auth.

Revision ID: 0015_clerk_user_id
Revises: 0014_tenant_settings
"""
import sqlalchemy as sa
from alembic import op

revision = "0015_clerk_user_id"
down_revision = "0014_tenant_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("user_accounts") as batch_op:
        batch_op.add_column(sa.Column("clerk_user_id", sa.String(128), nullable=True))
        batch_op.create_index("ix_user_accounts_clerk_user_id", ["clerk_user_id"], unique=True)


def downgrade() -> None:
    with op.batch_alter_table("user_accounts") as batch_op:
        batch_op.drop_index("ix_user_accounts_clerk_user_id")
        batch_op.drop_column("clerk_user_id")
