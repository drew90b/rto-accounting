"""Receiving option "Inside the intended vehicle" (REQ-SO-24).

Revision ID: so04
Revises: so03
Create Date: 2026-12-05

Rationale:
    One new column and one replaced check on shop_receipts (a table created by so01):
      shop_receipts.stored_inside_vehicle  boolean, NOT NULL, default false. True when the usable parts went inside the
                                           line's own vehicle. The vehicle itself is not stored: it is always the line's
                                           existing unit link.
      ck_shop_receipt_location             now: no usable parts, OR a shelf/bin, OR inside the vehicle.
      ck_shop_receipt_one_place (new)      inside the vehicle excludes a shelf/bin and needs at least one usable part.
    Every existing receipt keeps its meaning (the new column is false, and each satisfied the old check, which the new
    one still accepts). No other table changes. No existing row is rewritten except by the column default.

Downgrade refuses to run while any receipt is stored inside a vehicle, because the old check cannot represent it and
dropping the column would silently turn those receipts into "no place".
"""

from alembic import op
import sqlalchemy as sa

revision = "so04"
down_revision = "so03"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("shop_receipts", sa.Column("stored_inside_vehicle", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.drop_constraint("ck_shop_receipt_location", "shop_receipts", type_="check")
    op.create_check_constraint(
        "ck_shop_receipt_location", "shop_receipts",
        "quantity_usable = 0 OR location_id IS NOT NULL OR stored_inside_vehicle")
    op.create_check_constraint(
        "ck_shop_receipt_one_place", "shop_receipts",
        "NOT (stored_inside_vehicle AND (location_id IS NOT NULL OR quantity_usable = 0))")


def downgrade() -> None:
    bind = op.get_bind()
    n = bind.execute(sa.text("SELECT count(*) FROM shop_receipts WHERE stored_inside_vehicle")).scalar()
    if n:
        raise RuntimeError(
            f"{n} receipt(s) are stored inside a vehicle. Downgrading would lose where those parts are. "
            "Void them or move the records first; nothing was changed.")
    op.drop_constraint("ck_shop_receipt_one_place", "shop_receipts", type_="check")
    op.drop_constraint("ck_shop_receipt_location", "shop_receipts", type_="check")
    op.create_check_constraint("ck_shop_receipt_location", "shop_receipts", "quantity_usable = 0 OR location_id IS NOT NULL")
    op.drop_column("shop_receipts", "stored_inside_vehicle")
