"""
Help Build Your Workday (LSW-3, D-APP-63; docs/standard_work.md §14): every person, management included, describes their
own work, one question at a time, on a phone, and the answers become a PROPOSED standard work for management to review.

Rules enforced:
  - Ten questions (QUESTIONS), asked one at a time. Each answer is a list of short items (spoken or typed); "nothing for
    this one" is an answer too. Progress is saved item by item, so a person can stop and come back on any device.
  - Every item is the person's own. Others never see them, except administrators in the consolidated review.
  - For recurring work (morning, through the day, before leaving, weekly, monthly), the person can say roughly how long
    it takes, whether it could be eliminated or automated (asked BEFORE it is standardized), and whether management knows
    they do it. For waiting and reminding, they can name the person.
  - Sending to management never creates or changes an official assignment. It creates one suggestion of kind "workday"
    (their proposed standard work, generated from the items) or, if one is already open, adds a revision to it, so every
    version stays in the history and management answers it through the normal suggestions inbox and 2-workday clock.
  - Removing an item stamps removed_at; the row stays. Nothing here records customers or amounts.
  - The consolidated review (administrators) reads every person's current items: missing responsibilities, duplicates,
    unclear ownership, workload, dependencies between people, elimination and automation, and delays management causes.
    It describes the operating system, not anyone's performance.

Caller must db.commit().
"""
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.models.lsw import LswWorkdayItem, LswWorkdayMark
from app.models.user import User
from app.services import user_service


@dataclass(frozen=True)
class Question:
    key: str
    text: str
    hint: str
    frequency: Optional[str]      # daily | weekly | monthly | None (not recurring work)
    timing: str = ""
    recurring: bool = False       # asks minutes, eliminate/automate, does management know
    who: bool = False             # asks who
    kind: str = "new_responsibility"


QUESTIONS = (
    Question("morning", "What do you do every morning?", "Opening up, first checks, first calls. One thing at a time.",
             "daily", "Morning", recurring=True),
    Question("during_day", "What do you do throughout the day?", "The work that fills the day. One thing at a time.",
             "daily", "Throughout the day", recurring=True),
    Question("before_leaving", "What must happen before you leave?", "Closing up, handing over, things that can't wait.",
             "daily", "Before leaving", recurring=True),
    Question("weekly", "What happens weekly?", "Things you do once or twice a week. Say which day if there is one.",
             "weekly", "", recurring=True),
    Question("monthly", "What happens monthly?", "Month-end, statements, renewals, counts.",
             "monthly", "", recurring=True),
    Question("unexpected", "What work occurs unexpectedly?", "Walk-ins, breakdowns, fixing mistakes, covering for someone.",
             None, kind="unplanned_recurring"),
    Question("waiting_on", "What are you frequently waiting on?", "Parts, answers, approvals, paperwork. Who is it from?",
             None, who=True, kind="dependency"),
    Question("reminding", "What do you regularly have to remind others about?", "Who do you remind, and about what?",
             None, who=True, kind="dependency"),
    Question("management_help", "What could management do to help you?", "Decisions, tools, training, fewer interruptions.",
             None, kind="support"),
    Question("eliminate", "What could we eliminate or automate?", "Anything that feels like a waste of your time.",
             None, kind="eliminate"),
)
Q = {q.key: q for q in QUESTIONS}
ORDER = [q.key for q in QUESTIONS]
MINUTES = (5, 15, 30, 60, 120)
DISPOSITIONS = {"keep": "Needed as it is", "eliminate": "Could be eliminated", "automate": "Could be automated",
                "unsure": "Not sure"}
MAX_TEXT = 300
WORKDAYS_A_MONTH = 21


class WorkdayError(ValueError):
    pass


# --- items -----------------------------------------------------------------------------------------------------------------

def items(db: Session, user: User, question: Optional[str] = None) -> list:
    q = db.query(LswWorkdayItem).filter(LswWorkdayItem.user_id == user.id, LswWorkdayItem.removed_at.is_(None))
    if question:
        q = q.filter(LswWorkdayItem.question == question)
    return q.order_by(LswWorkdayItem.id).all()


