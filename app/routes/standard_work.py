"""
Standard work (D-APP-51; docs/standard_work.md).

  /standard-work/                 administrators: every responsibility, its assignment, today's state, assign
  /standard-work/board            administrators: the management exception board (D-APP-61), read-only
  /standard-work/feedback/        administrators: employees' suggestions, unplanned work and absences (LSW-2); answer them
  /standard-work/workday-review   administrators: consolidated review of everyone's Help Build Your Workday (LSW-3)
  /standard-work/schedule         administrators: operating days (Saturdays...) and personal working days (LSW-3)
  /standard-work/pilot            administrators: the two-week standard work pilot window and its review (LSW-3)
  /standard-work/{key}            anyone signed in: the procedure (current version), how completion is known, who does it
  /standard-work/{key}/print      the same, printable
  POST .../assign, .../procedure  administrators only
  POST /standard-work/cash_count/done  the cash counter, their backup or an administrator: today's count is filed (one tap)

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
    return {"r": r, "a": svc.assignment(db, key), "procs": svc.procedures(db, key), "frequencies": svc.FREQUENCIES,
            "reviews": svc.procedure_reviews(db, key)}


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


# --- LSW-3 (D-APP-63): consolidated workday review, operating days, pilot. Defined before /{key}. ----------------------------

@router.get("/workday-review", response_class=HTMLResponse)
def workday_review(request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    from app.services import workday_service as wd
    today = svc.local_now().date()
    return templates.TemplateResponse("standard_work/workday_review.html", {
        "request": request, "rv": wd.review(db, today), "Q": wd.Q, "D": wd.DISPOSITIONS, "total": len(wd.QUESTIONS)})


@router.get("/schedule", response_class=HTMLResponse)
def schedule(request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin), msg: str = "", error: str = ""):
    from app.services import lsw_service as ls
    ls.sync_schedules(db)
    people = [u for u in user_service.people(db).all() if user_service.can_sign_in(u)]
    return templates.TemplateResponse("standard_work/schedule.html", {
        "request": request, "business": ls.days_for(), "people": people, "personal": ls._SCHED["people"],
        "names": ls.DAY_NAMES, "label": ls.days_label, "history": ls.schedule_history(db), "msg": msg, "error": error})


@router.post("/schedule")
async def schedule_set(request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    from app.services import lsw_service as ls
    f = await request.form()
    try:
        uid = str(f.get("user_id") or "")
        who = db.get(User, int(uid)) if uid.isdigit() else None
        if uid and who is None:
            raise ls.LswError("Choose a person.")
        ls.set_schedule(db, user, who, f.getlist("days"), str(f.get("note") or ""))
    except ls.LswError as e:
        db.rollback()
        return RedirectResponse(f"{HOME}schedule?error={quote(str(e))}", status_code=303)
    db.commit()
    return RedirectResponse(f"{HOME}schedule?msg={quote('Saved. Due times, overdue and backup cover follow it from now on.')}",
                            status_code=303)


@router.get("/pilot", response_class=HTMLResponse)
def pilot(request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin), msg: str = "", error: str = ""):
    from app.models.lsw import LswPilot
    today = svc.local_now().date()
    pv = svc.current_pilot(db, today)
    return templates.TemplateResponse("standard_work/pilot.html", {
        "request": request, "pv": pv, "rv": svc.pilot_review(db, pv, today, user) if pv else None, "today": today,
        "history": db.query(LswPilot).order_by(LswPilot.id.desc()).all(), "purpose": svc.PILOT_PURPOSE, "msg": msg, "error": error})


@router.post("/pilot")
def pilot_set(db: Session = Depends(get_db), user: User = Depends(require_admin), first_day: str = Form(""), weeks: str = Form("2"),
              purpose: str = Form("")):
    from datetime import date
    try:
        first = date.fromisoformat(first_day)
        svc.set_pilot(db, user, first, purpose, int(weeks) if weeks.isdigit() else 2)
    except (ValueError, svc.StandardWorkError) as e:
        db.rollback()
        msg = str(e) if isinstance(e, svc.StandardWorkError) else "Give the first day as a date."
        return RedirectResponse(f"{HOME}pilot?error={quote(msg)}", status_code=303)
    db.commit()
    return RedirectResponse(f"{HOME}pilot?msg={quote('Pilot window saved. The board and My Day show it.')}", status_code=303)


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
    return templates.TemplateResponse("standard_work/procedure.html", {"request": request, **ctx, "is_admin": user.is_admin, "user_id": user.id,
                                                                       "msg": msg, "error": error})


@router.post("/cash_count/done")
def cash_count_done(db: Session = Depends(get_db), user: User = Depends(require_user)):
    """One tap: today's count is done and the sheet filed (D-APP-70). The service checks who may record it."""
    try:
        svc.record_cash_count(db, user)
    except (svc.StandardWorkError, ValueError) as e:
        db.rollback()
        return RedirectResponse(f"/standard-work/cash_count?error={quote(str(e))}", status_code=303)
    db.commit()
    return RedirectResponse(f"/standard-work/cash_count?msg={quote('Count recorded for today.')}", status_code=303)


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
    return RedirectResponse(f"{HOME}{key}?msg={quote('Saved. It takes effect when a second administrator approves it; until then everyone sees the current version.')}#review",
                            status_code=303)


@router.post("/{key}/procedure/review")
def review_revision(key: str, db: Session = Depends(get_db), user: User = Depends(require_admin), proc_id: str = Form(""),
                    action: str = Form(""), note: str = Form("")):
    """LSW-4 (D-APP-63): a second administrator approves or rejects a procedure revision."""
    try:
        svc.review_revision(db, user, int(proc_id) if proc_id.isdigit() else 0, action, note)
    except svc.StandardWorkError as e:
        db.rollback()
        return RedirectResponse(f"{HOME}{key}?error={quote(str(e))}#review", status_code=303)
    db.commit()
    msg = "Approved: this version is now in force." if action == "approve" else "Not approved. The author sees why."
    return RedirectResponse(f"{HOME}{key}?msg={quote(msg)}", status_code=303)
