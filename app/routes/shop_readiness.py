"""
Shop Readiness: the top-five list with each car's next action, outstanding parts, and the cars ready for the
sales handoff. Open to any signed-in user, like Parts. No route here writes a Unit.
"""
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.auth import require_user
from app.database import get_db
from app.models.shop_readiness import ShopAction, ShopPriority
from app.models.unit import Unit
from app.models.user import User
from app.services import shop_readiness_service as svc
from app.services.shop_service import ShopError

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")
HOME = "/shop/readiness/"


def _get(db: Session, model, pk, what: str):
    row = db.query(model).filter(model.id == pk).first() if str(pk).isdigit() else None
    if row is None:
        raise HTTPException(404, f"No such {what}.")
    return row


def _do(db: Session, action, done: str) -> RedirectResponse:
    """Run one change; back to the list with what happened, or with why it could not be recorded."""
    try:
        action()
        db.commit()
        return RedirectResponse(f"{HOME}?msg={quote(done)}", status_code=303)
    except ShopError as e:
        db.rollback()
        return RedirectResponse(f"{HOME}?error={quote(str(e))}", status_code=303)


@router.get("/", response_class=HTMLResponse)
def readiness(request: Request, db: Session = Depends(get_db), msg: str = "", error: str = ""):
    return templates.TemplateResponse("shop/readiness.html", {"request": request, "msg": msg, "error": error, **svc.board(db)})


@router.post("/mark")
def mark(db: Session = Depends(get_db), user: User = Depends(require_user), unit_id: str = Form("")):
    if not unit_id.strip():
        return RedirectResponse(f"{HOME}?error={quote('Choose a vehicle to add.')}", status_code=303)
    unit = _get(db, Unit, unit_id, "vehicle")
    return _do(db, lambda: svc.mark(db, user, unit), "Added to the list.")


@router.post("/priorities/{priority_id}/remove")
def unmark(priority_id: int, db: Session = Depends(get_db), user: User = Depends(require_user)):
    p = _get(db, ShopPriority, priority_id, "list entry")
    return _do(db, lambda: svc.unmark(db, user, p), "Taken off the list.")


@router.post("/priorities/{priority_id}/move")
def move(priority_id: int, db: Session = Depends(get_db), user: User = Depends(require_user), direction: str = Form("up")):
    p = _get(db, ShopPriority, priority_id, "list entry")
    return _do(db, lambda: svc.move(db, user, p, "down" if direction == "down" else "up"), "")


@router.post("/vehicles/{unit_id}/action")
def set_action(unit_id: int, db: Session = Depends(get_db), user: User = Depends(require_user),
               description: str = Form(""), owner_name: str = Form(""), due_date: str = Form("")):
    unit = _get(db, Unit, unit_id, "vehicle")
    return _do(db, lambda: svc.set_action(db, user, unit, description, owner_name, due_date), "Next action saved.")


@router.post("/actions/{action_id}/done")
def complete_action(action_id: int, db: Session = Depends(get_db), user: User = Depends(require_user)):
    a = _get(db, ShopAction, action_id, "action")
    return _do(db, lambda: svc.complete_action(db, user, a),
               "Action marked done. The car's status has not changed; give it its next action.")


@router.post("/actions/{action_id}/cancel")
def cancel_action(action_id: int, db: Session = Depends(get_db), user: User = Depends(require_user), reason: str = Form("")):
    a = _get(db, ShopAction, action_id, "action")
    return _do(db, lambda: svc.cancel_action(db, user, a, reason), "Action cancelled.")
