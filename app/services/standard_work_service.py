"""
Standard work, slice SW-1 (D-APP-51; architecture in docs/standard_work.md).

Rules enforced:
  - Responsibilities are this module's registry. Each names its role, frequency, default due time, completion and outcome
    criteria, the page where the work is done, and an evidence rule that reads the records the work already creates.
  - Evidence before checkboxes: a responsibility is done when its records say so (an attempt or plan today, an in-date
    next action, a verification or removal). Nobody ticks anything the app already knows.
  - Activity and outcome are reported separately. An outcome (promises kept on Frazer's next list, cars reaching
    Frontline ready, ready cars without an ad) is never credited to a person's activity.
  - A stale source or a missing assignment is a stated condition, never "done".
  - Permissions are inherited: collections follow-up is evaluated only for people with collections access.
  - Assignments and procedures are insert-only; the newest row is current and earlier rows are history. Changing either
    needs an administrator and a reason (procedure) or is recorded with who and when (assignment).
  - LSW-2 (D-APP-61): an assignment can be provisional: management's proposal, labelled "Proposed" everywhere and not yet
    official. A proposal may name someone without an account or without the access the work needs; it is recorded with
    warnings instead of being refused, so management sees the gap. An official assignment keeps every check.
  - Workdays come from the business calendar (weekends and holidays). On a day that is not a workday nothing is due and
    nothing becomes overdue by the clock; purchase review and suggestion response count workdays only.
  - Absences: while the person is away, their backup covers the responsibility (it appears on the backup's My Day). If
    both are away, the board says so.
  - Monthly Review questions (Drew, D-APP-61 item 8): a note alone never completes a question. A question due today or
    earlier is done for the day when it is resolved, or when its next-action date was moved forward today together with
    a note saying what was done (documented progress), or when an administrator other than the owner moved the date
    (an approved deferral). A question whose date is in the future needs nothing today.
  - Month-end capture (CQ-007, CQ-009): an export counts only on evidence of when Frazer TOOK it, judged by the one rule
    extraction_verdict() for every path (stated cutoff, correcting note, helper file time). Invalid, ambiguous, future,
    after-receipt or contradictory evidence leaves the routine open with the reason; arrival time never counts.

Caller must db.commit().
"""
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Optional
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.models.standard_work import StandardWorkAssignment, StandardWorkProcedure
from app.models.user import User

CHICAGO, UTC = ZoneInfo("America/Chicago"), ZoneInfo("UTC")
FREQUENCIES = {"daily": "Daily", "weekly": "Weekly", "monthly": "Monthly", "event": "When it happens"}
STATES = {"not_assigned": "Not assigned", "nothing_due": "Nothing due", "done": "Done", "in_progress": "In progress",
          "overdue": "Overdue", "no_access": "No access", "off_day": "Not a workday"}


class StandardWorkError(ValueError):
    pass


@dataclass
class Item:
    label: str
    url: str
    done: bool
    evidence: str = ""            # what record establishes it (or why it is not done)
    late: bool = False            # the item's own date has already passed (shown as overdue on My Day even before the card's due time)


@dataclass
class Evaluation:
    key: str
    state: str
    items: list = field(default_factory=list)          # [Item]
    blockers: list = field(default_factory=list)       # [(text, url)]
    outcome: str = ""                                    # separate from activity; never credited to the person
    due_at: Optional[datetime] = None                    # local (America/Chicago), naive
    note: str = ""

    @property
    def done_count(self) -> int:
        return sum(1 for i in self.items if i.done)

    @property
    def open_items(self) -> list:
        return [i for i in self.items if not i.done]


@dataclass(frozen=True)
class Responsibility:
    key: str
    title: str
    role: str
    frequency: str
    due_time: str                 # default HH:MM local
    due_weekday: Optional[int]    # weekly: 0 = Monday
    completion: str
    outcome: str
    url: str
    procedure: str                # built-in version 1, one step per line
    evaluate: Callable
    per_owner: bool = False       # work owned item by item (each person sees the items they own); no single assignee needed
    admin_only: bool = False      # the source page is administrator-only, so the person doing it must be an administrator
    requires: tuple = ()          # modules the rule reads; absent (an earlier release) = the responsibility is dormant


# --- helpers ------------------------------------------------------------------------------------------------------------

def local_now() -> datetime:
    return datetime.now(CHICAGO).replace(tzinfo=None)


def _local_date(dt: Optional[datetime]) -> Optional[date]:
    """A stored UTC timestamp as a Central date."""
    return dt.replace(tzinfo=UTC).astimezone(CHICAGO).date() if dt else None


def _due(r: Responsibility, when: datetime, due_time: str) -> datetime:
    h, m = (int(x) for x in due_time.split(":"))
    d = when.date()
    if r.frequency == "weekly" and r.due_weekday is not None:
        d = d - timedelta(days=d.weekday()) + timedelta(days=r.due_weekday)
    elif r.frequency == "monthly":
        w = _month_end_window(d)                   # due on the last operating day of the month being captured (CQ-015)
        if w is not None:
            d = w[0]
    return datetime(d.year, d.month, d.day, h, m)


def _available(module: str) -> bool:
    import importlib.util
    try:
        return importlib.util.find_spec(module) is not None
    except ModuleNotFoundError:
        return False


def _can_collect(u: Optional[User]) -> bool:
    """Collections access; False in a release without the collections module."""
    if u is None or not _available("app.services.collections_service"):
        return False
    from app.services import collections_service as cs
    return cs.can_collect(u)


def _workday(d: date, user_id: Optional[int] = None) -> bool:
    """An operating day (LSW-3: configurable, holidays excluded); given a person, one they are scheduled to work."""
    from app.services import lsw_service as ls
    return ls.operating_day(d, user_id)


def _workdays_since(start: date, end: date) -> int:
    from app.services.lsw_service import workdays_between
    return workdays_between(start, end)


def _state(ev: Evaluation, now: datetime) -> str:
    if not ev.items:
        return "nothing_due"
    if all(i.done for i in ev.items):
        return "done"
    if any(i.late and not i.done for i in ev.items):          # an item's own date has passed: overdue whatever the time of day
        return "overdue"
    return "overdue" if ev.due_at and now > ev.due_at else "in_progress"


# --- evidence rules -----------------------------------------------------------------------------------------------------

def _collections(db: Session, person: Optional[User], now: datetime, lead: bool) -> Evaluation:
    from app.models.collections import CollectionAttempt
    from app.services import collections_service as cs
    ev = Evaluation("collections_followup", "")
    if person is None or not cs.can_collect(person):
        ev.state = "no_access"
        ev.note = "Collections follow-up needs a person with collections access."
        return ev
    today = now.date()
    q = cs.queue(db, today)
    if q.latest is None:
        ev.blockers.append(("No Frazer customer-balance list has been uploaded.", "/finance/frazer/"))
        return ev
    url = lambda a: f"/collections/account?stock={a.key.stock}&sale_date={a.key.sale_date}"
    mine = [a for a in q.overdue if a.plan and a.plan.owner_user_id == person.id
            and (a.reopened or a.plan.next_action_due <= today)]
    keys = {(a.key.stock, a.key.sale_date) for a in mine}
    worked_today = {(t.frazer_stock, t.sale_date) for t in db.query(CollectionAttempt).all()
                    if (t.frazer_stock, t.sale_date) in keys and _local_date(t.attempted_at) == today}
    for a in mine:
        # a new plan today counts only when it moves the next action to a later date (rescheduled or handed off forward)
        replanned = _local_date(a.plan.recorded_at) == today and a.plan.next_action_due > today and not a.reopened
        tried = (a.key.stock, a.key.sale_date) in worked_today
        why = ("attempt recorded today" if tried else "rescheduled today" if replanned
               else "broken promise: needs a new plan" if a.reopened else f"next action due {a.plan.next_action_due}")
        ev.items.append(Item(f"Stock {a.key.stock}: {a.plan.next_action}", url(a), tried or replanned, why))
    if lead:
        unowned = [a for a in q.overdue if a.plan is None]
        if unowned:
            ev.items.append(Item(f"{len(unowned)} past-due account{'s' if len(unowned) != 1 else ''} with no owner",
                                 "/collections/#queue", False, "give each an owner and a next action"))
    if q.stale:
        ev.blockers.append((f"Frazer's customer-balance list is {q.age_days} days old; payments since then are unknown.",
                            "/finance/frazer/"))
    for e in q.escalations:
        if e.ack is None and (e.key.stock, e.key.sale_date) in keys:
            ev.blockers.append((f"Stock {e.key.stock}: escalation not yet acknowledged by a manager.", url(e)))
    judged = [a.promise for a in q.overdue if a.promise and a.promise.attempt.user_id == person.id]
    kept = sum(1 for p in judged if p.state == "kept")
    broken = sum(1 for p in judged if p.state == "broken")
    pending = sum(1 for p in judged if p.state == "pending")
    ev.outcome = (f"Promises on Frazer's list of {q.latest.as_of}: {kept} kept, {broken} broken, {pending} not yet judged."
                  if judged else f"No promise of yours is judged on Frazer's list of {q.latest.as_of} yet.")
    return ev


