"""Add tenant_settings table for per-tenant Enterprise & Integration UI configuration.

Revision ID: 0014_tenant_settings
Revises: 0013_user_accounts
"""
import sqlalchemy as sa
from alembic import op

revision = "0014_tenant_settings"
down_revision = "0013_user_accounts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tenant_settings",
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("brand_product_name", sa.String(120), nullable=True),
        sa.Column("brand_logo_url", sa.String(500), nullable=True),
        sa.Column("brand_primary_color", sa.String(32), nullable=True),
        sa.Column("oidc_enabled", sa.Boolean(), nullable=False),
        sa.Column("oidc_provider_name", sa.String(120), nullable=True),
        sa.Column("oidc_issuer_url", sa.String(500), nullable=True),
        sa.Column("oidc_client_id", sa.String(255), nullable=True),
        sa.Column("oidc_client_secret", sa.Text(), nullable=True),
        sa.Column("oidc_redirect_uri", sa.String(500), nullable=True),
        sa.Column("oidc_scopes", sa.String(255), nullable=True),
        sa.Column("oidc_allowed_domain", sa.String(255), nullable=True),
        sa.Column("custom_ingest_hostname", sa.String(255), nullable=True),
        sa.Column("custom_ingest_status", sa.String(32), nullable=True),
        sa.Column("action1_region", sa.String(32), nullable=True),
        sa.Column("action1_client_id", sa.String(255), nullable=True),
        sa.Column("action1_client_secret", sa.Text(), nullable=True),
        sa.Column("action1_org_id", sa.String(128), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("tenant_settings")
