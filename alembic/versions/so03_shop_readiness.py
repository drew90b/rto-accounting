"""Shop Readiness: the top-five priority list and each car's next action.

Revision ID: so03
Revises: so02
Create Date: 2026-11-16

Rationale:
    Two new tables, no change to any existing table or row:
      shop_priorities  a car's place on the shop's top-five list (removed, never deleted)
      shop_actions     a car's next action: what, owner name, due date (completed or cancelled,
                       never deleted)
    units.status is read by the Shop Readiness page and never written by it.
"""

from alembic import op
import sqlalchemy as sa

revision = "so03"
down_revision = "so02"
branch_labels = None
depends_on = None


def _user(name, nullable=False):
    return sa.Column(name, sa.Integer(), sa.ForeignKey("users.id"), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "shop_priorities",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("unit_id", sa.Integer(), sa.ForeignKey("units.id"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        _user("added_by_user_id"),
        sa.Column("added_at", sa.DateTime(), nullable=False),
        _user("removed_by_user_id", nullable=True),
        sa.Column("removed_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_shop_priorities_id", "shop_priorities", ["id"])
    op.create_index("ix_shop_priorities_unit_id", "shop_priorities", ["unit_id"])
    # A car is on the list at most once at a time.
    op.create_index("uq_shop_priorities_on_list", "shop_priorities", ["unit_id"], unique=True,
                    postgresql_where=sa.text("removed_at IS NULL"), sqlite_where=sa.text("removed_at IS NULL"))

    op.create_table(
        "shop_actions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("unit_id", sa.Integer(), sa.ForeignKey("units.id"), nullable=False),
        sa.Column("description", sa.String(200), nullable=False),
        sa.Column("owner_name", sa.String(60), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        _user("created_by_user_id"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        _user("completed_by_user_id", nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        _user("cancelled_by_user_id", nullable=True),
        sa.Column("cancelled_at", sa.DateTime(), nullable=True),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
    )
    op.create_index("ix_shop_actions_id", "shop_actions", ["id"])
    op.create_index("ix_shop_actions_unit_id", "shop_actions", ["unit_id"])


def downgrade() -> None:
    op.drop_table("shop_actions")
    op.drop_table("shop_priorities")