def _shop(db: Session, person: Optional[User], now: datetime, lead: bool) -> Evaluation:
    from app.models.unit_status_event import UnitStatusEvent
    from app.services import readiness_service as rs
    from app.services import shop_readiness_service as sr
    ev = Evaluation("shop_readiness", "")
    today = now.date()
    b = sr.board(db, today)
    url = lambda c: f"/shop/readiness/#car-{c.unit.id}"
    for c in b["top"]:
        a = c.action
        if a is None:
            ev.items.append(Item(f"{c.unit.unit_id}: give it a next action", url(c), False, "no next action"))
            continue
        delayed = None
        if a.critical and c.results and c.results[-1].result in ("delayed", "awaiting"):
            delayed = c.results[-1]
        done = not c.overdue
        ev.items.append(Item(f"{c.unit.unit_id}: {a.description} ({a.owner_name})", url(c), done,
                             f"next action due {a.due_date}" + (" (overdue)" if c.overdue else "")))
        if delayed is not None:
            ev.blockers.append((f"{c.unit.unit_id}: critical action {'delayed' if delayed.result == 'delayed' else 'awaiting confirmation'}"
                                f": {delayed.note}", url(c)))
        for p in c.parts:
            when = f"expected {p.expected}" if p.expected else "no arrival date recorded"
            ev.blockers.append((f"{c.unit.unit_id}: {p.outstanding} × {p.description} outstanding, {when}", url(c)))
    free = b["limit"] - len(b["top"])
    if free > 0 and b["choices"]:
        ev.items.append(Item(f"Fill {free} free Top 5 place{'s' if free != 1 else ''} ({len(b['choices'])} cars in progress)",
                             "/shop/readiness/", False, "cars in progress are waiting off the list"))
    for r in rs.open_requests(db):
        ev.blockers.append((f"{r.unit.unit_id} waiting for readiness approval since {_local_date(r.requested_at)}",
                            "/shop/readiness/"))
    week = today - timedelta(days=7)
    ready = sum(1 for e in db.query(UnitStatusEvent).filter(UnitStatusEvent.to_status == "frontline_ready")
                if e.from_status != e.to_status and _local_date(e.changed_at) and _local_date(e.changed_at) > week)
    ev.outcome = f"{ready} car{'s' if ready != 1 else ''} reached Frontline ready in the last 7 days."
    return ev


def _ads(db: Session, person: Optional[User], now: datetime, lead: bool) -> Evaluation:
    from app.services import listing_service as ls
    ev = Evaluation("ad_verification", "")
    b = ls.board(db)              # the listings page's own calendar (it dates checks by the server's UTC date)
    for v in b["remove_now"]:
        l = v.listing
        ev.items.append(Item(f"Take down {l.unit.unit_id} on {ls.channel_label(l)}: the car is {l.unit.status.value.replace('_', ' ')}",
                             f"/shop/listings/#listing-{l.id}", False, "must come down today"))
    for v in b["active"]:
        l = v.listing
        ok = v.since_verified_days is not None and v.since_verified_days <= 6
        ev.items.append(Item(f"Check {l.unit.unit_id} on {ls.channel_label(l)}", f"/shop/listings/#listing-{l.id}", ok,
                             "never checked" if v.since_verified_days is None else
                             f"checked {v.since_verified_days} day{'s' if v.since_verified_days != 1 else ''} ago"))
        if not l.url:
            ev.blockers.append((f"{l.unit.unit_id} on {ls.channel_label(l)} has no link to check.", f"/shop/listings/#listing-{l.id}"))
    ev.outcome = (f"{len(b['not_listed'])} Frontline ready car{'s' if len(b['not_listed']) != 1 else ''} with no ad; "
                  f"{len(b['remove_now'])} ad{'s' if len(b['remove_now']) != 1 else ''} still up for a car that has gone.")
    return ev


# --- LSW-1 (D-APP-61): responsibilities checked from records production already has -------------------------------------

FRAZER_LABELS = {"vehicles": "Vehicles", "customer_balances": "Customer balances", "payments": "Payments"}
PURCHASE_REVIEW_DAYS = 2          # provisional (D-APP-61 Q4): a purchase waits at most this many days for review


def _no_admin(ev: Evaluation, person: Optional[User], what: str) -> bool:
    if person is None or not getattr(person, "is_admin", False):
        ev.state = "no_access"
        ev.note = f"{what} is done on an administrator page, so it needs an administrator."
        return True
    return False


def _frazer(db: Session, person: Optional[User], now: datetime, lead: bool) -> Evaluation:
    from app.services import frazer_helper_service as fh
    ev = Evaluation("frazer_exports", "")
    if person is None:
        ev.state = "no_access"
        ev.note = "Frazer exports need someone assigned."
        return ev
    # the work is running the helper on the office PC; only administrators can open Frazer Intake itself
    page = "/finance/frazer/" if person.is_admin else "/standard-work/frazer_exports"
    f = fh.freshness(db)
    for t in fh.EXPORT_TYPES:
        x = f[t]
        label = FRAZER_LABELS.get(t, t.replace("_", " ").capitalize())
        if x["confirmed_at"] is None:
            ev.items.append(Item(f"{label}: no export received yet", page, False, "never received"))
            continue
        h = x["age_hours"]
        age = f"{h:.0f} hour{'s' if round(h) != 1 else ''} ago" if h < 48 else f"{h / 24:.0f} days ago"
        ev.items.append(Item(f"{label} export", page, not x["stale"],
                             f"confirmed current {age}" if not x["stale"] else f"last confirmed {age}: stale after {fh.STALE_AFTER_HOURS} hours"))
    stale = [i for i in ev.items if not i.done]
    ev.outcome = ("Every Frazer list the app reads is current." if not stale else
                  f"{len(stale)} of {len(ev.items)} Frazer list{'s' if len(ev.items) != 1 else ''} stale: pages built on "
                  f"{'it' if len(stale) == 1 else 'them'} show old information until the next export.")
    return ev


def _purchase_review(db: Session, person: Optional[User], now: datetime, lead: bool) -> Evaluation:
    from app.models.enums import ReviewStatus
    from app.models.purchase import Purchase
    ev = Evaluation("purchase_review", "")
    if _no_admin(ev, person, "Purchase review"):
        return ev
    today = now.date()
    pending = (db.query(Purchase).filter(Purchase.review_status == ReviewStatus.pending)
               .order_by(Purchase.created_at, Purchase.id).all())
    waited = {p.id: _workdays_since(_local_date(p.created_at), today) for p in pending if _local_date(p.created_at)}
    for p in pending:
        d = waited.get(p.id, 0)
        if d >= PURCHASE_REVIEW_DAYS:
            ev.items.append(Item(f"{p.purchase_id or 'Purchase'} of {p.purchase_date:%b %-d}", f"/purchases/{p.id}/edit", False,
                                 f"waiting {d} workdays for review", late=d > PURCHASE_REVIEW_DAYS))
    done_today = (db.query(Purchase).filter(Purchase.review_status != ReviewStatus.pending, Purchase.reviewed_at.isnot(None))
                  .order_by(Purchase.reviewed_at.desc()).limit(500).all())
    for p in done_today:
        if _local_date(p.reviewed_at) == today:
            ev.items.append(Item(f"{p.purchase_id or 'Purchase'} of {p.purchase_date:%b %-d}", f"/purchases/{p.id}/edit", True,
                                 "reviewed today"))
    oldest = max(((today - _local_date(p.created_at)).days for p in pending if _local_date(p.created_at)), default=None)
    ev.outcome = (f"{len(pending)} purchase{'s' if len(pending) != 1 else ''} waiting for review"
                  + (f"; the oldest entered {oldest} days ago." if oldest is not None else ".")) if pending else "No purchase is waiting for review."
    return ev


def _review_questions(db: Session, person: Optional[User], now: datetime, lead: bool) -> Evaluation:
    """A note alone never completes a question (D-APP-61 item 8). See the module rules."""
    from app.models.monthly_review import ReviewIssueEvent
    from app.services import my_actions_service as ma
    ev = Evaluation("review_questions", "")
    if person is None:
        ev.state = "no_access"
        ev.note = "Each Monthly Review question is done by the person who owns it."
        return ev
    today = now.date()
    mine = ma.my_issues(db, person)
    ids = [i.id for i in mine]
    todays = {}
    if ids:
        for e in db.query(ReviewIssueEvent).filter(ReviewIssueEvent.issue_pk.in_(ids)).order_by(ReviewIssueEvent.id):
            if _local_date(e.created_at) == today:
                todays.setdefault(e.issue_pk, []).append(e)
    url = lambda i: f"/my-actions/{i.issue_id}"
    for i in mine:
        evs = todays.get(i.id, [])
        noted = any(e.user_id == person.id and (e.body or "").strip() for e in evs)
        moved = [e for e in evs if e.event_type == "due_date" and i.due_date and i.due_date > today]
        if i.status == "resolved":
            if any(e.event_type == "status" for e in evs):
                ev.items.append(Item(f"{i.issue_id}: {i.title}", url(i), True, "resolved today"))
            continue
        if moved and any(e.user and e.user.is_admin and e.user_id != person.id for e in moved):
            ev.items.append(Item(f"{i.issue_id}: {i.title}", url(i), True,
                                 f"deferred to {i.due_date:%b %-d} by an administrator"))
            continue
        if moved and noted:
            ev.items.append(Item(f"{i.issue_id}: {i.title}", url(i), True,
                                 f"progress noted; next action {i.due_date:%b %-d}"))
            continue
        if moved:
            ev.items.append(Item(f"{i.issue_id}: {i.title}", url(i), False,
                                 f"date moved to {i.due_date:%b %-d} without a note: say what was done"))
            continue
        if i.due_date is None or i.due_date > today:
            continue                                   # a valid next-action date: nothing needed today
        late = (today - i.due_date).days
        why = "due today" if late == 0 else f"due {late} day{'s' if late != 1 else ''} ago"
        if noted:
            why += "; note added today: resolve it or set the next date"
        ev.items.append(Item(f"{i.issue_id}: {i.title}", url(i), False, why, late=late > 0))
    waiting = sum(1 for i in mine if i.status == "waiting")
    if waiting:
        ev.blockers.append((f"{waiting} question{'s' if waiting != 1 else ''} marked waiting on someone else.", "/my-actions/"))
    still = sum(1 for i in mine if i.status != "resolved")
    ev.outcome = f"{still} question{'s' if still != 1 else ''} of yours still open." if still else "None of your questions is open."
    return ev


