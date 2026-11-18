"""
Shop Readiness: the shop's short priority list and each car's next action.

Two tables, both shop records only. Neither changes a Unit: units.status is read here and never written
(REQ-SO-01). Completing an action, or receiving a part, does not make a car Frontline ready; that status is
set where it has always been set.

Nothing is deleted. A car leaves the list by being marked removed; an action is completed or cancelled, each
with who and when.
"""
from datetime import datetime

from sqlalchemy import Column, Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from app.database import Base


class ShopPriority(Base):
    """One car's place on the top-five list. removed_at is NULL while it is on the list."""
    __tablename__ = "shop_priorities"

    id = Column(Integer, primary_key=True, index=True)
    unit_id = Column(Integer, ForeignKey("units.id"), nullable=False, index=True)
    position = Column(Integer, nullable=False)          # lower is higher on the list; gaps are fine
    added_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    added_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    removed_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    removed_at = Column(DateTime, nullable=True)

    unit = relationship("Unit")
    added_by = relationship("User", foreign_keys=[added_by_user_id])


class ShopAction(Base):
    """One next action for a car: what, who owns it, and when it is due. A car has at most one open action."""
    __tablename__ = "shop_actions"

    id = Column(Integer, primary_key=True, index=True)
    unit_id = Column(Integer, ForeignKey("units.id"), nullable=False, index=True)
    description = Column(String(200), nullable=False)
    owner_name = Column(String(60), nullable=False)     # a name as written: the owner need not have a login
    due_date = Column(Date, nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    completed_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    completed_at = Column(DateTime, nullable=True)
    cancelled_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    cancelled_at = Column(DateTime, nullable=True)
    cancel_reason = Column(Text, nullable=True)

    unit = relationship("Unit")
    created_by = relationship("User", foreign_keys=[created_by_user_id])
    completed_by = relationship("User", foreign_keys=[completed_by_user_id])

    @property
    def is_open(self) -> bool:
        return self.completed_at is None and self.cancelled_at is None
