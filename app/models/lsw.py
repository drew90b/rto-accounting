"""
Leader Standard Work, slice LSW-2 (D-APP-61; docs/standard_work.md §12). Insert-only tables:

  - lsw_proposals: a suggestion from anyone: a new or changed responsibility, timing, duration, dependencies, resources,
    work to eliminate or automate, recurring unplanned work, something missing from a schedule, support needed, a problem
    or an idea. The header is fixed; the content lives in revisions.
  - lsw_proposal_revisions: each version of a suggestion's content. The newest is current; earlier ones are history.
  - lsw_proposal_events: everything that happened to it: submitted, revised, clarified, withdrawn (the author);
    acknowledged, clarification requested, approved, rejected, deferred (management). The status is derived from them.
  - lsw_unplanned_work: work someone did that no responsibility planned for, with roughly how long it took.
  - lsw_assignment_responses: the assigned person's answer to an assignment (agree or accept). Concerns become a
    suggestion, so they reach management through the same inbox.
  - lsw_absences: days a person is away; their backup covers their standard work on those days.
"""
from datetime import datetime

from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, false
from sqlalchemy.orm import relationship

from app.database import Base


class LswProposal(Base):
    __tablename__ = "lsw_proposals"

    id = Column(Integer, primary_key=True, index=True)
    proposal_id = Column(String(12), unique=True, nullable=True)            # SG-0001, set after the first flush
    author_user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    kind = Column(String(24), nullable=False)
    responsibility_key = Column(String(40), nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    author = relationship("User", foreign_keys=[author_user_id])
    revisions = relationship("LswProposalRevision", back_populates="proposal", order_by="LswProposalRevision.rev")
    events = relationship("LswProposalEvent", back_populates="proposal", order_by="LswProposalEvent.id")


class LswProposalRevision(Base):
    __tablename__ = "lsw_proposal_revisions"
    __table_args__ = (UniqueConstraint("proposal_pk", "rev", name="uq_lsw_proposal_revisions_rev"),)

    id = Column(Integer, primary_key=True, index=True)
    proposal_pk = Column(Integer, ForeignKey("lsw_proposals.id"), nullable=False, index=True)
    rev = Column(Integer, nullable=False)
    title = Column(String(200), nullable=False)
    detail = Column(Text, nullable=False, default="")
    frequency = Column(String(40), nullable=True)
    timing = Column(String(80), nullable=True)
    est_minutes = Column(Integer, nullable=True)
    dependencies = Column(Text, nullable=True)
    resources = Column(Text, nullable=True)
    author_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    proposal = relationship("LswProposal", back_populates="revisions")
    author = relationship("User", foreign_keys=[author_user_id])


class LswProposalEvent(Base):
    __tablename__ = "lsw_proposal_events"

    id = Column(Integer, primary_key=True, index=True)
    proposal_pk = Column(Integer, ForeignKey("lsw_proposals.id"), nullable=False, index=True)
    actor_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    action = Column(String(24), nullable=False)
    note = Column(Text, nullable=False, default="")
    defer_until = Column(Date, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    proposal = relationship("LswProposal", back_populates="events")
    actor = relationship("User", foreign_keys=[actor_user_id])


class LswUnplannedWork(Base):
    __tablename__ = "lsw_unplanned_work"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    worked_on = Column(Date, nullable=False)
    minutes = Column(Integer, nullable=False)
    category = Column(String(24), nullable=False)
    what = Column(String(300), nullable=False)
    why = Column(Text, nullable=True)
    recurring = Column(Boolean, nullable=False, default=False, server_default=false())
    responsibility_key = Column(String(40), nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    user = relationship("User", foreign_keys=[user_id])


class LswAssignmentResponse(Base):
    __tablename__ = "lsw_assignment_responses"

    id = Column(Integer, primary_key=True, index=True)
    assignment_id = Column(Integer, ForeignKey("standard_work_assignments.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    response = Column(String(12), nullable=False)                           # accepted | concerns
    note = Column(Text, nullable=False, default="")
    proposal_pk = Column(Integer, ForeignKey("lsw_proposals.id"), nullable=True)   # concerns: the suggestion they became
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    user = relationship("User", foreign_keys=[user_id])


class LswAbsence(Base):
    __tablename__ = "lsw_absences"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    first_day = Column(Date, nullable=False)
    last_day = Column(Date, nullable=False)
    note = Column(String(300), nullable=False, default="")
    recorded_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    cancelled_at = Column(DateTime, nullable=True)
    cancelled_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    user = relationship("User", foreign_keys=[user_id])
    recorded_by = relationship("User", foreign_keys=[recorded_by_user_id])


# --- LSW-3 (D-APP-63): Help Build Your Workday, operating days and schedules, the pilot, reviewed imports -----------------

class LswWorkdayItem(Base):
    """One thing a person told us about their workday, in answer to one onboarding question. Removing it stamps
    removed_at (the row stays). sent_at/proposal_pk record when it went to management inside their proposed standard work."""
    __tablename__ = "lsw_workday_items"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    question = Column(String(24), nullable=False)
    text = Column(String(300), nullable=False)
    minutes = Column(Integer, nullable=True)                 # roughly how long each time
    disposition = Column(String(12), nullable=True)          # keep | eliminate | automate | unsure
    mgmt_knows = Column(Boolean, nullable=True)              # False: management may not know this work is done
    other_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)   # who they wait on, or remind
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    removed_at = Column(DateTime, nullable=True)
    sent_at = Column(DateTime, nullable=True)
    proposal_pk = Column(Integer, ForeignKey("lsw_proposals.id"), nullable=True)

    user = relationship("User", foreign_keys=[user_id])
    other = relationship("User", foreign_keys=[other_user_id])


class LswWorkdayMark(Base):
    """A question answered with "nothing for this one", or the onboarding put off for later ("later")."""
    __tablename__ = "lsw_workday_marks"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    question = Column(String(24), nullable=False)
    mark = Column(String(12), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class LswSchedule(Base):
    """Operating days. user_id NULL: the business's operating days; otherwise one person's working days. Insert-only:
    the newest row for the business (or a person) is in force. weekdays holds digits, Monday = 0 ("012345" = Mon-Sat)."""
    __tablename__ = "lsw_schedules"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    weekdays = Column(String(7), nullable=True)               # NULL on a person: back to the business's days
    note = Column(String(300), nullable=False, default="")
    set_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    user = relationship("User", foreign_keys=[user_id])
    set_by = relationship("User", foreign_keys=[set_by_user_id])


class LswPilot(Base):
    """A standard work pilot window (D-APP-63: two weeks). The newest one not cancelled is in force."""
    __tablename__ = "lsw_pilots"

    id = Column(Integer, primary_key=True, index=True)
    first_day = Column(Date, nullable=False)
    last_day = Column(Date, nullable=False)
    purpose = Column(Text, nullable=False)
    set_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    cancelled_at = Column(DateTime, nullable=True)

    set_by = relationship("User", foreign_keys=[set_by_user_id])


class LswImport(Base):
    """A reviewed import of preview records into this database (app/scripts/lsw_import.py). One row per source file:
    the same file is never imported twice."""
    __tablename__ = "lsw_imports"

    id = Column(Integer, primary_key=True, index=True)
    source_sha256 = Column(String(64), unique=True, nullable=False)
    source_label = Column(String(200), nullable=False)
    counts = Column(Text, nullable=False)                     # JSON: what was imported
    approved_by = Column(String(100), nullable=False)          # the person who reviewed the dry run and approved it
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