def _feedback(db: Session, person: Optional[User], now: datetime, lead: bool) -> Evaluation:
    """Management standard work (D-APP-61 item 7): answer employees' suggestions with a decision or a question."""
    from app.services import lsw_service as ls
    ev = Evaluation("feedback_response", "")
    if _no_admin(ev, person, "Answering suggestions"):
        return ev
    today = now.date()
    vs = ls.inbox(db, today)
    for v in vs:
        if v.awaiting_management and v.p.author_user_id != person.id and v.waiting_days >= ls.RESPONSE_DAYS:
            ev.items.append(Item(f"{v.p.proposal_id}: {v.current.title} ({v.p.author.display_name})",
                                 f"/standard-work/feedback/{v.p.id}", False,
                                 f"waiting {v.waiting_days} workday{'s' if v.waiting_days != 1 else ''}"
                                 + (" (acknowledged, no decision)" if v.status == "acknowledged" else ""), late=v.late))
    for e in ls.decided_on(db, person, today):
        ev.items.append(Item(f"{e.proposal.proposal_id}: {e.proposal.revisions[-1].title}", f"/standard-work/feedback/{e.proposal.id}",
                             True, f"{ls.ACTION_LABEL[e.action].lower()} today"))
    for pr in pending_revisions(db):                 # LSW-4: a revision another administrator wrote waits for a decision
        if pr.author_user_id == person.id:
            continue
        waited = _workdays_since(_local_date(pr.created_at), today)
        if waited >= ls.RESPONSE_DAYS:
            ev.items.append(Item(f"Procedure revision: {RESPONSIBILITIES[pr.responsibility_key].title if pr.responsibility_key in RESPONSIBILITIES else pr.responsibility_key}"
                                 f" version {pr.version} ({pr.author.display_name})", f"/standard-work/{pr.responsibility_key}#review",
                                 False, f"waiting {waited} operating day{'s' if waited != 1 else ''} for a second administrator",
                                 late=waited > ls.RESPONSE_DAYS))
    for pr in db.query(StandardWorkProcedure).all():
        when = pr.approved_at if pr.approved_by_user_id == person.id else pr.rejected_at if pr.rejected_by_user_id == person.id else None
        if when is not None and _local_date(when) == today and pr.author_user_id != person.id:
            ev.items.append(Item(f"Procedure revision: {pr.responsibility_key} version {pr.version}", f"/standard-work/{pr.responsibility_key}",
                                 True, f"{'approved' if pr.approved_at else 'not approved'} today"))
    waiting = [v for v in vs if v.awaiting_management]
    support = [v for v in waiting if v.p.kind == "support"]
    if support:
        ev.blockers.append((f"{len(support)} request{'s' if len(support) != 1 else ''} for support from management waiting.",
                            "/standard-work/feedback/"))
    oldest = max((v.waiting_days for v in waiting), default=0)
    ev.outcome = (f"{len(waiting)} suggestion{'s' if len(waiting) != 1 else ''} waiting for an answer; the oldest "
                  f"{oldest} workday{'s' if oldest != 1 else ''}." if waiting else "No suggestion is waiting for an answer.")
    return ev



# --- January finance routines (D-APP-67/70): three responsibilities read records the app already keeps --------------------
# No new tables. The cash count and the statements stay outside the app (paper and bank files); what the app holds is the
# Monthly Review source record that says they exist and which dates they cover, and the Frazer exports themselves.

BOOKS_START = date(2027, 1, 1)               # the 1 January 2027 opening position (D-APP-67)
FIRST_WEEKLY_CHECK = date(2027, 1, 11)       # the first weekly money check covers 1-10 Jan (JANUARY_READINESS.md section 6)
MONTH_END_AFTER = "15:00"                    # provisional: exports confirmed from this local time on WD0 count as "after closing"
CASH_COUNT_KEPT = "Count sheet (paper), filed by the counter"


def _coverage(db: Session, key: str) -> list:
    from app.models.monthly_review import ReviewSourceRecord
    return [(r.coverage_start, r.coverage_end) for r in db.query(ReviewSourceRecord).filter(
            ReviewSourceRecord.source_key == key, ReviewSourceRecord.status == "received",
            ReviewSourceRecord.coverage_start.isnot(None), ReviewSourceRecord.coverage_end.isnot(None))]


def _covered(ints: list, d: date) -> bool:
    return any(s <= d <= e for s, e in ints)


def _cash_count(db: Session, person: Optional[User], now: datetime, lead: bool) -> Evaluation:
    ev = Evaluation("cash_count", "")
    today = now.date()
    if today < BOOKS_START or not _workday(today):
        return ev
    done = _covered(_coverage(db, "cash_count"), today)
    ev.items.append(Item(f"Count for {today:%a %b %-d} done and filed", "/standard-work/cash_count", done,
                         "recorded" if done else "not recorded yet: count, sign, file the sheet, then press Count done"))
    missed = []
    d = today - timedelta(days=1)
    ints = _coverage(db, "cash_count")
    while d >= max(BOOKS_START, today - timedelta(days=14)):
        if _workday(d) and not _covered(ints, d):
            missed.append(d)
        d -= timedelta(days=1)
    if missed:
        ev.blockers.append((f"No count recorded for {', '.join(f'{x:%b %-d}' for x in sorted(missed))}. Say why on the count sheet; "
                            "it shows as a gap in the Monthly Review, never as counted.", "/standard-work/cash_count"))
    ev.outcome = "Count differences are worked out in the weekly money check (bank deposits against Frazer cash receipts)."
    return ev


def cash_count_start(today: date) -> date:
    """First day a count recorded today may cover (CQ-013): the day after the business's previous OPERATING day (the saved
    operating days, Saturday included when set, holidays excluded), never before the 1st of the month. Only closed days are
    carried; a missed operating day stays a gap. A person's own days off never close a trading day, so no user is passed."""
    first = today.replace(day=1)
    d = today - timedelta(days=1)
    while d >= first and not _workday(d):
        d -= timedelta(days=1)
    return max(d + timedelta(days=1), first)


def record_cash_count(db: Session, who: User, now: Optional[datetime] = None):
    """One tap (D-APP-64): today's count is done and the signed sheet filed. Writes the Monthly Review source record (insert-only)
    covering today and any closed days since the previous operating day (cash_count_start), never a skipped operating day
    such as a missed Saturday: a missed count stays a gap in the board and the Monthly Review."""
    from app.services import monthly_review_service as mr
    from app.services import lsw_service as ls
    ls.sync_schedules(db)              # this worker may never have loaded the saved operating days (CQ-013)
    now = now or local_now()
    today = now.date()
    a = assignment(db, "cash_count")
    if not (who.is_admin or (a is not None and who.id in (a.person_user_id, a.backup_user_id))):
        raise StandardWorkError("Only the person assigned to the cash count, their backup or an administrator can record it.")
    if not _workday(today):
        raise StandardWorkError(f"{today:%A} is not an operating day: there is no count to record.")
    if _covered(_coverage(db, "cash_count"), today):
        raise StandardWorkError("Today's count is already recorded.")
    start = cash_count_start(today)
    return mr.add_attestation(db, who, today.replace(day=1), source_key="cash_count", status="received",
                              coverage_start=start.isoformat(), coverage_end=today.isoformat(), where_kept=CASH_COUNT_KEPT,
                              note=f"Recorded from standard work by {who.display_name}.")


def _money_check(db: Session, person: Optional[User], now: datetime, lead: bool) -> Evaluation:
    ev = Evaluation("weekly_money_check", "")
    if _no_admin(ev, person, "The weekly money check"):
        return ev
    today = now.date()
    if today < FIRST_WEEKLY_CHECK:
        ev.note = f"The first weekly money check is due Mon {FIRST_WEEKLY_CHECK:%b %-d} (it covers {BOOKS_START:%b %-d} onwards)."
        return ev
    monday = today - timedelta(days=today.weekday())
    end = monday - timedelta(days=1)
    start = monday - timedelta(days=7)
    if start < BOOKS_START + timedelta(days=7):      # the first check also covers the opening days (1-10 Jan)
        start = BOOKS_START
    ints = _coverage(db, "bank_statement")
    gaps = [start + timedelta(days=i) for i in range((end - start).days + 1) if not _covered(ints, start + timedelta(days=i))]
    ev.items.append(Item(f"Bank and card files recorded for {start:%b %-d} to {end:%b %-d}", "/finance/review/", not gaps,
                         "recorded in the Monthly Review" if not gaps else
                         f"not recorded: {len(gaps)} day{'s' if len(gaps) != 1 else ''} without a statement record"))
    ev.outcome = "Lines that did not match by rule are decided in the match record; the Monthly Review shows coverage for the month."
    return ev


def _last_operating_day(first: date) -> date:
    """The last day of first's month the business trades (saved operating days, holidays excluded). CQ-015/SAT-01: with
    Saturdays open, January 2027 ends on Sat 30 Jan, not on the accounting calendar's Fri 29 Jan."""
    from app.services import business_calendar as bc
    d = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    while d >= first:
        if _workday(d):
            return d
        d -= timedelta(days=1)
    return bc.wd0_for_month(first)                     # no operating day at all (misconfigured): the accounting WD0


def _next_operating_day(d: date) -> date:
    """The first day after d the business trades again."""
    from app.services import business_calendar as bc
    for i in range(1, 15):
        if _workday(d + timedelta(days=i)):
            return d + timedelta(days=i)
    return bc.next_workday(d)


def _month_end_window(today: date):
    """The capture day whose month-end is being checked today, and the local window that counts as "after closing", or None.
    THE window rule (CQ-015, SAT-01): it opens at MONTH_END_AFTER on the month's last OPERATING day and closes when trading
    resumes, at the start of the next operating day. Exports taken after that hold the next period's activity, so they can
    never satisfy the month, however late in the accounting calendar the check is made. The routine stays visible until the
    later of the next accounting workday and the next operating day, so Monday's review still shows it."""
    from app.services import business_calendar as bc
    this = _last_operating_day(today.replace(day=1))
    prev = _last_operating_day((today.replace(day=1) - timedelta(days=1)).replace(day=1))
    if today >= this:
        wd0 = this
    elif today <= max(bc.next_workday(prev), _next_operating_day(prev)):
        wd0 = prev
    else:
        return None
    h, m = (int(x) for x in MONTH_END_AFTER.split(":"))
    nxt = _next_operating_day(wd0)
    return wd0, datetime(wd0.year, wd0.month, wd0.day, h, m), datetime(nxt.year, nxt.month, nxt.day)


