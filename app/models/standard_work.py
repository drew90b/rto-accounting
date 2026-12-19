"""
Standard work (D-APP-51; docs/standard_work.md). Two insert-only tables for slice SW-1:

  - standard_work_assignments: who does a responsibility, their backup, who is told when it can't be done, and the due
    time. The newest row per responsibility is current; earlier rows are the assignment history.
  - standard_work_procedures: versions of a responsibility's written procedure (steps, optional video link), with author,
    date and reason for the change. The newest version is current; a built-in first version ships in code.

The responsibilities themselves (frequency, completion and outcome criteria, link, evidence rule) are a code registry in
app/services/standard_work_service.py, because their evidence rules are code.
"""
from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, false
from sqlalchemy.orm import relationship

from app.database import Base


class StandardWorkAssignment(Base):
    __tablename__ = "standard_work_assignments"

    id = Column(Integer, primary_key=True, index=True)
    responsibility_key = Column(String(40), nullable=False, index=True)
    person_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)       # None: unassigned (recorded explicitly)
    backup_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    escalate_to_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    due_time = Column(String(5), nullable=False)                                  # HH:MM, America/Chicago
    reason = Column(Text, nullable=True)
    set_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    set_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    # LSW-2 (D-APP-61): a management proposal, shown labelled "Proposed", not yet the official assignment
    provisional = Column(Boolean, nullable=False, default=False, server_default=false())

    person = relationship("User", foreign_keys=[person_user_id])
    backup = relationship("User", foreign_keys=[backup_user_id])
    escalate_to = relationship("User", foreign_keys=[escalate_to_user_id])
    set_by = relationship("User", foreign_keys=[set_by_user_id])


class StandardWorkProcedure(Base):
    __tablename__ = "standard_work_procedures"
    __table_args__ = (UniqueConstraint("responsibility_key", "version", name="uq_standard_work_procedures_version"),)

    id = Column(Integer, primary_key=True, index=True)
    responsibility_key = Column(String(40), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    body = Column(Text, nullable=False)                    # steps, one per line
    video_url = Column(Text, nullable=True)
    change_reason = Column(Text, nullable=False)
    author_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    # LSW-4 (D-APP-63): a revision takes effect only when a DIFFERENT administrator approves it. Set once, never changed.
    approved_at = Column(DateTime, nullable=True)
    approved_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    rejected_at = Column(DateTime, nullable=True)
    rejected_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    review_note = Column(Text, nullable=True)

    author = relationship("User", foreign_keys=[author_user_id])
    approved_by = relationship("User", foreign_keys=[approved_by_user_id])
    rejected_by = relationship("User", foreign_keys=[rejected_by_user_id])
