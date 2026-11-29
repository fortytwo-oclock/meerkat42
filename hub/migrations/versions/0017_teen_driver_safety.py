"""Add Teen Driver Safety settings to circle_members and Slow Zone speed limit to geofence_zones.

Revision ID: 0017_teen_driver_safety
Revises: 0016_family_circles
"""
import sqlalchemy as sa
from alembic import op

revision = "0017_teen_driver_safety"
down_revision = "0016_family_circles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("circle_members") as batch_op:
        batch_op.add_column(
            sa.Column("teen_driver_enabled", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch_op.add_column(
            sa.Column("max_speed_mph", sa.Float(), nullable=True, server_default="70.0")
        )
        batch_op.add_column(
            sa.Column("speed_over_limit_mph", sa.Float(), nullable=False, server_default="10.0")
        )
        batch_op.add_column(
            sa.Column("curfew_enabled", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch_op.add_column(
            sa.Column("curfew_start", sa.String(5), nullable=True, server_default="23:00")
        )
        batch_op.add_column(
            sa.Column("curfew_end", sa.String(5), nullable=True, server_default="05:00")
        )

    with op.batch_alter_table("geofence_zones") as batch_op:
        batch_op.add_column(
            sa.Column("max_speed_mph", sa.Float(), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("geofence_zones") as batch_op:
        batch_op.drop_column("max_speed_mph")

    with op.batch_alter_table("circle_members") as batch_op:
        batch_op.drop_column("curfew_end")
        batch_op.drop_column("curfew_start")
        batch_op.drop_column("curfew_enabled")
        batch_op.drop_column("speed_over_limit_mph")
        batch_op.drop_column("max_speed_mph")
        batch_op.drop_column("teen_driver_enabled")