# One rule for "when did Frazer take this export?" (CQ-007, CQ-009). Every path that can clear month_end_capture goes
# through extraction_verdict(): the stated cutoff on an upload, a cutoff corrected by a later Frazer Intake note, and the
# file time an Update RTO Records run recorded (stored, identical duplicate or carried). Anything that is not one complete,
# valid, unambiguous time consistent with the rest of the record is not evidence, and the routine stays open.
_STAMP = re.compile(r"(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}(?::\d{2})?)\s*(Z|[+-]\d{2}:?\d{2}|central|ct)?", re.IGNORECASE | re.ASCII)


def _when(text, naive_zone) -> tuple:
    """(Central wall time, UTC) for ONE complete date-time, or (None, why). The whole text must be the time: nothing is
    truncated or guessed. Accepted: 'YYYY-MM-DD HH:MM[:SS]' or with 'T', then optionally 'Central'/'CT', 'Z' or an offset
    such as '-06:00' (converted). With no zone the time is in naive_zone (Central for what people type, UTC for what the
    helper recorded). A Central time that falls in a daylight-saving change (repeated or skipped hour) is ambiguous."""
    raw = (text or "").strip()
    if not raw or raw.lower() == "unknown":
        return None, "unknown"
    m = _STAMP.fullmatch(raw)
    if not m:
        return None, f"'{raw[:40]}' is not one complete date and time (for example 2027-01-29 17:40)"
    d, t, z = m.group(1), m.group(2), (m.group(3) or "").lower()
    try:
        wall = datetime.strptime(f"{d} {t}", "%Y-%m-%d %H:%M:%S" if t.count(":") == 2 else "%Y-%m-%d %H:%M")
    except ValueError:
        return None, f"'{raw[:40]}' is not a real date and time"
    if z == "z" or z[:1] in ("+", "-"):
        # CQ-010: check the offset ourselves. fromisoformat() silently turns -05:60 into -06:00. Real offsets are whole
        # minutes 00-59 and at most 14 hours either side of UTC.
        hh, mm = (0, 0) if z == "z" else (int(z[1:3]), int(z[-2:]))
        if hh > 14 or mm > 59 or (hh == 14 and mm):
            return None, f"'{raw[:40]}' has an impossible time-zone offset"
        sign = -1 if z[:1] == "-" else 1
        aware = wall.replace(tzinfo=timezone(sign * timedelta(hours=hh, minutes=mm)))
    elif z in ("central", "ct") or naive_zone is CHICAGO:
        a, b = wall.replace(tzinfo=CHICAGO, fold=0), wall.replace(tzinfo=CHICAGO, fold=1)
        if a.utcoffset() != b.utcoffset():
            return None, f"'{raw[:40]}' falls in a daylight-saving change and is ambiguous"
        aware = a
    else:
        aware = wall.replace(tzinfo=naive_zone)
    return aware.astimezone(CHICAGO).replace(tzinfo=None), aware.astimezone(UTC).replace(tzinfo=None)


def extraction_verdict(stamp, *, naive_zone, received_utc: Optional[datetime], now_local: datetime,
                       declared: Optional[date], frm: datetime, to: datetime) -> tuple:
    """THE freshness rule for one piece of evidence. Returns (confirmed, Central time or None, reason).
    Confirmed only when the time is valid (_when), not later than the file was received, not in the future, on the
    declared export date when one was declared, and inside the closing window frm <= time < to (Central)."""
    local, utc = _when(stamp, naive_zone)
    if local is None:
        return False, None, utc
    if received_utc is not None and utc > received_utc:
        rec = received_utc.replace(tzinfo=UTC).astimezone(CHICAGO)
        return False, local, f"{local:%-I:%M %p %b %-d} is after the file was received ({rec:%-I:%M %p %b %-d}): impossible"
    if local > now_local:
        return False, local, f"{local:%-I:%M %p %b %-d} is in the future"
    if declared is not None and local.date() != declared:
        return False, local, f"{local:%-I:%M %p %b %-d} contradicts the declared export date {declared:%b %-d}"
    if not frm <= local < to:
        return False, local, f"{local:%-I:%M %p %b %-d} is outside the closing window"
    return True, local, f"{local:%-I:%M %p %b %-d}, after closing"


def _helper_received(r, res) -> Optional[datetime]:
    v = res.get("received_at")
    if v:
        got, utc = _when(v, UTC)
        return utc if got is not None else None
    return getattr(r, "finished_at", None)


def _after_resumed(src: str, when: datetime, to: datetime, wd0: date) -> str:
    """CQ-015: evidence taken once trading had resumed holds later activity. It is kept as it is (its own time), but it
    never counts for the month: a person must review it."""
    return (f"{src} was taken at {when:%-I:%M %p %a %b %-d}, after trading resumed on {to:%a %b %-d}: it cannot be the "
            f"capture for {wd0:%b %-d}. Label it \"as of {when:%b %-d}\" and tell Drew (manual review)")


def _export_after_closing(db: Session, runs: list, t: str, frm: datetime, to: datetime, now: datetime, wd0: date) -> tuple:
    """CQ-007/CQ-009: when an export was EXTRACTED, never when it arrived, judged by extraction_verdict(). Evidence:
    (a) a helper run whose file for this type was stored, an identical duplicate or carried, using the file time Frazer wrote;
    (b) an upload, using its stated cutoff, or the cutoff in the newest Frazer Intake note that states one (a correction
    supersedes the original, which is never changed). One confirmed piece is enough; every rejected piece says why."""
    from app.models.frazer_intake import FrazerUpload
    lo = frm.replace(tzinfo=CHICAGO).astimezone(UTC).replace(tzinfo=None)
    reasons = []
    for r in runs:
        res = (r.results_json or {}).get(t) or {}
        if res.get("outcome") in ("stored", "duplicate", "carried") and res.get("file_written_at"):
            try:
                declared = date.fromisoformat(res["export_date"]) if res.get("export_date") else None
            except (TypeError, ValueError):
                declared = None
                reasons.append(f"helper run {r.run_id}: its export date is not a date")
                continue
            received = _helper_received(r, res)
            if received is not None and received < lo:
                continue                                   # an earlier run: not evidence for this capture
            ok, when, why = extraction_verdict(res["file_written_at"], naive_zone=UTC, received_utc=received,
                                               now_local=now, declared=declared, frm=frm, to=to)
            if ok:
                return True, f"Frazer wrote the file at {why} (helper run {r.run_id})"
            if when is not None and when >= to:
                reasons.append(_after_resumed(f"helper run {r.run_id}", when, to, wd0))
            elif when is None or frm <= when < to:
                reasons.append(f"helper run {r.run_id}: file time {why}")
    ups = (db.query(FrazerUpload).filter(FrazerUpload.export_type == t, FrazerUpload.status == "parsed",
                                         FrazerUpload.uploaded_at >= lo).order_by(FrazerUpload.uploaded_at).all())
    for up in ups:
        stated = [n.actual_cutoff for n in getattr(up, "notes", []) if getattr(n, "actual_cutoff", None)]
        ok, when, why = extraction_verdict(stated[-1] if stated else up.actual_cutoff, naive_zone=CHICAGO,
                                           received_utc=up.uploaded_at, now_local=now, declared=up.declared_export_date,
                                           frm=frm, to=to)
        if ok:
            return True, f"upload {up.upload_id}: Frazer cut off at {why}"
        if why == "unknown":
            reasons.append(f"upload {up.upload_id} arrived after closing, but when Frazer was cut off is unknown: "
                           "record the cutoff time on Frazer Intake, or run Update RTO Records again")
        elif when is not None and when >= to and why.endswith("outside the closing window"):
            reasons.append(_after_resumed(f"upload {up.upload_id}", when, to, wd0))
        elif why.endswith("outside the closing window"):
            reasons.append(f"upload {up.upload_id} was cut off at {why}: run it again")
        else:
            reasons.append(f"upload {up.upload_id}: the stated cutoff {why}. Correct it with a note on Frazer Intake, "
                           "or run Update RTO Records again")
    return False, ("; ".join(reasons) if reasons else
                   f"no export taken between {frm:%-I:%M %p} {wd0:%b %-d} and the start of trading on {to:%a %b %-d}")


def _month_end(db: Session, person: Optional[User], now: datetime, lead: bool) -> Evaluation:
    from app.models.frazer_helper import FrazerHelperRun
    from app.models.frazer_intake import FrazerUpload
    from app.services import frazer_helper_service as fh
    from app.services import lsw_service as ls
    ls.sync_schedules(db)                      # the window follows the saved operating days, loaded here (CQ-013, CQ-015)
    ev = Evaluation("month_end_capture", "")
    today = now.date()
    w = _month_end_window(today)
    if w is None:
        return ev
    wd0, frm, to = w
    late = today > wd0
    runs = db.query(FrazerHelperRun).filter(FrazerHelperRun.status.in_(("complete", "partial"))).order_by(FrazerHelperRun.id.desc()).limit(200).all()
    for t in fh.EXPORT_TYPES:
        label = FRAZER_LABELS.get(t, t)
        got, why = _export_after_closing(db, runs, t, frm, to, now, wd0)
        ev.items.append(Item(f"{label} export after closing on {wd0:%a %b %-d}", "/standard-work/month_end_capture", got, why,
                             late=late and not got))
    counted = _covered(_coverage(db, "cash_count"), wd0)
    ev.items.append(Item(f"Cash count for {wd0:%b %-d} recorded", "/standard-work/cash_count", counted,
                         "recorded" if counted else "no count recorded for the last operating day", late=late and not counted))
    ev.outcome = ("The lot walk, unpaid bills, deals, floor-plan file and count sheet are on paper: they are checked by their "
                  "verifiers on the next workday (the year-end packet, sheet F).")
    return ev

