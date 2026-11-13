"""Add the shop operations tables (shop_*): parts orders, shipments, receiving.

Revision ID: so01
Revises: vr01
Create Date: 2026-11-13

Rationale:
    docs/specs/shop-operations-spec.md, slice 1. Additive only; no existing
    table is touched and no rows are inserted (storage places are entered by
    an administrator, DEC-SO-07).

Numbering note (read before merging):
    The Frazer helper release branch carries its own migration on top of vr01.
    Whichever merges later must re-point its down_revision to the then-current
    single head, and `alembic heads` must show one head.

    Downgrade drops these tables and so destroys every order, shipment and
    receipt recorded since. To undo a bad rollout, restore from backup.
"""

from alembic import op
import sqlalchemy as sa

revision = "so01"
down_revision = "vr01"
branch_labels = None
depends_on = None


def _user(name, nullable=False):
    return sa.Column(name, sa.Integer(), sa.ForeignKey("users.id"), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "shop_locations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("name_key", sa.String(60), nullable=False, unique=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        _user("created_by_user_id"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_shop_locations_id", "shop_locations", ["id"])

    op.create_table(
        "shop_orders",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("vendor_id", sa.Integer(), sa.ForeignKey("vendors.id"), nullable=False),
        sa.Column("order_reference", sa.String(100), nullable=False, server_default=""),
        sa.Column("purchase_id", sa.Integer(), sa.ForeignKey("purchases.id"), nullable=True),
        _user("purchase_linked_by_user_id", nullable=True),
        sa.Column("purchase_linked_at", sa.DateTime(), nullable=True),
        _user("created_by_user_id"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    for col in ("id", "vendor_id", "purchase_id"):
        op.create_index(f"ix_shop_orders_{col}", "shop_orders", [col])

    op.create_table(
        "shop_order_lines",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("shop_orders.id"), nullable=False),
        sa.Column("unit_id", sa.Integer(), sa.ForeignKey("units.id"), nullable=False),
        sa.Column("description", sa.String(200), nullable=False),
        sa.Column("quantity_ordered", sa.Integer(), nullable=False),
        sa.Column("quantity_cancelled", sa.Integer(), nullable=False, server_default="0"),
        _user("cancelled_by_user_id", nullable=True),
        sa.Column("cancelled_at", sa.DateTime(), nullable=True),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
        _user("created_by_user_id"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("quantity_ordered >= 1", name="ck_shop_line_quantity"),
        sa.CheckConstraint("quantity_cancelled >= 0", name="ck_shop_line_cancelled"),
    )
    for col in ("id", "order_id", "unit_id"):
        op.create_index(f"ix_shop_order_lines_{col}", "shop_order_lines", [col])

    op.create_table(
        "shop_shipments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("shop_orders.id"), nullable=False),
        sa.Column("tracking", sa.String(300), nullable=False),
        sa.Column("expected_date", sa.Date(), nullable=True),
        _user("created_by_user_id"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        _user("voided_by_user_id", nullable=True),
        sa.Column("voided_at", sa.DateTime(), nullable=True),
        sa.Column("void_reason", sa.Text(), nullable=True),
    )
    for col in ("id", "order_id"):
        op.create_index(f"ix_shop_shipments_{col}", "shop_shipments", [col])

    op.create_table(
        "shop_shipment_lines",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("shipment_id", sa.Integer(), sa.ForeignKey("shop_shipments.id"), nullable=False),
        sa.Column("line_id", sa.Integer(), sa.ForeignKey("shop_order_lines.id"), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.UniqueConstraint("shipment_id", "line_id", name="uq_shop_shipment_line"),
        sa.CheckConstraint("quantity >= 1", name="ck_shop_shipment_line_quantity"),
    )
    for col in ("id", "shipment_id", "line_id"):
        op.create_index(f"ix_shop_shipment_lines_{col}", "shop_shipment_lines", [col])

    op.create_table(
        "shop_receipts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("line_id", sa.Integer(), sa.ForeignKey("shop_order_lines.id"), nullable=False),
        sa.Column("shipment_id", sa.Integer(), sa.ForeignKey("shop_shipments.id"), nullable=True),
        sa.Column("quantity_usable", sa.Integer(), nullable=False),
        sa.Column("quantity_unusable", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("location_id", sa.Integer(), sa.ForeignKey("shop_locations.id"), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("submission_token", sa.String(64), nullable=False, unique=True),
        _user("received_by_user_id"),
        sa.Column("received_at", sa.DateTime(), nullable=False),
        _user("voided_by_user_id", nullable=True),
        sa.Column("voided_at", sa.DateTime(), nullable=True),
        sa.Column("void_reason", sa.Text(), nullable=True),
        sa.CheckConstraint("quantity_usable >= 0", name="ck_shop_receipt_usable"),
        sa.CheckConstraint("quantity_unusable >= 0", name="ck_shop_receipt_unusable"),
        sa.CheckConstraint("quantity_usable + quantity_unusable >= 1", name="ck_shop_receipt_something"),
        sa.CheckConstraint("quantity_usable = 0 OR location_id IS NOT NULL", name="ck_shop_receipt_location"),
    )
    for col in ("id", "line_id"):
        op.create_index(f"ix_shop_receipts_{col}", "shop_receipts", [col])


def downgrade() -> None:
    for t in ("shop_receipts", "shop_shipment_lines", "shop_shipments", "shop_order_lines", "shop_orders", "shop_locations"):
        op.drop_table(t)
