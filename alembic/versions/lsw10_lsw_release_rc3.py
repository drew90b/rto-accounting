"""Independent LSW release rc.3 (D-APP-63/70): LSW-3 and LSW-4 schema, from the release line (lsw00).

Revision ID: lsw10
Revises: lsw00
Create Date: 2026-12-19

Rationale: the development line creates these objects in lsw02 (Help Build Your Workday, operating days, the pilot, reviewed
import) and lsw03 (two-person procedure approval), after its merge lswm1. Production follows the release line
(mp01 -> lsw00), so this one revision creates exactly what lsw02 and lsw03 create, each object only if missing. lsw02 and
lsw03 are guarded the same way, and the merge revision lswm2 (development line only) joins the branches whichever ran first.
Nothing existing changes except the three-column approval record added to standard_work_procedures (existing procedures are
recorded as approved by their author, as lsw03 does). Downgrade refuses while any of these tables holds rows or any procedure
carries review evidence other than the legacy author backfill (CQ-008). tests/test_lsw_release.py compares the resulting schemas.
"""

from alembic import op
import sqlalchemy as sa

revision = "lsw10"
down_revision = "lsw00"
branch_labels = None
depends_on = None

TABLES = ("lsw_workday_items", "lsw_workday_marks", "lsw_schedules", "lsw_pilots", "lsw_imports")
NOTE = "In force before two-person approval (LSW-4); recorded as approved by its author when saved."


def _fk(name, target="users.id", nullable=False):
    return sa.Column(name, sa.Integer(), sa.ForeignKey(target), nullable=nullable)


def _missing(name: str) -> bool:
    return not sa.inspect(op.get_bind()).has_table(name)


def _lsw02() -> None:
    # Guarded (D-APP-70, rc.3): the independent LSW release creates these tables in lsw10; whichever runs first creates them.
    made = []
    if _missing("lsw_workday_items"):
      made.append("lsw_workday_items")
      op.create_table(
        "lsw_workday_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        _fk("user_id"),
        sa.Column("question", sa.String(24), nullable=False),
        sa.Column("text", sa.String(300), nullable=False),
        sa.Column("minutes", sa.Integer(), nullable=True),
        sa.Column("disposition", sa.String(12), nullable=True),
        sa.Column("mgmt_knows", sa.Boolean(), nullable=True),
        _fk("other_user_id", nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("removed_at", sa.DateTime(), nullable=True),
        sa.Column("sent_at", sa.DateTime(), nullable=True),
        _fk("proposal_pk", "lsw_proposals.id", nullable=True),
    )
    if _missing("lsw_workday_marks"):
      made.append("lsw_workday_marks")
      op.create_table(
        "lsw_workday_marks",
        sa.Column("id", sa.Integer(), primary_key=True),
        _fk("user_id"),
        sa.Column("question", sa.String(24), nullable=False),
        sa.Column("mark", sa.String(12), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    if _missing("lsw_schedules"):
      made.append("lsw_schedules")
      op.create_table(
        "lsw_schedules",
        sa.Column("id", sa.Integer(), primary_key=True),
        _fk("user_id", nullable=True),
        sa.Column("weekdays", sa.String(7), nullable=True),
        sa.Column("note", sa.String(300), nullable=False),
        _fk("set_by_user_id"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    if _missing("lsw_pilots"):
      made.append("lsw_pilots")
      op.create_table(
        "lsw_pilots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("first_day", sa.Date(), nullable=False),
        sa.Column("last_day", sa.Date(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        _fk("set_by_user_id"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("cancelled_at", sa.DateTime(), nullable=True),
    )
    if _missing("lsw_imports"):
      made.append("lsw_imports")
      op.create_table(
        "lsw_imports",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_sha256", sa.String(64), nullable=False, unique=True),
        sa.Column("source_label", sa.String(200), nullable=False),
        sa.Column("counts", sa.Text(), nullable=False),
        sa.Column("approved_by", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    for t, col in (("lsw_workday_items", "id"), ("lsw_workday_items", "user_id"), ("lsw_workday_marks", "id"),
                   ("lsw_workday_marks", "user_id"), ("lsw_schedules", "id"), ("lsw_schedules", "user_id"),
                   ("lsw_pilots", "id"), ("lsw_imports", "id")):
        if t in made:
            op.create_index(f"ix_{t}_{col}", t, [col])



def _lsw03() -> None:
    # Guarded (D-APP-70, rc.3): lsw10 on the release line adds the same columns; whichever runs first adds them.
    if any(c["name"] == "approved_at" for c in sa.inspect(op.get_bind()).get_columns("standard_work_procedures")):
        return
    with op.batch_alter_table("standard_work_procedures") as b:
        b.add_column(sa.Column("approved_at", sa.DateTime(), nullable=True))
        b.add_column(sa.Column("approved_by_user_id", sa.Integer(), sa.ForeignKey("users.id", name="fk_swp_approved_by"), nullable=True))
        b.add_column(sa.Column("rejected_at", sa.DateTime(), nullable=True))
        b.add_column(sa.Column("rejected_by_user_id", sa.Integer(), sa.ForeignKey("users.id", name="fk_swp_rejected_by"), nullable=True))
        b.add_column(sa.Column("review_note", sa.Text(), nullable=True))
    op.get_bind().execute(sa.text("update standard_work_procedures set approved_at = created_at, "
                                  "approved_by_user_id = author_user_id, review_note = :n where approved_at is null"), {"n": NOTE})



def upgrade() -> None:
    _lsw02()
    _lsw03()


def downgrade() -> None:
    conn = op.get_bind()
    held = sum(conn.execute(sa.text(f"select count(*) from {t}")).scalar() for t in TABLES)
    held += conn.execute(sa.text("select count(*) from standard_work_procedures where approved_at is null or rejected_at is not null "
        "or approved_by_user_id is distinct from author_user_id or approved_at is distinct from created_at "
        "or review_note is distinct from :n"), {"n": NOTE}).scalar()   # CQ-008: any real review evidence
    if held:
        raise RuntimeError("LSW-3/4 records or procedure review evidence exist; restore a backup instead of downgrading.")
    with op.batch_alter_table("standard_work_procedures") as b:
        for c in ("review_note", "rejected_by_user_id", "rejected_at", "approved_by_user_id", "approved_at"):
            b.drop_column(c)
    for t in TABLES:
        op.drop_table(t)