_ALL = (
    Responsibility(
        "collections_followup", "Collections follow-up", "Collector", "daily", "17:00", None,
        "Every past-due account you own whose next action is due today or earlier has an attempt or a new plan recorded today.",
        "Promises judged on Frazer's next list (kept or broken). Reported apart from the work done.",
        "/collections/",
        "Open Collections. The red bar at the top lists unresolved escalations: open each one first.\n"
        "Check the source date. If Frazer's list is older than 7 days, ask the office to run the Frazer export before promising anything.\n"
        "Work your accounts in the order shown (broken promises, then not paying, then overdue next actions).\n"
        "For each, make the contact and record the attempt: how, what happened, and any promise with amount and date.\n"
        "If the next step changes, record a new plan with the next action and its due date.\n"
        "If you are out, hand the account off to another collector from the account page; the due date and escalation stay.\n"
        "Never record a payment as made: only Frazer's next list shows it.",
        _collections, requires=("app.services.collections_service", "app.models.collections")),
    Responsibility(
        "shop_readiness", "Vehicle preparation and shop readiness", "Shop lead", "daily", "10:00", None,
        "Every Top 5 car has an owned next action that is not past due, and free Top 5 places are filled.",
        "Cars reaching Frontline ready (status history). Reported apart from the work done.",
        "/shop/readiness/",
        "Open Shop Readiness at the start of the day.\n"
        "Fill any free Top 5 place with the car that should finish next.\n"
        "Each Top 5 car needs a next action with an owner and a due date. Give one to any car without.\n"
        "For an overdue action: finish it, hand it off to whoever can, or record why it is delayed. Do not leave it overdue.\n"
        "Critical actions close only with what was checked (for example, the supplier confirmed shipping). If you cannot check it, record Delayed.\n"
        "Look at the parts listed under each car. Chase any part with no arrival date.\n"
        "When a car is done, submit it as ready for approval. Finishing an action never makes a car Frontline ready by itself.",
        _shop, requires=("app.services.readiness_service", "app.services.shop_readiness_service", "app.models.unit_status_event")),
    Responsibility(
        "ad_verification", "Advertisement verification and removal", "Sales", "weekly", "12:00", 4,
        "Every active listing was checked in the last 7 days, and no ad is up for a car that is rented, sold or closed.",
        "Ready cars with no ad, and ads still up for a car that has gone. Reported apart from the work done.",
        "/shop/listings/",
        "Open Listings.\n"
        "Remove now comes first: take each ad down on the site, then press Mark removed with the reason. Do this the same day.\n"
        "For each advertised car, open the ad, check that it is live and the price and terms match, then press Checked today.\n"
        "If the terms differ, change them on the listing so the history shows the change.\n"
        "Advertise any car under Ready, not advertised.\n"
        "One active listing per car per channel. A second placement on the same channel needs an administrator and a reason.",
        _ads, requires=("app.services.listing_service",)),
    Responsibility(
        "frazer_exports", "Frazer exports current", "Office", "daily", "09:00", None,
        "Each Frazer list the app reads (vehicles, customer balances, payments) is confirmed current: an upload, or a helper run that checked the file.",
        "Whether every page built on Frazer shows current information. Reported apart from the work done.",
        "/finance/frazer/",
        "On the office PC, run Update RTO Records (the Frazer helper) first thing in the morning.\n"
        "If the helper reports a problem, export the list from Frazer by hand and upload it on Frazer Intake.\n"
        "Check Frazer Intake: each list shows when it was last confirmed. Stale means older than 30 hours.\n"
        "If Frazer is down or a list cannot be exported, tell the person named below before 9:00 AM: collections and shop pages will be showing old information.",
        _frazer),
    Responsibility(
        "purchase_review", "Purchase review", "Administrator", "daily", "16:00", None,
        f"No purchase waits more than {PURCHASE_REVIEW_DAYS} workdays for review. A review recorded today is the evidence.",
        "How many purchases are waiting and how old the oldest is. Reported apart from the work done.",
        "/review/",
        "Open Review. Purchases waiting longest are first.\n"
        "For each, check the receipt, the amount, the category and the vehicle link.\n"
        "Mark it reviewed, or send it back with what is wrong. Never change an amount without the receipt.\n"
        "If a receipt is missing, ask the person who entered it before the end of the day.",
        _purchase_review, admin_only=True),
    Responsibility(
        "review_questions", "Monthly Review questions", "Whoever owns the question", "daily", "17:00", None,
        "Every question you own that is due today or earlier is resolved, or has its next-action date moved forward with a note "
        "saying what was done, or was deferred by an administrator. A note alone does not complete it.",
        "How many of your questions are still open. Reported apart from the work done.",
        "/my-actions/",
        "Open My actions. Questions due today or earlier are listed first.\n"
        "Open each one. If you have the answer, resolve it with a note saying what was decided.\n"
        "If it needs more time, write what you did and set the date of the next action in the same update.\n"
        "If you are waiting on someone else, set the status to Waiting, say who, and set the date you will check again.\n"
        "If you cannot answer it, say so in a note: the administrator will reassign it.",
        _review_questions, per_owner=True),
    Responsibility(
        "feedback_response", "Answer employees' suggestions", "Administrator (management)", "daily", "16:00", None,
        "Every suggestion waiting on management gets a decision or a question within 2 workdays: approve, not approve with "
        "the reason, defer with the date it comes back, or ask for clarification. An acknowledgement alone does not count.",
        "How many suggestions are waiting and how long the oldest has waited. Reported apart from the work done.",
        "/standard-work/feedback/",
        "Open Suggestions. Those waiting longest are first; requests for support come before ideas.\n"
        "Procedure revisions another administrator wrote wait for you too: open each, then approve it or say why not.\n"
        "Read the suggestion and its history. If anything is unclear, ask: the question goes to the person and the clock stops.\n"
        "Decide: approve, not approve (say why: the person sees it), or defer with a reason and the date it comes back.\n"
        "Approval is agreement only. To make a responsibility official, change it on Standard work and assign it.\n"
        "Never decide your own suggestion: another administrator does.",
        _feedback, admin_only=True),
    Responsibility(
        "cash_count", "End-of-day cash count", "General manager", "daily", "17:30", None,
        "Today's drawer and every other place cash is kept are counted by two people, the sheet is signed and filed, and the count is "
        "recorded here with one tap. A missed day stays a gap; it is never recorded later as counted.",
        "Differences between counts, Frazer cash receipts and bank deposits, worked out in the weekly money check.",
        "/standard-work/cash_count",
        "After the last customer, count the drawer and every other place cash is kept. A second person counts again.\n"
        "Write each total on the count sheet, list checks and slips not yet deposited, and both sign.\n"
        "Bag the deposit and keep the slip with the sheet.\n"
        "File the sheet, then press Count done on this page.\n"
        "If the totals do not agree, write both numbers and why on the sheet. Never change a number to make it agree.",
        _cash_count, requires=("app.models.monthly_review", "app.services.monthly_review_service")),
    Responsibility(
        "weekly_money_check", "Weekly money check", "Administrator", "weekly", "12:00", 0,
        "Every bank and card account's files for last week are downloaded and recorded in the Monthly Review (coverage dates), and "
        "the lines that did not match by rule are decided.",
        "How much of the month is covered by statement records. Reported apart from the work done.",
        "/finance/review/",
        "Download last week's CSV files for every bank and card account into the month's evidence folder.\n"
        "Record them in the Monthly Review: Bank statements, received, the first and last date covered, and where they are kept.\n"
        "Claude prepares the match. Decide only the lines that did not match by rule; tag owner money once.\n"
        "If an account cannot be downloaded, tell the person named below the same day.",
        _money_check, admin_only=True, requires=("app.models.monthly_review",)),
    Responsibility(
        "month_end_capture", "Month-end capture", "General manager", "monthly", "17:30", None,
        "On the last workday of the month, after the last customer: the three Frazer exports arrive after closing and the cash count is "
        "recorded. The paper sheets (lot walk, unpaid bills, deals, floor plan) are filed for their verifiers.",
        "Whether the month's starting numbers can be proven. Reported apart from the work done.",
        "/standard-work/month_end_capture",
        "Use the printed month-end packet. Each step names who does it, a backup and a verifier.\n"
        "Mid-afternoon: walk the lot and shop with the pre-filled list; list repossessions, deals in progress and unpaid bills.\n"
        "Before closing: the floor-plan portal balances and the checks not yet cleared (Drew).\n"
        "After the last customer: the cash count (two people), then Update RTO Records. Wait for DONE.\n"
        "Next workday: file every sheet and photo; each verifier checks their line.\n"
        "Never create an Opening Snapshot as practice: the app allows only one.",
        _month_end, requires=("app.models.monthly_review", "app.services.frazer_helper_service")),
)
# A responsibility whose source module is not in this release (the independent LSW release from production, D-APP-62/63)
# is dormant: not listed, not evaluated, not assignable. It appears once its module ships.
RESPONSIBILITIES = {r.key: r for r in _ALL if all(_available(m) for m in r.requires)}


# --- assignments and procedures -----------------------------------------------------------------------------------------

def get(key: str) -> Responsibility:
    r = RESPONSIBILITIES.get(key)
    if r is None:
        raise StandardWorkError("There is no such responsibility.")
    return r


def assignment(db: Session, key: str) -> Optional[StandardWorkAssignment]:
    return (db.query(StandardWorkAssignment).filter(StandardWorkAssignment.responsibility_key == key)
            .order_by(StandardWorkAssignment.id.desc()).first())


def assignment_history(db: Session, key: str) -> list:
    return (db.query(StandardWorkAssignment).filter(StandardWorkAssignment.responsibility_key == key)
            .order_by(StandardWorkAssignment.id.desc()).all())


def _user(db: Session, raw, allow_inactive: bool = False) -> Optional[User]:
    if not str(raw or "").isdigit():
        return None
    u = db.get(User, int(raw))
    if u is None or (not u.active and not allow_inactive):
        raise StandardWorkError("Choose an active person.")
    return u