def add(db: Session, user: User, question: str, text: str, minutes=None, disposition: str = "", mgmt_knows: str = "",
        other_user_id=None) -> LswWorkdayItem:
    q = Q.get(question)
    if q is None:
        raise WorkdayError("Unknown question.")
    text = re.sub(r"\s+", " ", (text or "")).strip()
    if not text:
        raise WorkdayError("Say or type one thing first.")
    if len(text) > MAX_TEXT:
        raise WorkdayError(f"Keep each item under {MAX_TEXT} characters: split it into two.")
    mins = None
    if q.recurring and str(minutes or "").strip():
        try:
            mins = int(minutes)
        except ValueError:
            raise WorkdayError("Choose roughly how long it takes.")
        if not 1 <= mins <= 720:
            raise WorkdayError("Choose roughly how long it takes.")
    disp = (disposition or "").strip() or None
    if q.key == "eliminate":
        disp = disp if disp in ("eliminate", "automate") else "unsure"
    elif disp is not None and (not q.recurring or disp not in DISPOSITIONS):
        raise WorkdayError("Choose one of the options.")
    knows = {"yes": True, "no": False}.get((mgmt_knows or "").strip()) if q.recurring or q.key == "unexpected" else None
    other = None
    if q.who and str(other_user_id or "").strip():
        other = db.get(User, int(other_user_id)) if str(other_user_id).isdigit() else None
        if other is None or other.id == user.id:
            raise WorkdayError("Choose someone from the list, or leave it blank.")
    it = LswWorkdayItem(user_id=user.id, question=q.key, text=text, minutes=mins, disposition=disp, mgmt_knows=knows,
                        other_user_id=other.id if other else None)
    db.add(it)
    db.flush()
    return it


def remove(db: Session, user: User, item_id: int) -> LswWorkdayItem:
    it = db.get(LswWorkdayItem, item_id)
    if it is None or it.user_id != user.id or it.removed_at is not None:
        raise WorkdayError("That item is not yours or is already removed.")
    it.removed_at = datetime.utcnow()
    db.flush()
    return it


def mark(db: Session, user: User, question: str, what: str) -> LswWorkdayMark:
    if what not in ("nothing", "later") or (what == "nothing" and question not in Q):
        raise WorkdayError("Unknown answer.")
    m = LswWorkdayMark(user_id=user.id, question=question if what == "nothing" else "*", mark=what)
    db.add(m)
    db.flush()
    return m


@dataclass
class Progress:
    answered: dict                # question -> "items" | "nothing" | None
    count: int
    next_key: Optional[str]       # first question not answered yet
    started: bool
    put_off: bool                 # chose "not now" and has answered nothing since
    sent_at: Optional[datetime]
    unsent: int                   # items added or removed since the last send
    proposal_pk: Optional[int]


def progress(db: Session, user: User) -> Progress:
    current = items(db, user)
    by_q = defaultdict(list)
    for it in current:
        by_q[it.question].append(it)
    marks = db.query(LswWorkdayMark).filter(LswWorkdayMark.user_id == user.id).order_by(LswWorkdayMark.id).all()
    nothing = {m.question for m in marks if m.mark == "nothing"}
    answered = {k: ("items" if by_q.get(k) else "nothing" if k in nothing else None) for k in ORDER}
    count = sum(1 for v in answered.values() if v)
    sent = [it.sent_at for it in current if it.sent_at]
    removed_since = db.query(LswWorkdayItem).filter(LswWorkdayItem.user_id == user.id, LswWorkdayItem.removed_at.isnot(None),
                                                    LswWorkdayItem.sent_at.isnot(None)).all()
    last_sent = max(sent + [r.sent_at for r in removed_since], default=None)
    unsent = sum(1 for it in current if it.sent_at is None) + sum(1 for r in removed_since if last_sent and r.removed_at > last_sent)
    later = [m for m in marks if m.mark == "later"]
    started = bool(current) or bool(nothing) or bool(later)
    proposal_pk = next((it.proposal_pk for it in reversed(current) if it.proposal_pk), None) or \
        next((r.proposal_pk for r in reversed(removed_since) if r.proposal_pk), None)
    put_off = bool(later) and count == 0
    return Progress(answered, count, next((k for k in ORDER if not answered[k]), None), started, put_off, last_sent, unsent,
                    proposal_pk)


# --- the generated proposal ------------------------------------------------------------------------------------------------

def _mins(m: Optional[int]) -> str:
    if not m:
        return ""
    return f"{m} min" if m < 60 else (f"{m // 60} h" if m % 60 == 0 else f"{m // 60} h {m % 60} min")


