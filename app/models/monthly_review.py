"""
Monthly Review workspace: issues, their history, owner review notes, and source attestations.

Spec: docs/specs/cash-financial-control-spec.md section 20 (Increment M). These tables organize WORK. They hold no
financial source data and nothing here verifies, reconciles or closes a month.

  review_issues         one action/issue for one month. Its identity, month, kind and automatic key are written
                        once; only status, owner, due date and the automatic-evidence columns ever change, and each
                        change is also written as an event
  review_issue_events   append-only history (created, assigned, status, due date, note, evidence, condition)
  review_notes          append-only owner review notes and decisions; a correction is a new note
  review_source_records append-only attestations that a record exists outside the app (coverage dates, where kept)
  review_issue_files    append-only supporting files on an issue (admins and the issue's owner)
  review_step_marks     append-only close-step confirmations, reviews and not-applicable decisions (latest per kind wins)
  review_entry_decisions append-only reviewer decisions to keep or exclude, in Monthly Review totals, a Frazer entry that a later
                        export no longer lists (latest per entry wins; the source upload and entry are never touched)

Listeners at the bottom refuse any DELETE, any UPDATE of an insert-only table, and any UPDATE of an issue's fixed columns.
"""
from datetime import datetime

from sqlalchemy import (
    JSON, Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, event, inspect,
)
from sqlalchemy.orm import relationship

from app.database import Base


class ReviewIssue(Base):
    __tablename__ = "review_issues"
    __table_args__ = (UniqueConstraint("month", "auto_key", name="uq_review_issue_month_auto_key"),)

    id = Column(Integer, primary_key=True, index=True)
    issue_id = Column(String(20), unique=True, nullable=True)               # RI-0001, set once after the first flush
    # ---- fixed at creation ----
    month = Column(Date, nullable=False, index=True)                         # first day of the month
    kind = Column(String(10), nullable=False)                                # manual | auto
    auto_key = Column(String(120), nullable=True)                            # stable per month for automatic issues
    category = Column(String(20), nullable=False)                            # records | coverage | mapping | payroll | reconciliation | other
    checklist_ref = Column(String(10), nullable=True)                        # CL-1..CL-6
    restricted = Column(Boolean, nullable=False, default=False)             # payroll: no amounts or names, ever
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=False, default="")
    links_json = Column(JSON, nullable=False, default=list)                  # [{"label": ..., "url": ...}], validated server side
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)   # null = the system
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    # ---- current state (each change also written as an event) ----
    status = Column(String(15), nullable=False, default="open")             # open | in_progress | waiting | resolved
    owner_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    due_date = Column(Date, nullable=True)
    due_is_proposed = Column(Boolean, nullable=False, default=False)         # a proposal (DEC-17/DEC-40), not agreed
    # ---- automatic evidence, kept apart from every human decision ----
    evidence_json = Column(JSON, nullable=True)
    evidence_updated_at = Column(DateTime, nullable=True)
    auto_active = Column(Boolean, nullable=False, default=True)             # does the detected condition still hold
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    owner = relationship("User", foreign_keys=[owner_user_id])
    created_by = relationship("User", foreign_keys=[created_by_user_id])
    events = relationship("ReviewIssueEvent", back_populates="issue", order_by="ReviewIssueEvent.id")


class ReviewIssueEvent(Base):
    __tablename__ = "review_issue_events"

    id = Column(Integer, primary_key=True, index=True)
    issue_pk = Column(Integer, ForeignKey("review_issues.id"), nullable=False, index=True)
    event_type = Column(String(20), nullable=False)       # created | assigned | status | due_date | note | evidence | cleared | returned
    from_value = Column(String(200), nullable=True)
    to_value = Column(String(200), nullable=True)
    body = Column(Text, nullable=False, default="")
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)           # null = the system
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    issue = relationship("ReviewIssue", back_populates="events")
    user = relationship("User", foreign_keys=[user_id])


class ReviewNote(Base):
    __tablename__ = "review_notes"

    id = Column(Integer, primary_key=True, index=True)
    month = Column(Date, nullable=False, index=True)
    note_type = Column(String(15), nullable=False)        # review | decision
    review_date = Column(Date, nullable=False)            # the business date of the review
    body = Column(Text, nullable=False)
    corrects_note_id = Column(Integer, ForeignKey("review_notes.id"), nullable=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)   # entered-at (REQ-AUD-01)

    user = relationship("User", foreign_keys=[user_id])


class ReviewSourceRecord(Base):
    __tablename__ = "review_source_records"

    id = Column(Integer, primary_key=True, index=True)
    month = Column(Date, nullable=False, index=True)
    source_key = Column(String(30), nullable=False)       # bank_statement | square | cash_count | payroll_weekly
    status = Column(String(30), nullable=False)           # received | not_required (proposed) | not_required_confirmed (second administrator)
    period_label = Column(String(60), nullable=False, default="")   # for payroll: the pay date (ISO)
    coverage_start = Column(Date, nullable=True)
    coverage_end = Column(Date, nullable=True)
    where_kept = Column(String(200), nullable=False, default="")
    note = Column(Text, nullable=False, default="")
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    user = relationship("User", foreign_keys=[user_id])


class ReviewStepMark(Base):
    """A person's recorded confirmation, review or not-applicable decision for one close step. Latest per (month, step, kind) wins."""
    __tablename__ = "review_step_marks"

    id = Column(Integer, primary_key=True, index=True)
    month = Column(Date, nullable=False, index=True)
    step_key = Column(String(10), nullable=False)          # CL-1 .. CL-6
    kind = Column(String(15), nullable=False)              # confirm | review | not_applicable
    action = Column(String(5), nullable=False)             # set | clear
    note = Column(Text, nullable=False, default="")
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    user = relationship("User", foreign_keys=[user_id])