def warnings(a: Optional[StandardWorkAssignment]) -> list:
    """Why an assignment could not work as it stands: shown on proposed assignments (and on any that has drifted)."""
    from app.services import user_service as us
    if a is None:
        return []
    r = RESPONSIBILITIES.get(a.responsibility_key)
    out = []
    for who, label in ((a.person, "does it"), (a.backup, "backup")):
        if who is None:
            continue
        if not us.can_sign_in(who):
            out.append(f"{who.display_name} ({label}) has no account that can sign in yet.")
        elif not who.active:
            out.append(f"{who.display_name} ({label}) has an account that is switched off.")
        if r and r.admin_only and not who.is_admin:
            out.append(f"{who.display_name} ({label}) is not an administrator, and this work is done on an administrator page.")
        if a.responsibility_key == "collections_followup" and not _can_collect(who):
            out.append(f"{who.display_name} ({label}) does not have collections access.")
    if a.escalate_to is not None and not us.can_sign_in(a.escalate_to):
        out.append(f"{a.escalate_to.display_name} (told when it can't be done) has no account that can sign in yet.")
    return out


def assign(db: Session, admin: User, key: str, person_id, backup_id, escalate_id, due_time: str,
           reason: str = "", provisional: bool = False) -> StandardWorkAssignment:
    """An official assignment keeps every check. A provisional one (a management proposal, D-APP-61) may name someone
    without an account or the access the work needs: it is saved, labelled Proposed, and warnings() shows the gap."""
    if not getattr(admin, "is_admin", False):
        raise StandardWorkError("Only an administrator can assign standard work.")
    r = get(key)
    person, backup, esc = (_user(db, x, allow_inactive=provisional) for x in (person_id, backup_id, escalate_id))
    if person is None:
        raise StandardWorkError("Choose who does it.")
    if backup is not None and backup.id == person.id:
        raise StandardWorkError("The backup must be someone else.")
    if esc is not None and esc.id == person.id:
        raise StandardWorkError("The person to tell must be someone else.")
    due_time = (due_time or r.due_time).strip()
    try:
        h, m = (int(x) for x in due_time.split(":"))
        assert 0 <= h < 24 and 0 <= m < 60
    except Exception:
        raise StandardWorkError("Give the due time as HH:MM.")
    if r.admin_only and not provisional:
        for who, label in ((person, "The person"), (backup, "The backup")):
            if who is not None and not who.is_admin:
                raise StandardWorkError(f"{label} must be an administrator: {r.title.lower()} is done on an administrator page.")
    if key == "collections_followup" and not provisional:
        for who, label in ((person, "The person"), (backup, "The backup")):
            if who is not None and not _can_collect(who):
                raise StandardWorkError(f"{label} needs collections access for collections follow-up.")
    a = StandardWorkAssignment(responsibility_key=key, person_user_id=person.id, backup_user_id=backup.id if backup else None,
                               escalate_to_user_id=esc.id if esc else None, due_time=f"{h:02d}:{m:02d}",
                               reason=(reason or "").strip()[:500] or None, set_by_user_id=admin.id, provisional=provisional)
    db.add(a)
    db.flush()
    return a


@dataclass
class Procedure:
    version: int
    steps: list
    video_url: Optional[str]
    change_reason: str
    author: str
    created_at: Optional[datetime]
    status: str = "approved"      # approved | pending | rejected (LSW-4)
    id: Optional[int] = None
    author_id: Optional[int] = None
    reviewer: str = ""
    review_note: str = ""


def _proc(p: StandardWorkProcedure) -> Procedure:
    status = "rejected" if p.rejected_at else "approved" if p.approved_at else "pending"
    who = p.rejected_by if p.rejected_at else p.approved_by
    return Procedure(p.version, [s for s in p.body.splitlines() if s.strip()], p.video_url, p.change_reason,
                     p.author.display_name, p.created_at, status, p.id, p.author_user_id,
                     who.display_name if who else "", p.review_note or "")


def procedures(db: Session, key: str) -> list:
    """The versions in force now and before, newest first (approved ones only). Version 1 is the built-in procedure unless
    an administrator replaced it. LSW-4: a revision counts only once a second administrator approved it."""
    r = get(key)
    rows = (db.query(StandardWorkProcedure).filter(StandardWorkProcedure.responsibility_key == key)
            .order_by(StandardWorkProcedure.version.desc()).all())
    out = [_proc(p) for p in rows if p.approved_at is not None]
    if not any(p.version == 1 for p in out):
        out.append(Procedure(1, r.procedure.splitlines(), None, "Built-in first version (D-APP-51 pilot)", "Development", None))
    return out


def procedure_reviews(db: Session, key: str) -> dict:
    """LSW-4: the revision waiting for a second administrator (if any) and the rejected ones, for the procedure page."""
    rows = (db.query(StandardWorkProcedure).filter(StandardWorkProcedure.responsibility_key == key)
            .order_by(StandardWorkProcedure.version.desc()).all())
    return {"pending": next((_proc(p) for p in rows if p.approved_at is None and p.rejected_at is None), None),
            "rejected": [_proc(p) for p in rows if p.rejected_at is not None]}


def pending_revisions(db: Session) -> list:
    return (db.query(StandardWorkProcedure).filter(StandardWorkProcedure.approved_at.is_(None),
                                                   StandardWorkProcedure.rejected_at.is_(None))
            .order_by(StandardWorkProcedure.id).all())


def review_revision(db: Session, admin: User, proc_id: int, action: str, note: str = "") -> StandardWorkProcedure:
    """LSW-4: a different administrator approves (it takes effect now) or rejects with the reason (the author sees it)."""
    if not getattr(admin, "is_admin", False):
        raise StandardWorkError("Only an administrator can approve a procedure.")
    p = db.get(StandardWorkProcedure, proc_id)
    if p is None or p.approved_at is not None or p.rejected_at is not None:
        raise StandardWorkError("That revision is not waiting for approval.")
    if p.author_user_id == admin.id:
        raise StandardWorkError("A second administrator approves a revision: not the one who wrote it.")
    note = (note or "").strip()
    now = datetime.utcnow()
    if action == "approve":
        p.approved_at, p.approved_by_user_id, p.review_note = now, admin.id, note[:1000] or None
    elif action == "reject":
        if len(note) < 10:
            raise StandardWorkError("Say why it is not approved (at least 10 characters): the author sees it.")
        p.rejected_at, p.rejected_by_user_id, p.review_note = now, admin.id, note[:1000]
    else:
        raise StandardWorkError("Choose approve or reject.")
    db.flush()
    return p


def revise(db: Session, admin: User, key: str, body: str, video_url: str, reason: str) -> StandardWorkProcedure:
    if not getattr(admin, "is_admin", False):
        raise StandardWorkError("Only an administrator can revise a procedure.")
    get(key)
    body, video_url, reason = (body or "").strip(), (video_url or "").strip(), (reason or "").strip()
    if not body:
        raise StandardWorkError("Write the steps, one per line.")
    if not reason:
        raise StandardWorkError("Say why the procedure is changing.")
    if video_url and not video_url.lower().startswith(("http://", "https://")):
        raise StandardWorkError("The video link must start with http:// or https://.")
    if procedure_reviews(db, key)["pending"] is not None:
        raise StandardWorkError("A revision is already waiting for a second administrator: approve or reject it first.")
    top = db.query(StandardWorkProcedure).filter(StandardWorkProcedure.responsibility_key == key) \
        .order_by(StandardWorkProcedure.version.desc()).first()
    version = max(procedures(db, key)[0].version, top.version if top else 0) + 1
    p = StandardWorkProcedure(responsibility_key=key, version=version, body=body[:8000], video_url=video_url or None,
                              change_reason=reason[:500], author_user_id=admin.id)   # pending until a second admin approves
    db.add(p)
    db.flush()
    return p


# --- evaluation and the home screen -------------------------------------------------------------------------------------

def evaluate(db: Session, key: str, person: Optional[User], now: Optional[datetime] = None, lead: bool = True) -> Evaluation:
    from app.services import lsw_service as ls
    r = get(key)
    now = now or local_now()
    ls.sync_schedules(db)
    a = assignment(db, key)
    ev = r.evaluate(db, person, now, lead)
    ev.due_at = _due(r, now, a.due_time if a else r.due_time)
    if ev.state != "no_access":
        ev.state = _state(ev, now)
        if not _workday(now.date()) and r.frequency in ("daily", "weekly") and ev.state in ("overdue", "in_progress"):
            ev.state, ev.due_at = "off_day", None
            ev.note = f"{now:%A} is not an operating day: nothing is due today. Open items wait for the next operating day."
    return ev


# --- pilot states (LSW-3, D-APP-63) -------------------------------------------------------------------------------------
# During the two-week pilot (and after), every responsibility is in exactly one of these states for the person evaluated.
# A person is never Overdue on a responsibility they have not officially accepted: until then it is Proposed, while the
# business exception itself (a late item) stays visible on the board and on their My Day. Completed and verified means
# every item is closed by a record (the evidence rules), never by a tick. The pilot evaluates the operating system.

PILOT = {"unassigned": "Unassigned", "proposed": "Proposed", "accepted": "Accepted", "blocked": "Blocked",
         "overdue": "Overdue", "verified": "Completed and verified"}
PILOT_ORDER = {"overdue": 0, "blocked": 1, "proposed": 2, "unassigned": 3, "accepted": 4, "verified": 5}
ACCOUNTABLE = ("accepted", "blocked", "overdue", "verified")


def accepted_by(db: Session, a: Optional[StandardWorkAssignment], who: Optional[User]) -> bool:
    """An OFFICIAL assignment this person (its doer or backup) has accepted. Agreeing with a proposal is not acceptance."""
    if a is None or a.provisional or who is None:
        return False
    r = RESPONSIBILITIES.get(a.responsibility_key)
    if who.id not in (a.person_user_id, a.backup_user_id) and not (r and r.per_owner):
        return False                             # per-owner work (questions): each owner accepts their own part
    from app.services import lsw_service as ls
    # D-APP-64: an acceptance carries forward to later versions that change nothing the person committed to (same role for
    # them, same due time, still official): they are never asked to confirm again what the system already knows.
    role = "person" if who.id == a.person_user_id else "backup" if who.id == a.backup_user_id else "part"
    for v in assignment_history(db, a.responsibility_key):
        if v.id > a.id:
            continue
        same = (not v.provisional and v.due_time == a.due_time and
                (role == "part" or (v.person_user_id if role == "person" else v.backup_user_id) == who.id))
        if not same:
            return False
        resp = ls.my_response(db, v, who)
        if resp is not None:
            return resp.response == "accepted"
    return False


