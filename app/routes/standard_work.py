"""
Standard work (D-APP-51; docs/standard_work.md).

  /standard-work/                 administrators: every responsibility, its assignment, today's state, assign
  /standard-work/board            administrators: the management exception board (D-APP-61), read-only
  /standard-work/feedback/        administrators: employees' suggestions, unplanned work and absences (LSW-2); answer them
  /standard-work/{key}            anyone signed in: the procedure (current version), how completion is known, who does it
  /standard-work/{key}/print      the same, printable
  POST .../assign, .../procedure  administrators only

The work itself is done on the existing pages; these pages describe and assign it.
"""
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.auth import require_admin, require_user
from app.database import get_db
from app.models.user import User
from app.services import standard_work_service as svc
from app.services import user_service

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")
HOME = "/standard-work/"


def _ctx(db, key):
    r = svc.get(key)
    return {"r": r, "a": svc.assignment(db, key), "procs": svc.procedures(db, key), "frequencies": svc.FREQUENCIES}


@router.get("/", response_class=HTMLResponse)
def index(request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin), msg: str = "", error: str = ""):
    now = svc.local_now()
    rows = []
    for key, r in svc.RESPONSIBILITIES.items():
        a = svc.assignment(db, key)
        ev = svc.evaluate(db, key, a.person if a else user, now) if (a or key != "collections_followup") else None
        rows.append({"r": r, "a": a, "ev": ev, "history": svc.assignment_history(db, key)})
    return templates.TemplateResponse("standard_work/index.html", {
        "request": request, "rows": rows, "people": user_service.people(db).all(), "states": svc.STATES,
        "frequencies": svc.FREQUENCIES, "msg": msg, "error": error})


@router.get("/board", response_class=HTMLResponse)
def board(request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    """Management exception board (D-APP-61, LSW-1): read-only."""
    return templates.TemplateResponse("standard_work/board.html", {"request": request, "b": svc.board(db, user)})


# --- LSW-2 (D-APP-61): management's suggestion inbox. Defined before /{key} so "feedback" is not taken for a key. ---------

@router.get("/feedback/", response_class=HTMLResponse)
def feedback(request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin), msg: str = "", error: str = "",
             show: str = "open"):
    from datetime import timedelta
    from app.services import lsw_service as ls
    today = svc.local_now().date()
    vs = ls.inbox(db, today)
    shown = vs if show == "all" else [v for v in vs if v.status not in ("approved", "rejected", "withdrawn")]
    week = ls.unplanned_for(db, None, today - timedelta(days=6))
    return templates.TemplateResponse("standard_work/feedback.html", {
        "request": request, "user": user, "vs": shown, "all_count": len(vs), "show": show, "today": today, "status": ls.STATUS,
        "kinds": ls.KINDS, "R": svc.RESPONSIBILITIES, "week": week, "week_sum": ls.unplanned_summary(week),
        "absences": ls.absences(db, None, today), "people": user_service.people(db).all(), "msg": msg, "error": error,
        "late_days": ls.RESPONSE_DAYS,
        "counts": {"waiting": sum(1 for v in vs if v.awaiting_management), "late": sum(1 for v in vs if v.late),
                   "asked": sum(1 for v in vs if v.status == "awaiting_author"), "deferred": sum(1 for v in vs if v.status == "deferred")}})


@router.get("/feedback/{pk}", response_class=HTMLResponse)
def feedback_detail(pk: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin), msg: str = "",
                    error: str = ""):
    from app.routes.my_responsibilities import _detail
    return _detail(request, db, user, pk, msg, error, manage=True)


@router.post("/feedback/{pk}/act")
def feedback_act(pk: int, db: Session = Depends(get_db), user: User = Depends(require_admin), action: str = Form(""),
                 note: str = Form(""), defer_until: str = Form("")):
    from app.services import lsw_service as ls
    try:
        ls.act(db, user, ls.get(db, pk), action, note, defer_until, svc.local_now().date())
    except ls.LswError as e:
        db.rollback()
        return RedirectResponse(f"{HOME}feedback/{pk}?error={quote(str(e))}#answer", status_code=303)
    db.commit()
    return RedirectResponse(f"{HOME}feedback/{pk}?msg={quote('Answer recorded. The person sees it on My Day and My Responsibilities.')}",
                            status_code=303)


@router.post("/feedback/absence")
def feedback_absence(db: Session = Depends(get_db), user: User = Depends(require_admin), user_id: str = Form(""),
                     first_day: str = Form(""), last_day: str = Form(""), note: str = Form("")):
    from app.services import lsw_service as ls
    try:
        who = db.get(User, int(user_id)) if user_id.isdigit() else None
        if who is None:
            raise ls.LswError("Choose the person who is away.")
        ls.record_absence(db, user, who, first_day, last_day, note, svc.local_now().date())
    except ls.LswError as e:
        db.rollback()
        return RedirectResponse(f"{HOME}feedback/?error={quote(str(e))}#away", status_code=303)
    db.commit()
    return RedirectResponse(f"{HOME}feedback/?msg={quote('Absence recorded. The backup covers on those days.')}#away", status_code=303)


@router.get("/{key}", response_class=HTMLResponse)
def procedure(key: str, request: Request, db: Session = Depends(get_db), user: User = Depends(require_user),
              msg: str = "", error: str = ""):
    try:
        ctx = _ctx(db, key)
    except svc.StandardWorkError:
        return RedirectResponse("/my-actions/", status_code=303)
    return templates.TemplateResponse("standard_work/procedure.html", {"request": request, **ctx, "is_admin": user.is_admin,
                                                                       "msg": msg, "error": error})


@router.get("/{key}/print", response_class=HTMLResponse)
def printable(key: str, request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    try:
        ctx = _ctx(db, key)
    except svc.StandardWorkError:
        return RedirectResponse("/my-actions/", status_code=303)
    return templates.TemplateResponse("standard_work/print.html", {"request": request, **ctx})


@router.post("/{key}/assign")
def assign(key: str, db: Session = Depends(get_db), user: User = Depends(require_admin), person_id: str = Form(""),
           backup_id: str = Form(""), escalate_id: str = Form(""), due_time: str = Form(""), reason: str = Form(""),
           provisional: str = Form("")):
    try:
        svc.assign(db, user, key, person_id, backup_id, escalate_id, due_time, reason, provisional=provisional == "1")
    except svc.StandardWorkError as e:
        db.rollback()
        return RedirectResponse(f"{HOME}?error={quote(str(e))}#sw-{key}", status_code=303)
    db.commit()
    return RedirectResponse(f"{HOME}?msg={quote('Assignment saved. The earlier one is kept in its history.')}#sw-{key}", status_code=303)


@router.post("/{key}/procedure")
def revise(key: str, db: Session = Depends(get_db), user: User = Depends(require_admin), body: str = Form(""),
           video_url: str = Form(""), reason: str = Form("")):
    try:
        svc.revise(db, user, key, body, video_url, reason)
    except svc.StandardWorkError as e:
        db.rollback()
        return RedirectResponse(f"{HOME}{key}?error={quote(str(e))}#revise", status_code=303)
    db.commit()
    return RedirectResponse(f"{HOME}{key}?msg={quote('New version saved. Earlier versions are kept.')}", status_code=303)
