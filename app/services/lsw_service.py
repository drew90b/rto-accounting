"""
Leader Standard Work, slice LSW-2 (D-APP-61; docs/standard_work.md §12): employees take part in designing their own
standard work, and management's answers are visible to them.

Rules enforced:
  - Anyone signed in can make a suggestion. The kinds are listed in KINDS. A suggestion has a title; the other fields
    (frequency, timing, minutes, dependencies, resources, the responsibility it concerns) are optional.
  - Suggestions are insert-only. Changing one adds a revision; the earlier versions stay in its history. Everything that
    happens to it is an event, and its status is derived from the events, never stored.
  - The author sees their own suggestions and every answer. Employees never see other people's suggestions; administrators
    see all of them.
  - Management can acknowledge (an answer, not a decision), ask for clarification, approve, reject or defer. Rejecting
    needs an explanation; deferring needs a reason and the date it comes back; asking for clarification needs the question.
    An administrator never decides their own suggestion: a different administrator does.
  - The clock: a suggestion waits on management from its latest submission, revision or clarification, or from the day a
    deferral runs out. Only a decision or a clarification request stops it. An acknowledgement is shown to the author but
    does not stop the clock, so activity is never mistaken for an answer.
  - Approval is agreement, not an assignment. A new or changed responsibility becomes official only when an administrator
    assigns it and the person accepts it (assignment responses).
  - Concerns about an assignment become a suggestion about that responsibility, so they reach management through the same
    inbox. Agreeing or accepting is recorded per assignment version.
  - Unplanned work: what, roughly how long (1 to 720 minutes), a category, optionally why it was unplanned and whether it
    keeps happening. Insert-only; a person logs only their own, for today or the 13 days before.
  - Absences: a person records their own days away (an administrator can record anyone's). While someone is away, their
    backup covers their standard work. An absence can be cancelled, never edited; the record keeps who and when.
  - No customer names or amounts are asked for. Free text is the author's.

Caller must db.commit().
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from app.models.lsw import (LswAbsence, LswAssignmentResponse, LswProposal, LswProposalEvent, LswProposalRevision,
                            LswSchedule, LswUnplannedWork)
from app.models.user import User
from app.services import business_calendar as bc

KINDS = {
    "new_responsibility": "A new responsibility",
    "change": "Change an existing responsibility",
    "timing": "Frequency or timing",
    "duration": "How long it really takes",
    "dependency": "It depends on something or someone else",
    "resources": "Resources needed",
    "eliminate": "Work that could be eliminated",
    "automate": "Work that could be automated",
    "unplanned_recurring": "Unplanned work that keeps coming back",
    "missing": "Something missing from my schedule",
    "support": "Support needed from management",
    "problem": "A problem",
    "idea": "Another idea",
    "workday": "My workday: proposed standard work (Help Build Your Workday)",
}
GENERATED_KINDS = ("workday",)    # made by the app from a person's answers, not chosen on the suggestion form
UNPLANNED_CATEGORIES = {
    "customer": "Customer or walk-in",
    "vehicle": "Vehicle or shop",
    "paperwork": "Paperwork or records",
    "system": "System or computer problem",
    "rework": "Fixing or redoing something",
    "covering": "Covering for someone",
    "errand": "Errand or pickup",
    "other": "Other",
}
STATUS = {
    "awaiting_management": "Waiting for management",
    "acknowledged": "Acknowledged: decision pending",
    "awaiting_author": "Management asked you a question",
    "deferred": "Deferred",
    "approved": "Approved",
    "rejected": "Not approved",
    "withdrawn": "Withdrawn",
}
ACTION_LABEL = {
    "submitted": "Submitted", "revised": "Revised", "clarified": "Answered the question", "withdrawn": "Withdrawn",
    "acknowledged": "Acknowledged", "clarification_requested": "Asked for clarification", "approved": "Approved",
    "rejected": "Not approved", "deferred": "Deferred",
}
AUTHOR_ACTIONS = ("submitted", "revised", "clarified", "withdrawn")
MANAGEMENT_ACTIONS = ("acknowledged", "clarification_requested", "approved", "rejected", "deferred")
DECISIONS = ("clarification_requested", "approved", "rejected", "deferred")
CLOSED = ("approved", "withdrawn")
RESPONSE_DAYS = 2                 # provisional (D-APP-61): management answers a suggestion within 2 workdays
MIN_EXPLANATION = 10
APPROVAL_MEANING = ("Approved means management agrees. A new or changed responsibility becomes official only when an "
                    "administrator assigns it and the person accepts it.")


class LswError(ValueError):
    pass


def _today() -> date:
    from app.services.standard_work_service import local_now
    return local_now().date()


def _text(raw, limit: int) -> str:
    return (raw or "").strip()[:limit]


def _int(raw, lo: int, hi: int, what: str) -> Optional[int]:
    raw = str(raw or "").strip()
    if not raw:
        return None
    if not raw.isdigit() or not lo <= int(raw) <= hi:
        raise LswError(f"{what} must be a whole number from {lo} to {hi}.")
    return int(raw)


def _date(raw, what: str) -> date:
    try:
        return date.fromisoformat(str(raw or "").strip())
    except ValueError:
        raise LswError(f"Give {what} as a date.")


def _key(raw) -> Optional[str]:
    from app.services import standard_work_service as sw
    k = (raw or "").strip()
    if not k:
        return None
    if k not in sw.RESPONSIBILITIES:
        raise LswError("Choose a responsibility from the list.")
    return k


# --- suggestions --------------------------------------------------------------------------------------------------------

@dataclass
class View:
    p: LswProposal
    current: LswProposalRevision
    status: str
    waiting_since: Optional[date]          # Central date the management clock started (None: not waiting on management)
    waiting_days: int                      # workdays waiting (0 when not waiting)
    late: bool
    last_answer: Optional[LswProposalEvent]   # the newest management event, shown to the author

    @property
    def awaiting_management(self) -> bool:
        return self.status in ("awaiting_management", "acknowledged")


def _local_date(dt: Optional[datetime]) -> Optional[date]:
    from app.services.standard_work_service import _local_date as ld
    return ld(dt)


def workdays_between(start: date, end: date) -> int:
    """Operating days after `start` up to and including `end` (0 if end <= start)."""
    n, d = 0, start
    while d < end:
        d += timedelta(days=1)
        if operating_day(d):
            n += 1
    return n


# --- operating days and personal schedules (LSW-3, D-APP-63) ------------------------------------------------------------
# Standard work runs on the business's OPERATING days (default Monday to Friday; an administrator can add Saturday or any
# day), less the business calendar's holidays. A person may have their own working days; on a day the business is open but
# they are not scheduled, their backup covers, exactly as for a day away. The accounting close calendar (Monthly Review
# workday numbers) is separate and does not change when the shop opens on Saturdays.

DEFAULT_OPERATING = "01234"
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_SCHED = {"business": DEFAULT_OPERATING, "people": {}}


def sync_schedules(db: Session) -> dict:
    """Put the newest saved operating days and personal schedules in force (cheap; called by the pages that use them)."""
    business, people = DEFAULT_OPERATING, {}
    for r in db.query(LswSchedule).order_by(LswSchedule.id).all():
        if r.user_id is None:
            business = r.weekdays or DEFAULT_OPERATING
        elif r.weekdays:
            people[r.user_id] = r.weekdays
        else:
            people.pop(r.user_id, None)
    _SCHED["business"], _SCHED["people"] = business, people
    return _SCHED


def days_for(user_id: Optional[int] = None) -> str:
    return (_SCHED["people"].get(user_id) if user_id else None) or _SCHED["business"]


def days_label(days: str) -> str:
    names = [DAY_NAMES[int(c)][:3] for c in sorted(days)]
    if days == "01234":
        return "Monday to Friday"
    if days == "012345":
        return "Monday to Saturday"
    return ", ".join(names)


def operating_day(d: date, user_id: Optional[int] = None) -> bool:
    """Open for business on d (and, given a person, they are scheduled to work)."""
    return bc.holiday_name(d) is None and str(d.weekday()) in _SCHED["business"] and str(d.weekday()) in days_for(user_id)


def set_schedule(db: Session, admin: User, who: Optional[User], weekdays, note: str) -> LswSchedule:
    """who=None sets the business's operating days. For a person, an empty list returns them to the business's days."""
    if not getattr(admin, "is_admin", False):
        raise LswError("Only an administrator sets operating days and schedules.")
    days = "".join(sorted({str(int(x)) for x in (weekdays or []) if str(x).isdigit() and 0 <= int(x) <= 6}))
    if who is None and not days:
        raise LswError("Choose at least one operating day.")
    note = _text(note, 300)
    if not note:
        raise LswError("Say why (for example: the shop opens Saturdays from January).")
    row = LswSchedule(user_id=who.id if who else None, weekdays=days or None, note=note, set_by_user_id=admin.id)
    db.add(row)
    db.flush()
    sync_schedules(db)
    return row


def schedule_history(db: Session) -> list:
    return db.query(LswSchedule).order_by(LswSchedule.id.desc()).all()


def off(db: Session, user_id: Optional[int], day_: date) -> Optional[str]:
    """Why this person is not working today although the business is open (away, or not scheduled), or None."""
    if user_id is None:
        return None
    a = away(db, user_id, day_)
    if a is not None:
        return "away" + (f" ({a.note})" if a.note else "")
    if operating_day(day_) and not operating_day(day_, user_id):
        return f"not scheduled on {DAY_NAMES[day_.weekday()]}s"
    return None


def view(p: LswProposal, today: date) -> View:
    status, since, last_answer = "awaiting_management", _local_date(p.created_at), None
    for e in p.events:
        a = e.action
        if a in MANAGEMENT_ACTIONS:
            last_answer = e
        if a in ("submitted", "revised", "clarified"):
            status, since = "awaiting_management", _local_date(e.created_at)
        elif a == "acknowledged":
            if status == "awaiting_management":
                status = "acknowledged"
        elif a == "clarification_requested":
            status, since = "awaiting_author", None
        elif a == "deferred":
            status, since = "deferred", None
            if e.defer_until and e.defer_until <= today:
                status, since = "awaiting_management", e.defer_until
        elif a in ("approved", "rejected", "withdrawn"):
            status, since = a, None
    waiting = workdays_between(since, today) if since and status in ("awaiting_management", "acknowledged") else 0
    if status not in ("awaiting_management", "acknowledged"):
        since = None
    return View(p, p.revisions[-1], status, since, waiting, waiting > RESPONSE_DAYS, last_answer)


def get(db: Session, pk: int) -> LswProposal:
    p = db.get(LswProposal, pk)
    if p is None:
        raise LswError("There is no such suggestion.")
    return p


def can_see(user: User, p: LswProposal) -> bool:
    return user.is_admin or p.author_user_id == user.id


def _revision_fields(form: dict) -> dict:
    title = _text(form.get("title"), 200)
    if len(title) < 3:
        raise LswError("Give the suggestion a short title.")
    limit = 12000 if form.get("kind") in GENERATED_KINDS else 4000
    return dict(title=title, detail=_text(form.get("detail"), limit), frequency=_text(form.get("frequency"), 40) or None,
                timing=_text(form.get("timing"), 80) or None,
                est_minutes=_int(form.get("est_minutes"), 1, 2400, "Minutes"),
                dependencies=_text(form.get("dependencies"), 2000) or None, resources=_text(form.get("resources"), 2000) or None)


def submit(db: Session, user: User, form: dict) -> LswProposal:
    kind = (form.get("kind") or "").strip() or "idea"           # D-APP-64: only the few words are required
    if kind not in KINDS:
        raise LswError("Choose what kind of suggestion this is.")
    key = _key(form.get("responsibility_key"))
    if kind == "change" and key is None:
        raise LswError("Choose the responsibility you want to change.")
    fields = _revision_fields(form)
    p = LswProposal(author_user_id=user.id, kind=kind, responsibility_key=key)
    db.add(p)
    db.flush()
    p.proposal_id = f"SG-{p.id:04d}"
    db.add(LswProposalRevision(proposal_pk=p.id, rev=1, author_user_id=user.id, **fields))
    db.add(LswProposalEvent(proposal_pk=p.id, actor_user_id=user.id, action="submitted", note=""))
    db.flush()
    db.refresh(p)
    return p


def revise(db: Session, user: User, p: LswProposal, form: dict) -> None:
    if p.author_user_id != user.id:
        raise LswError("Only the person who made a suggestion can change it.")
    v = view(p, _today())
    if v.status in CLOSED:
        raise LswError(f"This suggestion is {STATUS[v.status].lower()}; make a new one instead.")
    fields = _revision_fields(form)
    reason = _text(form.get("reason"), 1000)
    db.add(LswProposalRevision(proposal_pk=p.id, rev=p.revisions[-1].rev + 1, author_user_id=user.id, **fields))
    db.add(LswProposalEvent(proposal_pk=p.id, actor_user_id=user.id, action="revised", note=reason))
    db.flush()
    db.refresh(p)


def clarify(db: Session, user: User, p: LswProposal, note: str) -> None:
    if p.author_user_id != user.id:
        raise LswError("Only the person who made a suggestion can answer the question.")
    note = _text(note, 4000)
    if not note:
        raise LswError("Write your answer.")
    if view(p, _today()).status in CLOSED:
        raise LswError("This suggestion is closed.")
    db.add(LswProposalEvent(proposal_pk=p.id, actor_user_id=user.id, action="clarified", note=note))
    db.flush()
    db.refresh(p)


def withdraw(db: Session, user: User, p: LswProposal, note: str = "") -> None:
    if p.author_user_id != user.id:
        raise LswError("Only the person who made a suggestion can withdraw it.")
    if view(p, _today()).status in CLOSED:
        raise LswError("This suggestion is already closed.")
    db.add(LswProposalEvent(proposal_pk=p.id, actor_user_id=user.id, action="withdrawn", note=_text(note, 1000)))
    db.flush()
    db.refresh(p)


def act(db: Session, admin: User, p: LswProposal, action: str, note: str = "", defer_until: str = "",
        today: Optional[date] = None) -> None:
    """Management's answer: acknowledged | clarification_requested | approved | rejected | deferred."""
    today = today or _today()
    if not admin.is_admin:
        raise LswError("Only an administrator answers suggestions.")
    if action not in MANAGEMENT_ACTIONS:
        raise LswError("Choose an answer.")
    if p.author_user_id == admin.id and action in DECISIONS:
        raise LswError("A different administrator decides your own suggestion.")
    v = view(p, today)
    if v.status in CLOSED:
        raise LswError(f"This suggestion is already {STATUS[v.status].lower()}.")
    note = _text(note, 4000)
    until = None
    if action == "acknowledged" and not note:
        raise LswError("Write the answer the person will see.")
    if action == "clarification_requested" and not note:
        raise LswError("Write the question the person should answer.")
    if action == "rejected" and len(note) < MIN_EXPLANATION:
        raise LswError(f"Explain why it is not approved, in at least {MIN_EXPLANATION} characters. The person sees this.")
    if action == "deferred":
        if len(note) < MIN_EXPLANATION:
            raise LswError(f"Say why it is deferred, in at least {MIN_EXPLANATION} characters.")
        until = _date(defer_until, "the date it comes back")
        if until <= today:
            raise LswError("The date it comes back must be after today.")
        if until > today + timedelta(days=366):
            raise LswError("Defer by at most a year.")
    db.add(LswProposalEvent(proposal_pk=p.id, actor_user_id=admin.id, action=action, note=note, defer_until=until))
    db.flush()
    db.refresh(p)


