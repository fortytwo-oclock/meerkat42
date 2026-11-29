"""Add per-tenant MeshCentral Remote Access isolation & add-on columns to tenant_settings.

Revision ID: 0019_remote_access_meshcentral
Revises: 0018_family_care_and_watches
Create Date: 2026-11-29 14:00:00.000000
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0019_remote_access_meshcentral"
down_revision = "0018_family_care_and_watches"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("tenant_settings") as batch:
        batch.add_column(
            sa.Column(
                "remote_access_enabled",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch.add_column(
            sa.Column("remote_access_subscription_id", sa.String(length=128), nullable=True)
        )
        batch.add_column(
            sa.Column("mesh_group_id", sa.String(length=128), nullable=True)
        )
        batch.add_column(
            sa.Column("mesh_group_hex", sa.String(length=128), nullable=True)
        )
        batch.add_column(
            sa.Column("mesh_username", sa.String(length=128), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("tenant_settings") as batch:
        batch.drop_column("mesh_username")
        batch.drop_column("mesh_group_hex")
        batch.drop_column("mesh_group_id")
        batch.drop_column("remote_access_subscription_id")
        batch.drop_column("remote_access_enabled")
