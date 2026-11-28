"""Add user_accounts table for customer login, registration, and portal access.

Revision ID: 0013_user_accounts
Revises: 0012_push_and_geofences
"""
import sqlalchemy as sa
from alembic import op

revision = "0013_user_accounts"
down_revision = "0012_push_and_geofences"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_accounts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False, server_default=""),
        sa.Column("password_hash", sa.String(256), nullable=False),
        sa.Column("role", sa.String(16), nullable=False, server_default="owner"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("email", name="uq_user_accounts_email"),
    )
    op.create_index("ix_user_accounts_tenant_id", "user_accounts", ["tenant_id"])
    op.create_index("ix_user_accounts_email", "user_accounts", ["email"])


def downgrade() -> None:
    op.drop_table("user_accounts")
