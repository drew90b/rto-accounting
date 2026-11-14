"""Let the Purchases form start a tracked parts line; make its submission repeat-safe.

Revision ID: so02
Revises: so01
Create Date: 2026-11-13

Rationale:
    docs/specs/shop-operations-spec.md section 7. Three nullable/defaulted
    columns, no data change:
      shop_order_lines.source_purchase_id  the purchase whose form created or
                                           adopted the line (unique)
      shop_order_lines.fulfilment          'delivery' or 'in_hand'
      purchases.submission_token           one-time token from the Record
                                           Purchase form (unique, NULL on every
                                           existing row)
    No amount, category, unit link or transaction is touched.
"""

from alembic import op
import sqlalchemy as sa

revision = "so02"
down_revision = "so01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("shop_order_lines", sa.Column("source_purchase_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_shop_line_source_purchase", "shop_order_lines", "purchases", ["source_purchase_id"], ["id"])
    op.create_unique_constraint("uq_shop_line_source_purchase", "shop_order_lines", ["source_purchase_id"])
    op.add_column("shop_order_lines", sa.Column("fulfilment", sa.String(20), nullable=False, server_default="delivery"))
    op.add_column("purchases", sa.Column("submission_token", sa.String(64), nullable=True))
    op.create_unique_constraint("uq_purchases_submission_token", "purchases", ["submission_token"])


def downgrade() -> None:
    op.drop_constraint("uq_purchases_submission_token", "purchases", type_="unique")
    op.drop_column("purchases", "submission_token")
    op.drop_column("shop_order_lines", "fulfilment")
    op.drop_constraint("uq_shop_line_source_purchase", "shop_order_lines", type_="unique")
    op.drop_constraint("fk_shop_line_source_purchase", "shop_order_lines", type_="foreignkey")
    op.drop_column("shop_order_lines", "source_purchase_id")
