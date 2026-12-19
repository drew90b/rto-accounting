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