class ReviewIssueFile(Base):
    """A supporting file added to an issue by an administrator or by the issue's owner. Stored outside the shared Documents list and
    served only through permission-checked routes (REQ-PRM-04)."""
    __tablename__ = "review_issue_files"

    id = Column(Integer, primary_key=True, index=True)
    issue_pk = Column(Integer, ForeignKey("review_issues.id"), nullable=False, index=True)
    original_filename = Column(String(255), nullable=False)
    stored_path = Column(String(500), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    sha256 = Column(String(64), nullable=False)
    note = Column(Text, nullable=False, default="")
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    issue = relationship("ReviewIssue", foreign_keys=[issue_pk])
    user = relationship("User", foreign_keys=[user_id])


class ReviewEntryDecision(Base):
    """A reviewer's decision about one Frazer transaction entry that an earlier upload holds and a later export covering its date does
    not list: keep it in the Monthly Review totals or exclude it from them. It changes only what the totals count. The entry and its
    upload are never edited, deleted or merged. Latest decision per Sequential ID wins, and it applies only while the entry's last
    holding upload is still `last_held_upload_id` (if a later export lists the entry again the decision lapses and is shown as lapsed)."""
    __tablename__ = "review_entry_decisions"

    id = Column(Integer, primary_key=True, index=True)
    identity = Column(String(40), nullable=False, index=True)               # Frazer Sequential ID
    choice = Column(String(10), nullable=False)                              # keep | exclude
    reason = Column(Text, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    # what the reviewer was shown, kept as it was
    last_held_upload_id = Column(Integer, ForeignKey("frazer_uploads.id"), nullable=False)
    held_in_json = Column(JSON, nullable=False, default=list)                # [[upload_id, pk], ...]
    not_listed_in_json = Column(JSON, nullable=False, default=list)          # [[upload_id, pk], ...]
    entry_date = Column(Date, nullable=False)
    amount = Column(String(20), nullable=False)
    description = Column(String(120), nullable=False, default="")
    entry_class = Column(String(30), nullable=False, default="")
    basis = Column(Text, nullable=False, default="")                         # why the app could not establish comparability itself

    user = relationship("User", foreign_keys=[user_id])
    __table_args__ = (CheckConstraint("choice in ('keep', 'exclude')", name="ck_review_entry_decision_choice"),)


class PreparationPolicySetting(Base):
    """An owner's explicit answer to a preparation policy question (PD-01, PD-02). Append-only: the latest row per key is the policy in
    force, every earlier row stays as history. With no row the conservative rule applies (two people). Never derived from how many
    administrators exist."""
    __tablename__ = "preparation_policy_settings"

    id = Column(Integer, primary_key=True, index=True)
    policy_key = Column(String(40), nullable=False, index=True)     # signoff_mode | not_required_mode
    value = Column(String(40), nullable=False)                      # signoff_mode: two_person | single_owner; not_required_mode: two_admin | single_admin
    reason = Column(Text, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    user = relationship("User", foreign_keys=[user_id])


class ReviewExportDate(Base):
    """An export date a person supplied for a Frazer snapshot upload that carries none, or their statement that it is Unknown. The upload
    itself is never changed. Latest row per upload wins; earlier rows stay as history."""
    __tablename__ = "review_export_dates"

    id = Column(Integer, primary_key=True, index=True)
    upload_id = Column(Integer, ForeignKey("frazer_uploads.id"), nullable=False, index=True)
    export_date = Column(Date, nullable=True)                       # null = stated as Unknown
    basis = Column(Text, nullable=False)                            # how the person knows (or why it is unknown)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    user = relationship("User", foreign_keys=[user_id])


class ImmutableReviewRecordError(RuntimeError):
    pass


_FIXED_ISSUE_COLUMNS = {"month", "kind", "auto_key", "category", "checklist_ref", "restricted", "title", "description",
                        "links_json", "created_by_user_id", "created_at"}
_INSERT_ONLY = (ReviewIssueEvent, ReviewNote, ReviewSourceRecord, ReviewStepMark, ReviewIssueFile, ReviewEntryDecision,
                PreparationPolicySetting, ReviewExportDate)


def _refuse_delete(mapper, connection, target):
    raise ImmutableReviewRecordError(f"{type(target).__name__} rows are never deleted.")


def _refuse_update_insert_only(mapper, connection, target):
    raise ImmutableReviewRecordError(f"{type(target).__name__} rows are never edited; add a new entry instead.")


def _refuse_fixed_issue_update(mapper, connection, target):
    state = inspect(target)
    for col in _FIXED_ISSUE_COLUMNS:
        h = state.attrs[col].history
        if h.has_changes():
            raise ImmutableReviewRecordError(f"Review issue column {col!r} is fixed once written.")
    h = state.attrs.issue_id.history
    if h.has_changes() and h.deleted and h.deleted[0] is not None:
        raise ImmutableReviewRecordError("A review issue's id is set once.")


for _model in (ReviewIssue, *_INSERT_ONLY):
    event.listen(_model, "before_delete", _refuse_delete)
for _model in _INSERT_ONLY:
    event.listen(_model, "before_update", _refuse_update_insert_only)
event.listen(ReviewIssue, "before_update", _refuse_fixed_issue_update)