def mine(db: Session, user: User, today: date) -> list:
    sync_schedules(db)
    rows = db.query(LswProposal).filter(LswProposal.author_user_id == user.id).order_by(LswProposal.id.desc()).all()
    return [view(p, today) for p in rows]


def inbox(db: Session, today: date) -> list:
    """Every suggestion, those waiting on management first (oldest first), then waiting on the author, deferred, closed."""
    sync_schedules(db)
    order = {"awaiting_management": 0, "acknowledged": 0, "awaiting_author": 1, "deferred": 2, "rejected": 3, "approved": 4,
             "withdrawn": 5}
    vs = [view(p, today) for p in db.query(LswProposal).order_by(LswProposal.id).all()]
    vs.sort(key=lambda v: (order[v.status], v.waiting_since or date.max, v.p.id))
    return vs


def decided_on(db: Session, admin: User, day_: date) -> list:
    """Decisions (not acknowledgements) this administrator made on a Central date."""
    return [e for e in db.query(LswProposalEvent).filter(LswProposalEvent.actor_user_id == admin.id,
                                                         LswProposalEvent.action.in_(DECISIONS))
            if _local_date(e.created_at) == day_]


# --- unplanned work -----------------------------------------------------------------------------------------------------

def log_unplanned(db: Session, user: User, form: dict, today: date) -> LswUnplannedWork:
    what = _text(form.get("what"), 300)
    if len(what) < 3:
        raise LswError("Say what the work was.")
    minutes = _int(form.get("minutes"), 1, 720, "Minutes")
    if minutes is None:
        raise LswError("Say roughly how many minutes it took.")
    cat = (form.get("category") or "").strip() or "other"       # D-APP-64: optional; "Other" unless the person says
    if cat not in UNPLANNED_CATEGORIES:
        raise LswError("Choose a category.")
    raw = (form.get("worked_on") or "").strip()
    on = _date(raw, "the day") if raw else today
    if on > today or on < today - timedelta(days=13):
        raise LswError("Log work from today or the 13 days before.")
    w = LswUnplannedWork(user_id=user.id, worked_on=on, minutes=minutes, category=cat, what=what,
                         why=_text(form.get("why"), 1000) or None, recurring=str(form.get("recurring") or "") in ("1", "on", "true"),
                         responsibility_key=_key(form.get("responsibility_key")))
    db.add(w)
    db.flush()
    return w