def daily_minutes(rows: list) -> int:
    """Planned minutes per working day: daily items, weekly / 5, monthly / 21 (items with a time only)."""
    total = 0.0
    for it in rows:
        q = Q[it.question]
        if not q.recurring or not it.minutes or it.disposition == "eliminate":
            continue
        total += it.minutes if q.frequency == "daily" else it.minutes / 5 if q.frequency == "weekly" else it.minutes / WORKDAYS_A_MONTH
    return round(total)


def proposed_text(user: User, rows: list) -> str:
    """The proposed standard work, generated from the items: what the suggestion carries to management."""
    by_q = defaultdict(list)
    for it in rows:
        by_q[it.question].append(it)
    out = [f"Proposed standard work for {user.display_name}, generated from their answers to Help Build Your Workday. "
           "Not official: an administrator assigns responsibilities, and the person accepts them."]
    for q in QUESTIONS:
        rs = by_q.get(q.key)
        if not rs:
            continue
        out.append("")
        out.append(q.text)
        for it in rs:
            bits = [_mins(it.minutes)]
            if it.disposition in ("eliminate", "automate"):
                bits.append(DISPOSITIONS[it.disposition].lower())
            if it.mgmt_knows is False:
                bits.append("management may not know about this")
            if it.other is not None:
                bits.append(("waiting on " if q.key == "waiting_on" else "reminds ") + it.other.display_name)
            extra = "; ".join(b for b in bits if b)
            out.append(f"- {it.text}" + (f" ({extra})" if extra else ""))
    m = daily_minutes(rows)
    if m:
        out.append("")
        out.append(f"Planned work they described: about {_mins(m)} per working day (daily, plus weekly / 5 and monthly / 21).")
    return "\n".join(out)


def send(db: Session, user: User) -> object:
    """Send (or re-send) the proposed standard work to management as one suggestion; a re-send adds a revision."""
    from app.services import lsw_service as ls
    rows = items(db, user)
    pr = progress(db, user)
    if not rows:
        raise WorkdayError("Add at least one thing about your workday first.")
    if pr.sent_at and not pr.unsent:
        raise WorkdayError("Nothing has changed since you last sent it.")
    title = f"My workday: proposed standard work ({user.display_name})"[:200]
    detail = proposed_text(user, rows)
    data = {"kind": "workday", "title": title, "detail": detail, "frequency": "", "timing": "",
            "est_minutes": str(daily_minutes(rows) or ""), "dependencies": "", "resources": "", "responsibility_key": ""}
    p = db.get(ls.LswProposal, pr.proposal_pk) if pr.proposal_pk else None
    if p is not None and ls.view(p, ls._today()).status not in ("withdrawn", "approved", "rejected"):
        ls.revise(db, user, p, data)
    else:
        p = ls.submit(db, user, data)
    now = datetime.utcnow()
    for it in rows:
        it.sent_at, it.proposal_pk = now, p.id
    db.flush()
    return p


# --- the consolidated management review ------------------------------------------------------------------------------------

STOP = set("a an and are as at be by for from get i in is it me my of on or our the to up we with you your do does make "
           "check checks every each all any this that them they".split())


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in STOP}


def _similar(a: str, b: str) -> bool:
    x, y = _words(a), _words(b)
    if not x or not y:
        return False
    return len(x & y) / min(len(x), len(y)) >= 0.6 and len(x & y) >= 2


@dataclass
class Review:
    people: list                  # (user, Progress, minutes/day, unplanned minutes in 14 days)
    missing: list                 # (user, item) recurring work no responsibility covers
    unknown_to_mgmt: list         # (user, item) management may not know
    duplicates: list              # [(user, item), ...] clusters described by two or more people
    unclear: list                 # str
    workload: dict                # {"median": int, "high": [(user, minutes)], "none": [user]}
    dependencies: list            # (from_user, to_user, [items])
    eliminate: list               # (user, item)
    automate: list                # (user, item)
    mgmt_delays: list             # (str, url)
    support: list                 # (user, item)
    notes: list = field(default_factory=list)