def pilot_state(db: Session, a: Optional[StandardWorkAssignment], who: Optional[User], ev: Evaluation) -> str:
    if a is None:
        return "unassigned"
    if not accepted_by(db, a, who):
        return "proposed"
    if ev.blockers and ev.open_items:
        return "blocked"
    if ev.state == "overdue":
        return "overdue"
    if ev.state in ("done", "nothing_due"):
        return "verified"
    return "accepted"


PILOT_PURPOSE = ("Two-week standard work pilot. Its purpose is to evaluate and improve the operating system: the "
                 "responsibilities, procedures, due times, evidence rules and management's support. It does not score "
                 "anyone's performance.")


@dataclass
class PilotView:
    p: object
    day_no: int                   # operating day number within the window (0 before it starts)
    days: int                     # operating days in the window
    status: str                   # "upcoming" | "running" | "finished"


def current_pilot(db: Session, today: date) -> Optional[PilotView]:
    from app.models.lsw import LswPilot
    from app.services import lsw_service as ls
    p = db.query(LswPilot).filter(LswPilot.cancelled_at.is_(None)).order_by(LswPilot.id.desc()).first()
    if p is None:
        return None
    span = [p.first_day + timedelta(days=i) for i in range((p.last_day - p.first_day).days + 1)]
    ops = [d for d in span if ls.operating_day(d)]
    status = "upcoming" if today < p.first_day else "finished" if today > p.last_day else "running"
    return PilotView(p, sum(1 for d in ops if d <= today), len(ops), status)


def set_pilot(db: Session, admin: User, first: date, purpose: str = "", weeks: int = 2):
    from app.models.lsw import LswPilot
    if not getattr(admin, "is_admin", False):
        raise StandardWorkError("Only an administrator sets the pilot.")
    if weeks < 1 or weeks > 8:
        raise StandardWorkError("A pilot runs one to eight weeks.")
    now = datetime.utcnow()
    for old in db.query(LswPilot).filter(LswPilot.cancelled_at.is_(None)).all():
        old.cancelled_at = now                   # one pilot at a time; the earlier window stays in the history
    p = LswPilot(first_day=first, last_day=first + timedelta(days=7 * weeks - 1), purpose=(purpose or PILOT_PURPOSE).strip()[:2000],
                 set_by_user_id=admin.id)
    db.add(p)
    db.flush()
    return p


def owns_items(db: Session, key: str, user: User) -> bool:
    """Per-owner work: this person owns at least one open item (a Monthly Review question)."""
    if key != "review_questions":
        return False
    from app.models.monthly_review import ReviewIssue
    return db.query(ReviewIssue).filter(ReviewIssue.owner_user_id == user.id, ReviewIssue.status != "resolved").first() is not None


def pilot_review(db: Session, pv: "PilotView", today: date, viewer: User) -> dict:
    """What the pilot shows about the operating system (never a score of anyone): how management answered, what work the
    plan missed, what onboarding found, what was improved. Counted from the records within the window."""
    from app.models.lsw import LswAssignmentResponse, LswProposalEvent, LswUnplannedWork
    from app.services import lsw_service as ls
    from app.services import workday_service as wd
    p = pv.p
    end = min(today, p.last_day)
    in_window = lambda dt: dt is not None and p.first_day <= _local_date(dt) <= end
    vs = ls.inbox(db, today)
    submitted = [v for v in vs if in_window(v.p.created_at)]
    decided = [v for v in submitted if v.last_answer is not None and v.status not in ("awaiting_management", "acknowledged")]
    events = [e for e in db.query(LswProposalEvent).filter(LswProposalEvent.action.in_(ls.DECISIONS)).all() if in_window(e.created_at)]
    unplanned = [u for u in db.query(LswUnplannedWork).all() if p.first_day <= u.worked_on <= end]
    by_cat = {}
    for u in unplanned:
        by_cat[u.category] = by_cat.get(u.category, 0) + u.minutes
    responses = [r for r in db.query(LswAssignmentResponse).all() if in_window(r.created_at)]
    revisions = [x for x in db.query(StandardWorkProcedure).all() if in_window(x.created_at) and x.version > 1]
    b = board(db, viewer, local_now())
    rv = wd.review(db, today)
    # D-APP-64 net benefit: what the system asked people to enter by hand vs what it recognized from the records itself
    from app.models.lsw import LswAbsence, LswWorkdayItem
    from app.models.standard_work import StandardWorkAssignment as _A
    manual = {
        "suggestions and revisions": sum(1 for e in db.query(LswProposalEvent).filter(LswProposalEvent.action.in_(ls.AUTHOR_ACTIONS)).all()
                                         if in_window(e.created_at)),
        "unplanned work entries": len(unplanned),
        "assignment answers": len(responses),
        "days-away entries": sum(1 for x in db.query(LswAbsence).all() if in_window(x.created_at)),
        "workday answers": sum(1 for x in db.query(LswWorkdayItem).all() if in_window(x.created_at)),
    }
    ops = max(1, sum(1 for i in range((end - p.first_day).days + 1)
                     if ls.operating_day(p.first_day + timedelta(days=i))))
    from app.services import user_service as us
    people = max(1, us.people(db).count())
    auto_done = sum(len([i for i in x.ev.items if i.done]) for x in b["rows"])
    return {
        "manual": manual, "manual_total": sum(manual.values()), "manual_per_person_day": round(sum(manual.values()) / ops / people, 2),
        "auto_done_today": auto_done, "open_items": b["open_items"], "operating_days": ops,
        "suggestions": len(submitted), "decided": len(decided), "decisions": len(events),
        "late_now": sum(1 for v in vs if v.late), "unplanned_h": round(sum(u.minutes for u in unplanned) / 60, 1),
        "unplanned_by_cat": sorted(((ls.UNPLANNED_CATEGORIES.get(k, k), round(m / 60, 1)) for k, m in by_cat.items()), key=lambda x: -x[1]),
        "recurring_unplanned": sum(1 for u in unplanned if u.recurring),
        "accepted": sum(1 for r in responses if r.response == "accepted"), "concerns": sum(1 for r in responses if r.response == "concerns"),
        "procedure_revisions": len(revisions),
        "pilot_counts": b["pilot_counts"], "exceptions": b["exceptions"],
        "onboarding": {"people": len(rv.people), "complete": sum(1 for _, pr, _, _ in rv.people if pr.count == len(wd.QUESTIONS)),
                       "sent": sum(1 for _, pr, _, _ in rv.people if pr.sent_at), "eliminate": len(rv.eliminate),
                       "automate": len(rv.automate), "unknown": len(rv.unknown_to_mgmt), "missing": len(rv.missing)},
    }


ESCALATE_AFTER = timedelta(hours=2)     # provisional (LSW-3): accepted work this late goes to the person named "tell"


def escalates(a: Optional[StandardWorkAssignment], pilot: str, ev: Evaluation, now: datetime) -> bool:
    """Accepted work that is blocked, or overdue by ESCALATE_AFTER (or with an item already late), goes to the person the
    assignment names to tell. Work not accepted never escalates to a person: it stays a business exception on the board."""
    if a is None or a.escalate_to_user_id is None:
        return False
    if pilot == "blocked":
        return True
    return pilot == "overdue" and (any(i.late and not i.done for i in ev.items) or (ev.due_at is not None and now - ev.due_at >= ESCALATE_AFTER))


def business_exception(ev: Evaluation) -> bool:
    """A late item or a missed due time, whoever owns it and whatever its acceptance: always shown."""
    return ev.state == "overdue" or any(i.late and not i.done for i in ev.items)


@dataclass
class Card:
    r: Responsibility
    a: Optional[StandardWorkAssignment]
    ev: Evaluation
    role: str                     # "owner" | "backup" | "covering" | "own_accounts" | "own_items" | "unassigned"
    warnings: list = field(default_factory=list)
    pilot: str = "unassigned"     # PILOT state for this person (LSW-3)

    @property
    def accountable(self) -> bool:
        return self.pilot in ACCOUNTABLE


def home(db: Session, user: User, now: Optional[datetime] = None) -> dict:
    """What this person sees under "My standard work" on My actions."""
    from app.services import lsw_service as ls
    now = now or local_now()
    today = now.date()
    mine, backing, unassigned, escalated = [], [], [], []
    me_off = ls.off(db, user.id, today)
    for key, r in RESPONSIBILITIES.items():
        a = assignment(db, key)
        if a is not None and a.person_user_id == user.id:
            ev = evaluate(db, key, user, now, lead=True)
            mine.append(Card(r, a, ev, "owner", warnings(a), pilot_state(db, a, user, ev)))
        elif a is not None and a.backup_user_id == user.id:
            covering = ls.off(db, a.person_user_id, today) is not None and me_off is None
            ev = evaluate(db, key, a.person, now, lead=True)
            c = Card(r, a, ev, "covering" if covering else "backup", warnings(a), pilot_state(db, a, user, ev))
            (mine if covering else backing).append(c)
        elif key == "collections_followup":
            if _can_collect(user):                   # anyone who owns due accounts sees their own follow-ups
                ev = evaluate(db, key, user, now, lead=False)
                if ev.items:
                    mine.append(Card(r, a, ev, "own_accounts", pilot=pilot_state(db, a, user, ev)))
        elif key == "feedback_response" and a is None and user.is_admin:   # management work: every administrator until assigned
            ev = evaluate(db, key, user, now, lead=False)
            if ev.open_items:
                mine.append(Card(r, a, ev, "own_items"))
        elif r.per_owner:                            # work owned item by item: shown to whoever owns items due
            ev = evaluate(db, key, user, now, lead=False)
            if ev.items or ev.blockers:
                mine.append(Card(r, a, ev, "own_items", pilot=pilot_state(db, a, user, ev)))
        if a is None and user.is_admin and not r.per_owner:
            unassigned.append(r)
        if a is not None and a.escalate_to_user_id == user.id and a.person_user_id != user.id and not r.per_owner:
            ev = evaluate(db, key, a.person, now, lead=True)
            st = pilot_state(db, a, a.person, ev)
            if escalates(a, st, ev, now):
                escalated.append(Card(r, a, ev, "escalated", warnings(a), st))
    return {"mine": mine, "backing": backing, "unassigned": unassigned, "now": now, "states": STATES, "away": me_off,
            "escalated": escalated,
            "pilot_labels": PILOT, "overdue": sum(1 for c in mine if c.pilot == "overdue")}


