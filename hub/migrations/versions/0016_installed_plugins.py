"""Add installed_plugins table for Open-Source Plugin Marketplace.

Revision ID: 0016_installed_plugins
Revises: 0015_clerk_user_id
"""
import sqlalchemy as sa
from alembic import op

revision = "0016_installed_plugins"
down_revision = "0015_clerk_user_id"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "installed_plugins",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("slug", sa.String(80), nullable=False, index=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("source", sa.String(32), nullable=False, server_default="registry"),
        sa.Column("manifest", sa.JSON, nullable=False),
        sa.Column("config", sa.JSON, nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("installed_by", sa.String(200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "slug", name="uq_installed_plugins_tenant_slug"),
    )


def downgrade() -> None:
    op.drop_table("installed_plugins")
