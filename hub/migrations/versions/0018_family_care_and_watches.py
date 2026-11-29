"""Add Family Care safety rules, private ICE medical cards, and Smartwatch pairing tables.

Revision ID: 0018_family_care_and_watches
Revises: 0017_teen_driver_safety
"""
import sqlalchemy as sa
from alembic import op

revision = "0018_family_care_and_watches"
down_revision = "0017_teen_driver_safety"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("circle_members") as batch_op:
        batch_op.add_column(
            sa.Column(
                "low_battery_alert_enabled",
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            )
        )
        batch_op.add_column(
            sa.Column("low_battery_threshold", sa.Integer(), nullable=False, server_default="15")
        )
        batch_op.add_column(
            sa.Column(
                "night_wander_enabled",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch_op.add_column(
            sa.Column("night_wander_start", sa.String(5), nullable=True, server_default="22:00")
        )
        batch_op.add_column(
            sa.Column("night_wander_end", sa.String(5), nullable=True, server_default="06:00")
        )
        batch_op.add_column(
            sa.Column(
                "wellness_checkin_enabled",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch_op.add_column(
            sa.Column("wellness_cutoff_time", sa.String(5), nullable=True, server_default="11:00")
        )
        batch_op.add_column(
            sa.Column("last_wellness_ok_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(sa.Column("expected_place_name", sa.String(120), nullable=True))
        batch_op.add_column(sa.Column("expected_by_time", sa.String(5), nullable=True))
        batch_op.add_column(sa.Column("ice_blood_type", sa.String(16), nullable=True))
        batch_op.add_column(sa.Column("ice_allergies", sa.String(400), nullable=True))
        batch_op.add_column(sa.Column("ice_medications", sa.String(400), nullable=True))
        batch_op.add_column(sa.Column("ice_doctor_phone", sa.String(64), nullable=True))
        batch_op.add_column(sa.Column("ice_notes", sa.String(500), nullable=True))

    op.create_table(
        "circle_watch_devices",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "circle_id",
            sa.String(36),
            sa.ForeignKey("family_circles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "member_id",
            sa.String(36),
            sa.ForeignKey("circle_members.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("label", sa.String(120), nullable=False),
        sa.Column("platform", sa.String(24), nullable=False, server_default="watchos"),
        sa.Column("node_id", sa.String(128), nullable=True),
        sa.Column("agent_token_id", sa.String(36), nullable=True),
        sa.Column("battery_pct", sa.Float(), nullable=True),
        sa.Column("heart_rate_bpm", sa.Integer(), nullable=True),
        sa.Column("last_lat", sa.Float(), nullable=True),
        sa.Column("last_lon", sa.Float(), nullable=True),
        sa.Column("last_zone", sa.String(128), nullable=True),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "paired_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_circle_watch_devices_circle_id", "circle_watch_devices", ["circle_id"])
    op.create_index("ix_circle_watch_devices_member_id", "circle_watch_devices", ["member_id"])
    op.create_index("ix_circle_watch_devices_node_id", "circle_watch_devices", ["node_id"])
    op.create_index(
        "ix_circle_watch_devices_agent_token_id", "circle_watch_devices", ["agent_token_id"]
    )

    op.create_table(
        "watch_pairing_codes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("code", sa.String(6), nullable=False, unique=True),
        sa.Column(
            "circle_id",
            sa.String(36),
            sa.ForeignKey("family_circles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "member_id",
            sa.String(36),
            sa.ForeignKey("circle_members.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("platform_hint", sa.String(24), nullable=True),
        sa.Column("label_hint", sa.String(120), nullable=True),
        sa.Column("created_by", sa.String(255), nullable=False, server_default=""),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("redeemed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_watch_pairing_codes_code", "watch_pairing_codes", ["code"], unique=True)
    op.create_index("ix_watch_pairing_codes_circle_id", "watch_pairing_codes", ["circle_id"])
    op.create_index("ix_watch_pairing_codes_member_id", "watch_pairing_codes", ["member_id"])


def downgrade() -> None:
    op.drop_table("watch_pairing_codes")
    op.drop_table("circle_watch_devices")
    with op.batch_alter_table("circle_members") as batch_op:
        for col in (
            "ice_notes",
            "ice_doctor_phone",
            "ice_medications",
            "ice_allergies",
            "ice_blood_type",
            "expected_by_time",
            "expected_place_name",
            "last_wellness_ok_at",
            "wellness_cutoff_time",
            "wellness_checkin_enabled",
            "night_wander_end",
            "night_wander_start",
            "night_wander_enabled",
            "low_battery_threshold",
            "low_battery_alert_enabled",
        ):
            batch_op.drop_column(col)