# --- LSW-1 (D-APP-61): My Day and the management exception board ------------------------------------------------------

@dataclass
class DayEntry:
    label: str
    url: str
    source: str                   # the responsibility or list it comes from
    detail: str                   # evidence, or why it is still open
    how: str = ""                 # link to the procedure


def day(db: Session, user: User, now: Optional[datetime] = None) -> dict:
    """My Day: everything this person has today, in the order to do it. Built only from home() and their own lists, so it
    shows exactly what My actions and the underlying pages would show them (permissions inherited)."""
    from app.services import my_actions_service as ma
    now = now or local_now()
    today = now.date()
    sw = home(db, user, now)
    overdue, due, done, blocked, later, proposed = [], [], [], [], [], []
    for c in sw["mine"]:
        how = f"/standard-work/{c.r.key}"
        for i in c.ev.items:
            e = DayEntry(i.label, i.url, c.r.title + (f" (covering for {c.a.person.display_name})" if c.role == "covering" else ""),
                         i.evidence, how)
            if i.done:
                done.append(e)
            elif not c.accountable:              # not accepted (or not assigned): shown, never counted as overdue
                late = i.late or (c.ev.due_at and now > c.ev.due_at and c.ev.state != "off_day")
                e.detail = f"{i.evidence} · {PILOT[c.pilot].lower()}" + (" · past due for the business" if late else "")
                proposed.append(e)
            elif c.ev.state == "off_day":
                e.detail = f"{i.evidence} · next operating day"
                later.append(e)
            elif i.late or (c.ev.due_at and now > c.ev.due_at):
                overdue.append(e)
            elif c.ev.due_at and c.ev.due_at.date() > today:
                later.append(e)
            else:
                e.detail = f"{i.evidence} · due {c.ev.due_at:%-I:%M %p}" if c.ev.due_at else i.evidence
                due.append(e)
        for t, u in c.ev.blockers:
            blocked.append(DayEntry(t, u, c.r.title, "blocking", how))
    soon = today + timedelta(days=7)
    for i in ma.my_issues(db, user):
        if i.status != "resolved" and i.due_date and today < i.due_date <= soon:
            later.append(DayEntry(f"{i.issue_id}: {i.title}", f"/my-actions/{i.issue_id}", "Monthly Review questions",
                                  f"due {i.due_date:%a %b %-d}", "/standard-work/review_questions"))
    from app.services import vehicle_recon_service as vr
    questions = [DayEntry(v["title"], v["url"], "Vehicle questions",
                          "new evidence to review" if v["status"] == "review_needed" else "open") for v in vr.assigned_items(db, user)]
    from app.services import lsw_service as ls
    waiting = []                    # management actions this person is waiting on (D-APP-61 item 7)
    for v in ls.mine(db, user, today):
        if v.awaiting_management or v.status == "awaiting_author":
            who = "you: management asked a question" if v.status == "awaiting_author" else (
                f"management, {v.waiting_days} workday{'s' if v.waiting_days != 1 else ''}" + (" (late)" if v.late else ""))
            waiting.append(DayEntry(f"{v.p.proposal_id}: {v.current.title}", f"/my-responsibilities/s/{v.p.id}",
                                    ls.STATUS[v.status], f"waiting on {who}"))
    escalated = [DayEntry(f"{c.r.title}: {PILOT[c.pilot].lower()}", f"/standard-work/{c.r.key}" if not user.is_admin else "/standard-work/board",
                          f"Escalated: {c.a.person.display_name}" + (f" (backup {c.a.backup.display_name})" if c.a.backup else ""),
                          "; ".join(t for t, _ in c.ev.blockers[:1]) or f"{len(c.ev.open_items)} open item(s), due {c.ev.due_at:%-I:%M %p}"
                          if c.ev.due_at else f"{len(c.ev.open_items)} open item(s)") for c in sw["escalated"]]
    return {"now": now, "overdue": overdue, "due": due, "done": done, "blocked": blocked, "later": later, "escalated": escalated,
            "questions": questions, "sw": sw, "waiting": waiting, "workday": _workday(today), "proposed": proposed,
            "pilot": current_pilot(db, today)}


ORDER = {"overdue": 0, "in_progress": 1, "not_assigned": 2, "nothing_due": 3, "off_day": 3, "done": 4, "no_access": 5}


@dataclass
class BoardRow:
    r: Responsibility
    a: Optional[StandardWorkAssignment]
    who: Optional[User]           # the person evaluated (None: unassigned, evaluated from the administrator's view)
    ev: Evaluation
    warnings: list = field(default_factory=list)
    away: str = ""                # who is away today and who covers
    pilot: str = "unassigned"     # PILOT state (LSW-3)
    exception: bool = False       # a business exception (late), shown whatever the pilot state
    escalated_to: str = ""        # LSW-3: the person it has gone to


def board(db: Session, viewer: User, now: Optional[datetime] = None) -> dict:
    """Management exception board (administrators): every responsibility evaluated against the records, assigned or not;
    the per-owner ones once for each person who owns open items. Exceptions first. Scores nobody."""
    from app.models.monthly_review import ReviewIssue
    from app.services import lsw_service as ls
    now = now or local_now()
    today = now.date()
    rows = []
    for key, r in RESPONSIBILITIES.items():
        a = assignment(db, key)
        if r.per_owner:
            owner_ids = sorted({i.owner_user_id for i in db.query(ReviewIssue).filter(ReviewIssue.status != "resolved",
                                                                                     ReviewIssue.owner_user_id.isnot(None))})
            for uid in owner_ids:
                u = db.get(User, uid)
                ev = evaluate(db, key, u, now, lead=False)
                if ev.items or ev.blockers:
                    rows.append(BoardRow(r, a, u, ev))
            unowned = [i for i in db.query(ReviewIssue).filter(ReviewIssue.status != "resolved", ReviewIssue.owner_user_id.is_(None))]
            if unowned:
                past = sum(1 for i in unowned if i.due_date and i.due_date < now.date())
                ev = Evaluation(key, "", due_at=_due(r, now, r.due_time))
                ev.items.append(Item(f"{len(unowned)} open question{'s' if len(unowned) != 1 else ''} with no owner"
                                     + (f" ({past} past due)" if past else ""), "/finance/review/", False,
                                     "give each an owner and a due date", late=past > 0))
                ev.state = _state(ev, now)
                if not _workday(today) and ev.state in ("overdue", "in_progress"):
                    ev.state = "off_day"
                ev.outcome = "Nobody is working a question without an owner."
                if a is not None:
                    ev.note = f"{a.person.display_name} is accountable for Monthly Review: give each question an owner and a date."
                rows.append(BoardRow(r, a, None, ev, warnings(a)))
            continue
        if a is not None:
            away = ""
            why = ls.off(db, a.person_user_id, today)
            if why:
                b_away = a.backup is None or ls.off(db, a.backup_user_id, today) is not None
                away = (f"{a.person.display_name} is {'away today' if why.startswith('away') else why}" +
                        ("; nobody covers: the backup is off too." if b_away and a.backup else
                         "; there is no backup." if b_away else f"; {a.backup.display_name} covers."))
            rows.append(BoardRow(r, a, a.person, evaluate(db, key, a.person, now), warnings(a), away))
        else:
            viewer_ok = _can_collect(viewer) if key == "collections_followup" else True
            ev = evaluate(db, key, viewer if viewer_ok else None, now)
            rows.append(BoardRow(r, None, None, ev))
    for x in rows:
        x.pilot = pilot_state(db, x.a, x.who or (x.a.person if x.a else None), x.ev)
        x.exception = business_exception(x.ev)
        if x.a is not None and not x.r.per_owner and escalates(x.a, x.pilot, x.ev, now):
            x.escalated_to = x.a.escalate_to.display_name
    rows.sort(key=lambda x: (ORDER.get(x.ev.state, 9), -len(x.ev.blockers), x.a is not None, x.r.title))
    vs = ls.inbox(db, today)
    week = ls.unplanned_summary(ls.unplanned_for(db, None, today - timedelta(days=6)))
    return {
        "now": now, "rows": rows, "states": STATES, "workday": _workday(today),
        "inbox": {"waiting": sum(1 for v in vs if v.awaiting_management), "late": sum(1 for v in vs if v.late),
                  "asked": sum(1 for v in vs if v.status == "awaiting_author"),
                  "oldest": max((v.waiting_days for v in vs if v.awaiting_management), default=0)},
        "unplanned": week, "away_today": ls.absences(db, None, today) and [x for x in ls.absences(db, None, today) if x.first_day <= today],
        "proposed": sum(1 for x in rows if x.a is not None and x.a.provisional),
        "pilot_labels": PILOT, "pilot_counts": {k: sum(1 for x in rows if x.pilot == k) for k in PILOT},
        "exceptions": sum(1 for x in rows if x.exception), "pilot": current_pilot(db, today),
        "operating": ls.days_label(ls.days_for()),
        "overdue": sum(1 for x in rows if x.ev.state == "overdue"),
        "blocked": sum(1 for x in rows if x.ev.blockers),
        "unassigned": sum(1 for x in rows if x.a is None and not x.r.per_owner),
        "open_items": sum(len(x.ev.open_items) for x in rows),
    }