def unplanned_for(db: Session, user: Optional[User], since: date) -> list:
    q = db.query(LswUnplannedWork).filter(LswUnplannedWork.worked_on >= since)
    if user is not None:
        q = q.filter(LswUnplannedWork.user_id == user.id)
    return q.order_by(LswUnplannedWork.worked_on.desc(), LswUnplannedWork.id.desc()).all()


def unplanned_summary(rows: list) -> dict:
    by = {}
    for w in rows:
        s = by.setdefault(w.category, {"label": UNPLANNED_CATEGORIES.get(w.category, w.category), "minutes": 0, "entries": 0,
                                       "recurring": 0})
        s["minutes"] += w.minutes
        s["entries"] += 1
        s["recurring"] += 1 if w.recurring else 0
    cats = sorted(by.values(), key=lambda s: -s["minutes"])
    return {"categories": cats, "minutes": sum(s["minutes"] for s in cats), "entries": len(rows),
            "recurring": sum(s["recurring"] for s in cats), "people": len({w.user_id for w in rows})}


# --- assignment responses -----------------------------------------------------------------------------------------------

def responses(db: Session, assignment_id: int) -> list:
    return (db.query(LswAssignmentResponse).filter(LswAssignmentResponse.assignment_id == assignment_id)
            .order_by(LswAssignmentResponse.id).all())


