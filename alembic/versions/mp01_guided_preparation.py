"""Guided monthly preparation, Slice 1a: preparation policy settings and supplied snapshot export dates.

Revision ID: mp01
Revises: so04
Create Date: 2026-12-05

Rationale:
    Two new insert-only tables. No existing table or row changes.
      preparation_policy_settings  the owner's explicit answers to the sign-off (PD-01) and "not required" (PD-02) questions.
                                   Latest row per policy_key is in force; with no row the two-person rules apply as before.
      review_export_dates          an export date a person supplied for an undated Frazer snapshot upload, or their statement
                                   that it is Unknown, with the basis. The upload row itself is never changed.
    Issue statuses ("disclosed") and source-record statuses ("not_required_admin") are new string values in existing
    varchar columns, so they need no schema change.

Downgrade drops both tables. It refuses while either holds rows, because that would erase recorded decisions.
"""

from alembic import op
import sqlalchemy as sa

revision = "mp01"
down_revision = "so04"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "preparation_policy_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("policy_key", sa.String(40), nullable=False),
        sa.Column("value", sa.String(40), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_preparation_policy_settings_id", "preparation_policy_settings", ["id"])
    op.create_index("ix_preparation_policy_settings_policy_key", "preparation_policy_settings", ["policy_key"])
    op.create_table(
        "review_export_dates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("upload_id", sa.Integer(), sa.ForeignKey("frazer_uploads.id"), nullable=False),
        sa.Column("export_date", sa.Date(), nullable=True),
        sa.Column("basis", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_review_export_dates_id", "review_export_dates", ["id"])
    op.create_index("ix_review_export_dates_upload_id", "review_export_dates", ["upload_id"])


def downgrade() -> None:
    conn = op.get_bind()
    for t in ("preparation_policy_settings", "review_export_dates"):
        if conn.execute(sa.text(f"select count(*) from {t}")).scalar():
            raise RuntimeError(f"{t} holds recorded decisions; restore a backup instead of downgrading.")
    op.drop_table("review_export_dates")
    op.drop_table("preparation_policy_settings")
