"""
My Responsibilities (D-APP-61, LSW-2): what is assigned to me (proposed or official) and my answer to it; suggestions
about my own standard work and management's answers; unplanned work; days away.

  GET  /my-responsibilities/                  the page
  POST /my-responsibilities/suggest           a new suggestion
  GET  /my-responsibilities/s/{id}            one suggestion with its history (author, or an administrator)
  POST /my-responsibilities/s/{id}/revise     the author: a new version
  POST /my-responsibilities/s/{id}/clarify    the author: answer management's question
  POST /my-responsibilities/s/{id}/withdraw   the author
  POST /my-responsibilities/respond/{key}     agree with / accept an assignment, or raise concerns (becomes a suggestion)
  POST /my-responsibilities/unplanned         log unplanned work
  POST /my-responsibilities/absence           record my days away; POST .../absence/{id}/cancel

Writes only the LSW tables (lsw_*). In the real-data preview these are the only changes allowed (D-APP-61 item 3).
"""
from datetime import timedelta
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.auth import require_user
from app.database import get_db
from app.models.user import User
from app.services import lsw_service as ls
from app.services import standard_work_service as sw

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")
HOME = "/my-responsibilities/"


def _back(url: str, msg: str = "", error: str = "", anchor: str = "") -> RedirectResponse:
    q = f"?msg={quote(msg)}" if msg else f"?error={quote(error)}" if error else ""
    return RedirectResponse(url + q + (f"#{anchor}" if anchor else ""), status_code=303)


async def _form(request: Request) -> dict:
    return {k: v for k, v in (await request.form()).items() if isinstance(v, str)}


def my_assignments(db: Session, user: User) -> list:
    out = []
    for key, r in sw.RESPONSIBILITIES.items():
        a = sw.assignment(db, key)
        if a is None or user.id not in (a.person_user_id, a.backup_user_id):
            continue
        out.append({"r": r, "a": a, "role": "owner" if a.person_user_id == user.id else "backup",
                    "response": ls.my_response(db, a, user), "warnings": sw.warnings(a)})
    return out


@router.get("/", response_class=HTMLResponse)
def page(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user), msg: str = "", error: str = "",
         kind: str = "", key: str = ""):
    today = sw.local_now().date()
    week = ls.unplanned_for(db, user, today - timedelta(days=6))
    from app.services import my_actions_service as ma
    owned_questions = sum(1 for i in ma.my_issues(db, user) if i.status != "resolved")
    return templates.TemplateResponse("my_responsibilities/index.html", {
        "request": request, "user": user, "today": today, "assignments": my_assignments(db, user), "mine": ls.mine(db, user, today),
        "week": week, "week_sum": ls.unplanned_summary(week), "absences": ls.absences(db, user, today),
        "owned_questions": owned_questions, "R": sw.RESPONSIBILITIES, "kinds": ls.KINDS, "cats": ls.UNPLANNED_CATEGORIES,
        "status": ls.STATUS, "frequencies": sw.FREQUENCIES, "msg": msg, "error": error,
        "pre_kind": kind if kind in ls.KINDS else "", "pre_key": key if key in sw.RESPONSIBILITIES else ""})


@router.post("/suggest")
async def suggest(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    try:
        p = ls.submit(db, user, await _form(request))
    except ls.LswError as e:
        db.rollback()
        return _back(HOME, error=str(e), anchor="suggest")
    db.commit()
    return _back(f"{HOME}s/{p.id}", msg=f"{p.proposal_id} sent to management. You will see their answer here and on My Day.")


def _detail(request, db, user, pk, msg, error, manage):
    try:
        p = ls.get(db, pk)
    except ls.LswError:
        return RedirectResponse(HOME, status_code=303)
    if not ls.can_see(user, p):
        return RedirectResponse(HOME, status_code=303)
    today = sw.local_now().date()
    return templates.TemplateResponse("my_responsibilities/suggestion.html", {
        "request": request, "user": user, "v": ls.view(p, today), "p": p, "today": today, "kinds": ls.KINDS, "R": sw.RESPONSIBILITIES,
        "status": ls.STATUS, "labels": ls.ACTION_LABEL, "meaning": ls.APPROVAL_MEANING, "manage": manage and user.is_admin,
        "msg": msg, "error": error, "closed": ls.CLOSED})


@router.get("/s/{pk}", response_class=HTMLResponse)
def detail(pk: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_user), msg: str = "",
           error: str = ""):
    return _detail(request, db, user, pk, msg, error, manage=False)


def _author_action(db, user, pk, fn, ok):
    try:
        p = ls.get(db, pk)
        fn(p)
    except ls.LswError as e:
        db.rollback()
        return _back(f"{HOME}s/{pk}", error=str(e))
    db.commit()
    return _back(f"{HOME}s/{pk}", msg=ok)


@router.post("/s/{pk}/revise")
async def revise(pk: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    form = await _form(request)
    return _author_action(db, user, pk, lambda p: ls.revise(db, user, p, form), "New version saved and sent to management.")


@router.post("/s/{pk}/clarify")
async def clarify(pk: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    form = await _form(request)
    return _author_action(db, user, pk, lambda p: ls.clarify(db, user, p, form.get("note", "")), "Answer sent to management.")


@router.post("/s/{pk}/withdraw")
async def withdraw(pk: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    form = await _form(request)
    return _author_action(db, user, pk, lambda p: ls.withdraw(db, user, p, form.get("note", "")), "Withdrawn.")


@router.post("/respond/{key}")
async def respond(key: str, request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    form = await _form(request)
    try:
        sw.get(key)
        r = ls.respond(db, user, key, form.get("response", ""), form.get("note", ""))
    except (ls.LswError, sw.StandardWorkError) as e:
        db.rollback()
        return _back(HOME, error=str(e), anchor=f"a-{key}")
    db.commit()
    return _back(HOME, msg="Recorded." if r.response == "accepted" else "Your concerns were sent to management as a suggestion.",
                 anchor=f"a-{key}")


@router.post("/unplanned")
async def unplanned(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    form = await _form(request)
    back = form.get("back") if form.get("back") in ("/my-day/", HOME) else HOME
    try:
        ls.log_unplanned(db, user, form, sw.local_now().date())
    except ls.LswError as e:
        db.rollback()
        return _back(back, error=str(e), anchor="unplanned")
    db.commit()
    return _back(back, msg="Unplanned work logged.", anchor="unplanned")


@router.post("/absence")
async def absence(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    form = await _form(request)
    try:
        ls.record_absence(db, user, user, form.get("first_day", ""), form.get("last_day", ""), form.get("note", ""),
                          sw.local_now().date())
    except ls.LswError as e:
        db.rollback()
        return _back(HOME, error=str(e), anchor="away")
    db.commit()
    return _back(HOME, msg="Days away recorded. Your backup covers your standard work on those days.", anchor="away")


@router.post("/absence/{aid}/cancel")
def cancel(aid: int, db: Session = Depends(get_db), user: User = Depends(require_user)):
    try:
        ls.cancel_absence(db, user, aid)
    except ls.LswError as e:
        db.rollback()
        return _back(HOME, error=str(e), anchor="away")
    db.commit()
    return _back(HOME, msg="Absence cancelled.", anchor="away")