def review(db: Session, today) -> Review:
    from app.services import lsw_service as ls
    from app.services import standard_work_service as sw
    users = db.query(User).filter(User.active.is_(True)).order_by(User.display_name).all()
    users = [u for u in users if user_service.can_sign_in(u)]
    every = db.query(LswWorkdayItem).filter(LswWorkdayItem.removed_at.is_(None)).order_by(LswWorkdayItem.id).all()
    by_user = defaultdict(list)
    for it in every:
        by_user[it.user_id].append(it)
    unplanned = ls.unplanned_for(db, None, today.fromordinal(today.toordinal() - 13))
    up_by = defaultdict(int)
    for u in unplanned:
        up_by[u.user_id] += u.minutes
    people = [(u, progress(db, u), daily_minutes(by_user.get(u.id, [])), up_by.get(u.id, 0)) for u in users]
    titles = [r.title for r in sw.RESPONSIBILITIES.values()]
    recurring = [(it.user, it) for it in every if Q[it.question].recurring and it.disposition != "eliminate"]
    missing = [(u, it) for u, it in recurring if not any(_similar(it.text, t) for t in titles)]
    unknown = [(it.user, it) for it in every if it.mgmt_knows is False]
    # duplicates: the same recurring work described by two or more people
    clusters, used = [], set()
    for i, (u, it) in enumerate(recurring):
        if it.id in used:
            continue
        group = [(u, it)] + [(v, jt) for v, jt in recurring[i + 1:] if v.id != u.id and jt.id not in used and _similar(it.text, jt.text)]
        if len({x.id for x, _ in group}) > 1:
            clusters.append(group)
            used.update(jt.id for _, jt in group)
    unclear = []
    for key, r in sw.RESPONSIBILITIES.items():
        a = sw.assignment(db, key)
        if r.per_owner:
            continue
        if a is None:
            unclear.append((f"{r.title}: nobody is assigned.", f"/standard-work/#sw-{key}"))
        elif a.provisional:
            unclear.append((f"{r.title}: only proposed ({a.person.display_name}); not official.", f"/standard-work/#sw-{key}"))
        elif not sw.accepted_by(db, a, a.person):
            unclear.append((f"{r.title}: official, not yet accepted by {a.person.display_name}.", f"/standard-work/#sw-{key}"))
        elif a.backup is None:
            unclear.append((f"{r.title}: no backup.", f"/standard-work/#sw-{key}"))
    for group in clusters:
        unclear.append((f"\"{group[0][1].text}\" is described by {', '.join(sorted({u.display_name for u, _ in group}))}: "
                        "who owns it?", "#duplicates"))
    for it in every:
        if Q[it.question].who and it.other_user_id is None:
            unclear.append((f"{it.user.display_name} waits on or reminds someone about \"{it.text}\" without naming who.", "#dependencies"))
    mins = sorted(m for _, p, m, _ in people if m)
    median = mins[len(mins) // 2] if mins else 0
    high = [(u, m) for u, _, m, _ in people if median and m > 1.5 * median or m > 8 * 60]
    none = [u for u, p, m, _ in people if p.count and not m]
    deps = defaultdict(list)
    for it in every:
        if Q[it.question].who and it.other_user_id:
            deps[(it.user_id, it.other_user_id)].append(it)
    dependencies = sorted(((db.get(User, a), db.get(User, b), v) for (a, b), v in deps.items()), key=lambda x: -len(x[2]))
    eliminate = [(it.user, it) for it in every if it.disposition == "eliminate"]
    automate = [(it.user, it) for it in every if it.disposition == "automate"]
    delays = []
    admin_ids = {u.id for u in users if u.is_admin}
    for (a, b), v in deps.items():
        if b in admin_ids:
            for it in v:
                delays.append((f"{it.user.display_name} waits on {it.other.display_name} (management): {it.text}", "#dependencies"))
    for v in ls.inbox(db, today):
        if v.late:
            delays.append((f"{v.p.proposal_id} from {v.p.author.display_name} has waited {v.waiting_days} workdays for management.",
                           f"/standard-work/feedback/{v.p.id}"))
        elif v.p.kind == "support" and v.awaiting_management:
            delays.append((f"{v.p.proposal_id}: support requested by {v.p.author.display_name}, waiting {v.waiting_days} workdays.",
                           f"/standard-work/feedback/{v.p.id}"))
    support = [(it.user, it) for it in every if it.question == "management_help"]
    return Review(people, missing, unknown, clusters, unclear, {"median": median, "high": high, "none": none},
                  dependencies, eliminate, automate, delays, support)
