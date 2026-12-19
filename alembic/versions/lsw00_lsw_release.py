"""Independent Leader Standard Work release (D-APP-62/63): every standard work and LSW table, from production's schema.

Revision ID: lsw00
Revises: mp01
Create Date: 2026-12-19

Rationale: production is at mp01 and does not have the development line (od01 ... sw01, lsw01). This one revision creates
exactly what sw01 and lsw01 create (standard_work_assignments, standard_work_procedures, the six lsw_* tables and
standard_work_assignments.provisional), so LSW can ship from production's version without the rest of the development
line. Every object is created only if it is missing, and sw01/lsw01 do the same, so the two branches join in the merge
revision lswm1 (development line only) whichever ran first. Nothing existing changes. Downgrade refuses while any of these
tables holds rows.

The table definitions are the same as sw01 and lsw01 (tests/test_lsw_release.py compares the resulting schemas).
"""

from alembic import op
import sqlalchemy as sa

revision = "lsw00"
down_revision = "mp01"
branch_labels = None
depends_on = None

TABLES = ("lsw_absences", "lsw_assignment_responses", "lsw_unplanned_work", "lsw_proposal_events", "lsw_proposal_revisions",
          "lsw_proposals", "standard_work_procedures", "standard_work_assignments")


def _fk(name, target="users.id", nullable=False):
    return sa.Column(name, sa.Integer(), sa.ForeignKey(target), nullable=nullable)


def _missing(name: str) -> bool:
    return not sa.inspect(op.get_bind()).has_table(name)


def _has_column(table: str, column: str) -> bool:
    return any(c["name"] == column for c in sa.inspect(op.get_bind()).get_columns(table))


def create_standard_work() -> None:
    """sw01's tables, each only if missing."""
    if _missing("standard_work_assignments"):
        op.create_table(
            "standard_work_assignments",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("responsibility_key", sa.String(40), nullable=False),
            sa.Column("person_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("backup_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("escalate_to_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("due_time", sa.String(5), nullable=False),
            sa.Column("reason", sa.Text(), nullable=True),
            sa.Column("set_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("set_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_standard_work_assignments_id", "standard_work_assignments", ["id"])
        op.create_index("ix_standard_work_assignments_responsibility_key", "standard_work_assignments", ["responsibility_key"])
    if _missing("standard_work_procedures"):
        op.create_table(
            "standard_work_procedures",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("responsibility_key", sa.String(40), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("body", sa.Text(), nullable=False),
            sa.Column("video_url", sa.Text(), nullable=True),
            sa.Column("change_reason", sa.Text(), nullable=False),
            sa.Column("author_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("responsibility_key", "version", name="uq_standard_work_procedures_version"),
        )
        op.create_index("ix_standard_work_procedures_id", "standard_work_procedures", ["id"])
        op.create_index("ix_standard_work_procedures_responsibility_key", "standard_work_procedures", ["responsibility_key"])


def create_lsw() -> None:
    """lsw01's column and tables, each only if missing."""
    if not _has_column("standard_work_assignments", "provisional"):
        op.add_column("standard_work_assignments",
                      sa.Column("provisional", sa.Boolean(), nullable=False, server_default=sa.false()))
    made = []
    if _missing("lsw_proposals"):
        op.create_table(
            "lsw_proposals",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("proposal_id", sa.String(12), unique=True, nullable=True),
            _fk("author_user_id"),
            sa.Column("kind", sa.String(24), nullable=False),
            sa.Column("responsibility_key", sa.String(40), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        made.append("lsw_proposals")
    if _missing("lsw_proposal_revisions"):
        op.create_table(
            "lsw_proposal_revisions",
            sa.Column("id", sa.Integer(), primary_key=True),
            _fk("proposal_pk", "lsw_proposals.id"),
            sa.Column("rev", sa.Integer(), nullable=False),
            sa.Column("title", sa.String(200), nullable=False),
            sa.Column("detail", sa.Text(), nullable=False),
            sa.Column("frequency", sa.String(40), nullable=True),
            sa.Column("timing", sa.String(80), nullable=True),
            sa.Column("est_minutes", sa.Integer(), nullable=True),
            sa.Column("dependencies", sa.Text(), nullable=True),
            sa.Column("resources", sa.Text(), nullable=True),
            _fk("author_user_id"),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("proposal_pk", "rev", name="uq_lsw_proposal_revisions_rev"),
        )
        made.append("lsw_proposal_revisions")
    if _missing("lsw_proposal_events"):
        op.create_table(
            "lsw_proposal_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            _fk("proposal_pk", "lsw_proposals.id"),
            _fk("actor_user_id"),
            sa.Column("action", sa.String(24), nullable=False),
            sa.Column("note", sa.Text(), nullable=False),
            sa.Column("defer_until", sa.Date(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        made.append("lsw_proposal_events")
    if _missing("lsw_unplanned_work"):
        op.create_table(
            "lsw_unplanned_work",
            sa.Column("id", sa.Integer(), primary_key=True),
            _fk("user_id"),
            sa.Column("worked_on", sa.Date(), nullable=False),
            sa.Column("minutes", sa.Integer(), nullable=False),
            sa.Column("category", sa.String(24), nullable=False),
            sa.Column("what", sa.String(300), nullable=False),
            sa.Column("why", sa.Text(), nullable=True),
            sa.Column("recurring", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("responsibility_key", sa.String(40), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        made.append("lsw_unplanned_work")
    if _missing("lsw_assignment_responses"):
        op.create_table(
            "lsw_assignment_responses",
            sa.Column("id", sa.Integer(), primary_key=True),
            _fk("assignment_id", "standard_work_assignments.id"),
            _fk("user_id"),
            sa.Column("response", sa.String(12), nullable=False),
            sa.Column("note", sa.Text(), nullable=False),
            _fk("proposal_pk", "lsw_proposals.id", nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        made.append("lsw_assignment_responses")
    if _missing("lsw_absences"):
        op.create_table(
            "lsw_absences",
            sa.Column("id", sa.Integer(), primary_key=True),
            _fk("user_id"),
            sa.Column("first_day", sa.Date(), nullable=False),
            sa.Column("last_day", sa.Date(), nullable=False),
            sa.Column("note", sa.String(300), nullable=False),
            _fk("recorded_by_user_id"),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("cancelled_at", sa.DateTime(), nullable=True),
            _fk("cancelled_by_user_id", nullable=True),
        )
        made.append("lsw_absences")
    for t, col in (("lsw_proposals", "id"), ("lsw_proposals", "author_user_id"), ("lsw_proposal_revisions", "id"),
                   ("lsw_proposal_revisions", "proposal_pk"), ("lsw_proposal_events", "id"),
                   ("lsw_proposal_events", "proposal_pk"), ("lsw_unplanned_work", "id"), ("lsw_unplanned_work", "user_id"),
                   ("lsw_assignment_responses", "id"), ("lsw_assignment_responses", "assignment_id"),
                   ("lsw_absences", "id"), ("lsw_absences", "user_id")):
        if t in made:
            op.create_index(f"ix_{t}_{col}", t, [col])


def upgrade() -> None:
    create_standard_work()
    create_lsw()


def downgrade() -> None:
    conn = op.get_bind()
    held = sum(conn.execute(sa.text(f"select count(*) from {t}")).scalar() for t in TABLES)
    if held:
        raise RuntimeError("Standard work or LSW records exist; restore a backup instead of downgrading.")
    for t in TABLES:
        op.drop_table(t)