def my_response(db: Session, a, user: User) -> Optional[LswAssignmentResponse]:
    rs = [r for r in responses(db, a.id) if r.user_id == user.id]
    return rs[-1] if rs else None


def respond(db: Session, user: User, key: str, response: str, note: str = "") -> LswAssignmentResponse:
    from app.services import standard_work_service as sw
    r = sw.get(key)
    a = sw.assignment(db, key)
    owns_part = r.per_owner and a is not None and not a.provisional and sw.owns_items(db, key, user)
    if a is None or (user.id not in (a.person_user_id, a.backup_user_id) and not owns_part):
        raise LswError("You can answer only an assignment that names you.")
    note = _text(note, 4000)
    proposal = None
    if response == "concerns":
        if len(note) < MIN_EXPLANATION:
            raise LswError(f"Say what concerns you, in at least {MIN_EXPLANATION} characters.")
        r = sw.get(key)
        proposal = submit(db, user, {"kind": "change", "responsibility_key": key,
                                     "title": f"Concerns about my assignment: {r.title}"[:200], "detail": note})
    elif response != "accepted":
        raise LswError("Choose an answer.")
    out = LswAssignmentResponse(assignment_id=a.id, user_id=user.id, response=response, note=note,
                                proposal_pk=proposal.id if proposal else None)
    db.add(out)
    db.flush()
    return out


