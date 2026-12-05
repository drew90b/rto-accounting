"""
Shop Readiness: the top-five list, each car's next action, and the cars ready for the sales handoff.

Reuses what already exists: the vehicle statuses on units (read only) and the Parts records through
shop_service (outstanding quantity, shipment expected dates, bins). Writes only shop_priorities and
shop_actions. Never writes a Unit: finishing an action or receiving the last part leaves units.status as it
was. A car shows under "ready for the sales handoff" only once its status is Frontline ready, and that is set
where vehicle status has always been set. The caller commits.
"""
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.models.enums import UnitStatus
from app.models.shop_readiness import ShopAction, ShopPriority
from app.models.unit import Unit
from app.models.user import User
from app.services import shop_service as svc
from app.services.shop_service import ShopError

TOP_LIMIT = 5


@dataclass
class PartView:
    description: str
    outstanding: int
    expected: Optional[date]          # earliest expected delivery among its shipments, when one is recorded
    in_hand: bool                     # bought in person; only waiting to be put away
    line_id: int = 0


@dataclass
class CarView:
    unit: Unit
    status_label: str
    priority: Optional[ShopPriority] = None
    action: Optional[ShopAction] = None           # the open next action, if any
    overdue: bool = False
    parts: list = field(default_factory=list)     # [PartView] still outstanding
    stored: list = field(default_factory=list)    # [(bin name, usable units)] already received
    last_done: Optional[ShopAction] = None


def _car(db: Session, unit: Unit, today: date, priority: Optional[ShopPriority] = None) -> CarView:
    views = svc.unit_lines(db, unit)
    parts = []
    for v in views:
        if not v.outstanding:
            continue
        dates = [s.expected_date for s, _ in v.open_shipments if s.expected_date]      # arrived shipments don't count
        parts.append(PartView(v.line.description, v.outstanding, min(dates) if dates else None,
                              v.line.fulfilment == "in_hand", v.line.id))
    actions = db.query(ShopAction).filter(ShopAction.unit_id == unit.id).order_by(ShopAction.id.desc()).all()
    action = next((a for a in actions if a.is_open), None)
    return CarView(unit=unit, status_label=svc.STATUS_LABELS.get(unit.status, ""), priority=priority, action=action,
                   overdue=bool(action and action.due_date < today), parts=parts,
                   stored=svc.unit_summary(views)["stored"],
                   last_done=next((a for a in actions if a.completed_at is not None), None))


def _on_list(db: Session) -> list:
    return (db.query(ShopPriority).filter(ShopPriority.removed_at.is_(None))
            .order_by(ShopPriority.position, ShopPriority.id).all())


def board(db: Session, today: Optional[date] = None) -> dict:
    """
    top      the marked cars that are not Frontline ready, in list order
    handoff  every car whose status is Frontline ready, marked or not
    choices  cars in progress that could be marked
    """
    today = today or date.today()
    marked = _on_list(db)
    by_unit = {p.unit_id: p for p in marked}
    top = [_car(db, p.unit, today, p) for p in marked if p.unit.status != UnitStatus.frontline_ready]
    ready = db.query(Unit).filter(Unit.status == UnitStatus.frontline_ready).order_by(Unit.unit_id, Unit.id).all()
    handoff = [_car(db, u, today, by_unit.get(u.id)) for u in ready]
    choices = (db.query(Unit).filter(Unit.status.in_(svc.IN_PROGRESS_STATUSES), Unit.id.notin_(list(by_unit) or [0]))
               .order_by(Unit.unit_id, Unit.id).all())
    owners = sorted({a.owner_name for a in db.query(ShopAction).all()}
                    | {u.display_name for u in db.query(User).filter(User.active.is_(True)).all()})
    return {"top": top, "handoff": handoff, "choices": choices, "owners": owners, "limit": TOP_LIMIT,
            "full": len(top) >= TOP_LIMIT, "today": today}


def _counted(db: Session) -> list:
    """Marked cars that still take a place: a Frontline ready car has left the shop's list."""
    return [p for p in _on_list(db) if p.unit.status != UnitStatus.frontline_ready]


def mark(db: Session, user: User, unit: Unit) -> ShopPriority:
    if unit.status not in svc.IN_PROGRESS_STATUSES:
        raise ShopError(f"{unit.unit_id or 'That vehicle'} is {svc.STATUS_LABELS.get(unit.status, 'not in progress').lower()}; "
                        "only a vehicle still in progress can be marked.")
    current = _on_list(db)
    if any(p.unit_id == unit.id for p in current):
        raise ShopError("That vehicle is already on the list.")
    if len(_counted(db)) >= TOP_LIMIT:
        raise ShopError(f"The list already has {TOP_LIMIT} cars. Take one off first.")
    p = ShopPriority(unit_id=unit.id, position=max((x.position for x in current), default=0) + 1,
                     added_by_user_id=user.id)
    db.add(p)
    db.flush()
    return p


def unmark(db: Session, user: User, priority: ShopPriority) -> None:
    if priority.removed_at is not None:
        raise ShopError("That vehicle was already taken off the list.")
    priority.removed_by_user_id, priority.removed_at = user.id, datetime.utcnow()
    db.flush()


def move(db: Session, user: User, priority: ShopPriority, direction: str) -> None:
    """Swap places with the neighbour above ("up") or below ("down"). At the end of the list it does nothing."""
    if priority.removed_at is not None:
        raise ShopError("That vehicle is not on the list.")
    order = _counted(db)
    if priority not in order:
        return
    i = order.index(priority)
    j = i - 1 if direction == "up" else i + 1
    if 0 <= j < len(order):
        other = order[j]
        priority.position, other.position = other.position, priority.position
        db.flush()


def set_action(db: Session, user: User, unit: Unit, description: str, owner_name: str, due: str) -> ShopAction:
    """Give a car its next action. A car has one open action at a time: finish or cancel the current one first."""
    description, owner_name = (description or "").strip(), (owner_name or "").strip()
    if not description:
        raise ShopError("Say what the next action is.")
    if not owner_name:
        raise ShopError("Say who owns the action.")
    if len(description) > 200 or len(owner_name) > 60:
        raise ShopError("That text is too long.")
    try:
        due_date = date.fromisoformat((due or "").strip())
    except ValueError:
        raise ShopError("Enter the due date.")
    if any(a.is_open for a in db.query(ShopAction).filter(ShopAction.unit_id == unit.id)):
        raise ShopError("This car already has a next action. Mark it done or cancel it first.")
    action = ShopAction(unit_id=unit.id, description=description, owner_name=owner_name, due_date=due_date,
                        created_by_user_id=user.id)
    db.add(action)
    db.flush()
    return action


def complete_action(db: Session, user: User, action: ShopAction) -> None:
    """Mark an action done. This records the action only: the car's status is not touched."""
    if not action.is_open:
        raise ShopError("That action is already closed.")
    action.completed_by_user_id, action.completed_at = user.id, datetime.utcnow()
    db.flush()


def cancel_action(db: Session, user: User, action: ShopAction, reason: str) -> None:
    if not action.is_open:
        raise ShopError("That action is already closed.")
    reason = (reason or "").strip()
    if not reason:
        raise ShopError("A reason is required.")
    action.cancelled_by_user_id, action.cancelled_at, action.cancel_reason = user.id, datetime.utcnow(), reason
    db.flush()
