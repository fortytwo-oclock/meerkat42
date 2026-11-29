"""Add family_circles, circle_members, and circle_checkin_events tables.

Revision ID: 0016_family_circles
Revises: 0016_installed_plugins
"""
import sqlalchemy as sa
from alembic import op

revision = "0016_family_circles"
down_revision = "0016_installed_plugins"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "family_circles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "group_id",
            sa.String(36),
            sa.ForeignKey("client_groups.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "owner_account_id",
            sa.String(36),
            sa.ForeignKey("user_accounts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("invite_code", sa.String(6), nullable=False),
        sa.Column("invite_code_rotated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("plan_tier", sa.String(32), nullable=False, server_default="free"),
        sa.Column("max_members", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_family_circles_tenant_id", "family_circles", ["tenant_id"])
    op.create_index("ix_family_circles_group_id", "family_circles", ["group_id"])
    op.create_index("ix_family_circles_owner_account_id", "family_circles", ["owner_account_id"])
    op.create_index("ix_family_circles_invite_code", "family_circles", ["invite_code"], unique=True)

    op.create_table(
        "circle_members",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "circle_id",
            sa.String(36),
            sa.ForeignKey("family_circles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_account_id",
            sa.String(36),
            sa.ForeignKey("user_accounts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("display_name", sa.String(120), nullable=False),
        sa.Column("avatar_color", sa.String(16), nullable=False, server_default="#10b981"),
        sa.Column("role", sa.String(16), nullable=False, server_default="member"),
        sa.Column("node_id", sa.String(128), nullable=True),
        sa.Column("agent_token_id", sa.String(36), nullable=True),
        sa.Column("sharing_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_checkin_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("circle_id", "email", name="uq_circle_member_email"),
    )
    op.create_index("ix_circle_members_circle_id", "circle_members", ["circle_id"])
    op.create_index("ix_circle_members_user_account_id", "circle_members", ["user_account_id"])
    op.create_index("ix_circle_members_email", "circle_members", ["email"])
    op.create_index("ix_circle_members_node_id", "circle_members", ["node_id"])

    op.create_table(
        "circle_checkin_events",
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
            sa.ForeignKey("circle_members.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("message", sa.String(400), nullable=False),
        sa.Column("lat", sa.Float(), nullable=True),
        sa.Column("lon", sa.Float(), nullable=True),
        sa.Column("place_name", sa.String(128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_circle_checkin_events_circle_id", "circle_checkin_events", ["circle_id"])
    op.create_index("ix_circle_checkin_events_member_id", "circle_checkin_events", ["member_id"])
    op.create_index("ix_circle_checkin_events_kind", "circle_checkin_events", ["kind"])


def downgrade() -> None:
    op.drop_index("ix_circle_checkin_events_kind", table_name="circle_checkin_events")
    op.drop_index("ix_circle_checkin_events_member_id", table_name="circle_checkin_events")
    op.drop_index("ix_circle_checkin_events_circle_id", table_name="circle_checkin_events")
    op.drop_table("circle_checkin_events")

    op.drop_index("ix_circle_members_node_id", table_name="circle_members")
    op.drop_index("ix_circle_members_email", table_name="circle_members")
    op.drop_index("ix_circle_members_user_account_id", table_name="circle_members")
    op.drop_index("ix_circle_members_circle_id", table_name="circle_members")
    op.drop_table("circle_members")

    op.drop_index("ix_family_circles_invite_code", table_name="family_circles")
    op.drop_index("ix_family_circles_owner_account_id", table_name="family_circles")
    op.drop_index("ix_family_circles_group_id", table_name="family_circles")
    op.drop_index("ix_family_circles_tenant_id", table_name="family_circles")
    op.drop_table("family_circles")