# --- absences -----------------------------------------------------------------------------------------------------------

def record_absence(db: Session, actor: User, who: User, first: str, last: str, note: str, today: date) -> LswAbsence:
    if who.id != actor.id and not actor.is_admin:
        raise LswError("Only an administrator records someone else's absence.")
    f, l = _date(first, "the first day"), _date((last or first), "the last day")
    if l < f:
        raise LswError("The last day must be on or after the first day.")
    if f < today - timedelta(days=7) or l > today + timedelta(days=366) or (l - f).days > 90:
        raise LswError("Record an absence of at most 90 days, starting no more than a week ago and within the next year.")
    a = LswAbsence(user_id=who.id, first_day=f, last_day=l, note=_text(note, 300), recorded_by_user_id=actor.id)
    db.add(a)
    db.flush()
    return a


def cancel_absence(db: Session, actor: User, absence_id: int) -> None:
    a = db.get(LswAbsence, absence_id)
    if a is None or a.cancelled_at is not None:
        raise LswError("There is no such absence.")
    if a.user_id != actor.id and not actor.is_admin:
        raise LswError("Only an administrator cancels someone else's absence.")
    a.cancelled_at, a.cancelled_by_user_id = datetime.utcnow(), actor.id
    db.flush()


def absences(db: Session, user: Optional[User], since: date) -> list:
    q = db.query(LswAbsence).filter(LswAbsence.cancelled_at.is_(None), LswAbsence.last_day >= since)
    if user is not None:
        q = q.filter(LswAbsence.user_id == user.id)
    return q.order_by(LswAbsence.first_day).all()


def away(db: Session, user_id: Optional[int], day_: date) -> Optional[LswAbsence]:
    if user_id is None:
        return None
    return (db.query(LswAbsence).filter(LswAbsence.user_id == user_id, LswAbsence.cancelled_at.is_(None),
                                        LswAbsence.first_day <= day_, LswAbsence.last_day >= day_).first())
