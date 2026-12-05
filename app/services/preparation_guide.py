"""
Guided Monthly Preparation (Slice 1a): the Today card, the four plain-language steps, disclosure of missing records, and the
preparation sign-off. Built on the Monthly Review data (monthly_review_service.build_review); it adds no figures of its own.

Rules this module enforces:
  * Preparation is never called reconciliation or close. Every page and the workbook say so.
  * A missing record ends as received, not required (with a reason), or Missing — disclosed to the CPA (PD-03). Disclosure
    lets the handoff go ahead, but the record stays missing on the page and in the workbook.
  * The sign-off needs the month to have ended and every expected record to be received, not required, or disclosed.
    Open Frazer entries, pending purchases and other open items do not block it, but the person signing must acknowledge
    that they go to the CPA as open exceptions.
  * Who signs follows the explicit policy (PD-01): two people by default; with the single-owner policy one administrator
    signs and the sign-off says independent review was not performed. The policy is never inferred from how many
    administrators exist.
  * Sign-off records are append-only ReviewStepMark rows with step_key "PREP"; withdrawing one adds a "clear" row.
"""
from datetime import date, datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.models.monthly_review import ReviewIssue, ReviewStepMark
from app.models.user import User
from app.services import business_calendar as bc
from app.services import monthly_review_service as svc
from app.services import preparation_policy as pol
from app.services import review_period as rp

PREP = "PREP"
FRAZER_ROWS = ("frazer_tx", "frazer_customers", "frazer_vehicles")
OUTSIDE_ROWS = ("bank_statement", "square", "cash_count", "floor_plan_statement", "payroll_weekly")
PLAIN = {
    "frazer_tx": "Frazer payments export for the whole month",
    "frazer_customers": "Frazer customer-balance snapshot at month end",
    "frazer_vehicles": "Frazer vehicle snapshot at month end",
    "bank_statement": "Bank statements",
    "square": "Square sales and payouts",
    "cash_count": "Signed cash count sheets",
    "floor_plan_statement": "Floor-plan lender statement",
    "payroll_weekly": "Weekly payroll records (that they exist and where; no amounts)",
}
STEPS = [
    {"n": 1, "title": "Frazer exports for the month",
     "gather": "The Frazer payments export covering the 1st through the last day of the month, and the vehicle and customer-balance "
               "snapshots exported at month end.",
     "evidence": "Exports uploaded through Update RTO Records or Frazer Intake. A snapshot with no export date counts only once someone "
                 "records the date and how they know it. A declared range is what the export says, not proof of what it holds.",
     "who": "The office runs the exports; the owner checks this step.",
     "decision": "For an upload with no export date: record the date and how you know it, or record Unknown. For anything still missing "
                 "after month end: get it, or disclose it to the CPA as missing.",
     "remains": "Nothing here matches Frazer to the bank or the cash drawers. Open balance accounts in a snapshot are not performing "
                "contracts or confirmed rentals."},
    {"n": 2, "title": "Records kept outside the app",
     "gather": "Bank statements, Square sales and payouts, signed cash count sheets, the floor-plan lender statement, and each Friday's "
               "payroll record (only that it exists and where it is kept).",
     "evidence": "The statement or sheet itself, kept where you say. Square and the floor-plan statement may be not required in a month "
                 "they were not used, with a reason. A verbal balance or an estimate is not evidence.",
     "who": "The office gathers; the owner records each one here.",
     "decision": "For each record: received (dates covered and where kept), not required (Square or floor-plan only, with a reason), "
                 "or missing and disclosed to the CPA.",
     "remains": "Recording that a statement exists does not reconcile it. No pay amounts or names are entered."},
    {"n": 3, "title": "This month's purchases",
     "gather": "Every purchase dated in the month.",
     "evidence": "Each purchase linked to its vehicle (or marked general), with its receipt and payment source, then marked reviewed. "
                 "Blank shipping or fees stay Unknown; they are never treated as $0.00.",
     "who": "Whoever bought supplies the receipt; the owner reviews.",
     "decision": "Mark each purchase reviewed, or leave it pending so the CPA sees it as an open item.",
     "remains": "Purchases nobody entered show up only when the CPA compares card and bank statements."},
    {"n": 4, "title": "Frazer entries, sign-off and the CPA workbook",
     "gather": "Entries an earlier Frazer export held that a later export covering the same date no longer lists, and entries that "
               "differ between uploads.",
     "evidence": "What you found in Frazer, written as the reason for keeping or excluding an entry. An entry nobody has checked goes to "
                 "the CPA as an open item.",
     "who": "The owner decides; the office can look entries up in Frazer.",
     "decision": "Decide each entry or leave it open; then sign off the preparation and download the workbook.",
     "remains": "Undecided entries keep the Frazer totals unreconciled. Revenue basis, cash verification and closing the books stay "
                "with the CPA."},
]


class PrepError(svc.ReviewError):
    pass


# --- which issues belong to which record row ------------------------------------------------------------------------------

def _row_issue_keys(row_key: str) -> tuple:
    if row_key == "frazer_tx":
        return ("coverage:frazer_transactions",)
    if row_key in ("frazer_customers", "frazer_vehicles"):
        return (f"snapshot:{row_key}",)
    if row_key == "payroll_weekly":
        return ("payroll:",)                                   # one per Friday; matched by prefix
    return (f"source:{row_key}",)


def _row_issues(row_key: str, issues: list) -> list:
    keys = _row_issue_keys(row_key)
    return [i for i in issues if i.kind == "auto" and i.auto_key and
            any(i.auto_key == k or (k.endswith(":") and i.auto_key.startswith(k)) for k in keys)]


def _disclosure(issue: ReviewIssue):
    for e in reversed(issue.events or []):
        if e.event_type == "status" and e.to_value == svc.STATUS_LABEL["disclosed"]:
            return e
    return None


# --- the guide ----------------------------------------------------------------------------------------------------------

def _row_item(row: dict, issues: list, period, today: date) -> dict:
    st = row["status"]
    mine = _row_issues(row["key"], issues)
    open_gap = [i for i in mine if i.status != "resolved"]
    disclosed = [i for i in open_gap if i.status == "disclosed"]
    if st in ("received", "not_required"):
        state = "done"
    elif st == "not_due" or today <= period.end:
        state = "waiting"
    elif open_gap and len(disclosed) == len(open_gap):
        state = "cpa"
    else:
        state = "action"
    text = {"received": "Received", "not_required": "Not required", "partial": "Partly received", "missing": "Missing",
            "not_due": "Not due yet"}.get(st, st)
    if state == "cpa":
        text = "Missing — disclosed to CPA"
    elif state == "waiting" and st != "not_due":
        text += " · month not ended"
    discl, seen = [], set()
    for i in disclosed:                                        # one line per distinct disclosure (payroll has one issue per Friday)
        ev = _disclosure(i)
        k = (ev.user_id, ev.body) if ev else None
        if k not in seen:
            seen.add(k)
            discl.append({"issue": i, "event": ev})
    return {"key": row["key"], "label": PLAIN.get(row["key"], row["label"]), "state": state, "status_text": text,
            "detail": row["coverage"], "still": row["outstanding"] if st not in ("received", "not_required") else "",
            "manual": row["manual"], "issues": open_gap, "disclosures": discl, "row": row,
            "can_not_require": row["key"] in ("square", "floor_plan_statement") and st != "received",
            "can_disclose": st in ("missing", "partial") and today > period.end and bool(open_gap) and len(disclosed) < len(open_gap)}


def open_exceptions(data: dict) -> dict:
    tx = data["tx"]
    undecided = [a for a in tx["absent"] if a["state"] == "undecided"]
    pur = data["purchases_detail"]
    others = [i for i in data["issues"] if svc.is_live(i) and not svc.is_missing_record_issue(i)
              and not (i.auto_key or "").startswith(("absent:", "conflict:"))]     # those entries are listed individually
    return {"undecided": undecided, "revised": tx["revised_rows"], "errored": tx["errored"], "pending": pur["pending"],
            "no_receipt": pur["no_receipt"], "issues": others, "lapsed": tx["lapsed"],
            "count": len(undecided) + len(tx["revised_rows"]) + len(tx["errored"]) + len(pur["pending"]) + len(pur["no_receipt"]) + len(others)}


def signoff_state(db: Session, month: date) -> dict:
    marks = db.query(ReviewStepMark).filter(ReviewStepMark.month == month, ReviewStepMark.step_key == PREP).order_by(ReviewStepMark.id).all()
    latest = {}
    for m in marks:
        latest[m.kind] = m
    cur = {k: (m if m.action == "set" else None) for k, m in latest.items()}
    single, signoff, confirm = cur.get("single_signoff"), cur.get("signoff"), cur.get("confirm")
    out = {"history": list(reversed(marks)), "confirm": confirm, "signed": False, "by": None, "at": None, "kind": None, "note": "",
           "disclosure": ""}
    if single is not None and (signoff is None or single.id > signoff.id):
        out.update(signed=True, by=single.user, at=single.created_at, kind="single_owner", note=single.note, disclosure=pol.SINGLE_OWNER_DISCLOSURE)
    elif signoff is not None and confirm is not None and confirm.user_id != signoff.user_id:
        out.update(signed=True, by=signoff.user, at=signoff.created_at, kind="two_person", note=signoff.note,
                   disclosure=f"Confirmed by {svc.user_name(confirm.user)} and signed off by {svc.user_name(signoff.user)}.")
    return out


def _purchases_detail(db: Session, period) -> dict:
    from app.models.purchase import Purchase
    ps = (db.query(Purchase).filter(Purchase.purchase_date >= period.start, Purchase.purchase_date <= period.end)
          .order_by(Purchase.purchase_date, Purchase.id).all())
    pending = [p for p in ps if getattr(p.review_status, "value", p.review_status) == "pending"]
    return {"all": ps, "pending": pending, "no_receipt": [p for p in ps if not p.receipt_attached]}


def build_guide(db: Session, data: dict) -> dict:
    period, today = data["period"], data["today"]
    data.setdefault("purchases_detail", _purchases_detail(db, period))
    rows = {r["key"]: r for r in data["records"]}
    items1 = [_row_item(rows[k], data["issues"], period, today) for k in FRAZER_ROWS if k in rows]
    items2 = [_row_item(rows[k], data["issues"], period, today) for k in OUTSIDE_ROWS if k in rows]
    sup = svc.supplied_dates(db)
    undated = []
    for etype in svc.SNAPSHOT_TYPES:
        for u in svc._snapshots(db, etype):
            d_, src = svc.effective_date(u, sup)
            if src in ("none", "unknown", "supplied"):
                undated.append({"upload": u, "source": src, "date": d_, "text": svc.date_text(u, sup), "row": sup.get(u.id)})
    pur = data["purchases_detail"]
    exc = open_exceptions(data)
    so = signoff_state(db, period.month)
    record_items = items1 + items2
    blockers = []
    if today <= period.end:
        blockers.append(f"The month ends {period.end:%b %-d}; sign-off opens the day after.")
    for it in record_items:
        if it["state"] == "action":
            blockers.append(f"{it['label']}: record it, or disclose it to the CPA as missing.")
    counts = {"done": 0, "action": 0, "waiting": 0, "cpa": 0}
    for it in record_items:
        counts[it["state"]] += 1
    counts["action"] += sum(1 for u in undated if u["source"] == "none")
    counts["action"] += len(exc["undecided"]) + len(pur["pending"])
    counts["cpa"] += len(exc["revised"])
    single = pol.single_owner(db)
    ready = not blockers
    steps = []
    for s in STEPS:
        st = dict(s)
        if s["n"] == 1:
            st["items"] = items1
            st["undated"] = undated
        elif s["n"] == 2:
            st["items"] = items2
        elif s["n"] == 3:
            st["purchases"] = pur
        st["done"] = _step_done(s["n"], items1, items2, undated, pur, exc, so)
        st["gaps"] = st["done"] and any(i["state"] == "cpa" for i in st.get("items", []))
        steps.append(st)
    nxt = _next(steps, items1, items2, undated, pur, exc, so, ready, period)
    return {"steps": steps, "counts": counts, "exceptions": exc, "signoff": so, "ready": ready, "blockers": blockers,
            "single_owner": single, "policies": pol.summary(db), "policy_history": pol.history(db), "next": nxt,
            "month_ended": today > period.end, "undated": undated}


def _step_done(n, items1, items2, undated, pur, exc, so) -> bool:
    if n == 1:
        return all(i["state"] in ("done", "cpa") for i in items1) and not any(u["source"] == "none" for u in undated)
    if n == 2:
        return all(i["state"] in ("done", "cpa") for i in items2)
    if n == 3:
        return not pur["pending"]
    return so["signed"]


def _next(steps, items1, items2, undated, pur, exc, so, ready, period) -> dict:
    for it in items1 + items2:
        if it["state"] == "action":
            return {"text": f"{it['label']}: record it, or disclose it to the CPA as missing", "href": f"#prep-item-{it['key']}"}
    u = next((u for u in undated if u["source"] == "none"), None)
    if u:
        return {"text": f"Record the export date of {u['upload'].upload_id} (or that it is Unknown)", "href": f"#prep-upload-{u['upload'].id}"}
    if pur["pending"]:
        return {"text": f"Review {len(pur['pending'])} purchase(s) still pending for {period.label}", "href": f"/review/?month={period.key}"}
    if exc["undecided"]:
        return {"text": f"Decide {len(exc['undecided'])} Frazer entr{'y' if len(exc['undecided']) == 1 else 'ies'} a later export no longer lists, or leave them open for the CPA",
                "href": "#figures"}
    if not so["signed"]:
        if ready:
            return {"text": "Sign off the preparation", "href": "#prep-signoff"}
        w = next((it for it in items1 + items2 if it["state"] == "waiting"), None)
        return {"text": f"Wait for month end ({period.end:%b %-d}); then gather the month-end records" if w else "Sign off the preparation",
                "href": "#prep-step-1"}
    return {"text": "Download the CPA workbook", "href": "#prep-signoff"}


# --- writes -------------------------------------------------------------------------------------------------------------

def disclose(db: Session, user: User, month: date, today: date, *, source_key: str, note: str) -> int:
    """Disclose a missing record to the CPA: each of its open automatic issues becomes 'Missing — disclosed to CPA' with the note.
    The record stays missing."""
    if not user.is_admin:
        raise PrepError("Only an administrator can disclose a missing record to the CPA.")
    if source_key not in PLAIN:
        raise PrepError("Choose a record from the list.")
    period = rp.period_for(month)
    if today <= period.end:
        raise PrepError(f"The month has not ended ({period.end:%b %-d}). Disclose a record only once it is overdue.")
    svc.sync_auto_issues(db, period, today)
    data = svc.build_review(db, month, today, sync=False)
    row = next((r for r in data["records"] if r["key"] == source_key), None)
    if row is None or row["status"] not in ("missing", "partial"):
        raise PrepError("That record is not missing for this month, so there is nothing to disclose.")
    targets = [i for i in _row_issues(source_key, data["issues"]) if i.status not in ("resolved", "disclosed")]
    if not targets:
        raise PrepError("That record has already been disclosed to the CPA.")
    for i in targets:
        svc.update_issue(db, i, user, status="disclosed", note=note)
    return len(targets)


def record_signoff(db: Session, user: User, month: date, today: date, *, kind: str, note: str = "", acknowledge: bool = False) -> ReviewStepMark:
    if not user.is_admin:
        raise PrepError("Only an administrator can sign off the preparation.")
    note = (note or "").strip()
    svc.check_restricted_text(note)
    data = svc.build_review(db, month, today, sync=False)
    g = build_guide(db, data)
    so, single = g["signoff"], g["single_owner"]
    now = datetime.utcnow()
    if kind == "clear":
        if len(note) < svc.MIN_REASON:
            raise PrepError(f"Say why the sign-off is withdrawn, in at least {svc.MIN_REASON} characters.")
        live = [k for k in ("confirm", "signoff", "single_signoff") if _current(db, month, k) is not None]
        if not live:
            raise PrepError("There is no sign-off to withdraw.")
        last = None
        for k in live:
            last = ReviewStepMark(month=month, step_key=PREP, kind=k, action="clear", note=note, user_id=user.id, created_at=now)
            db.add(last)
        db.flush()
        return last
    if kind not in ("confirm", "signoff"):
        raise PrepError("Unknown sign-off action.")
    if so["signed"]:
        raise PrepError("This month's preparation is already signed off. Withdraw it first (with a reason) to sign again.")
    if not g["ready"]:
        raise PrepError("Not ready to sign off: " + " ".join(g["blockers"][:4]) + (" And more." if len(g["blockers"]) > 4 else ""))
    if g["exceptions"]["count"] and not acknowledge:
        raise PrepError(f"{g['exceptions']['count']} open item(s) will go to the CPA as open exceptions. Tick the box to acknowledge them.")
    if kind == "confirm":
        if single:
            raise PrepError("The single-owner policy is in force: sign off directly. There is no separate confirmation.")
        if so["confirm"] is not None:
            raise PrepError("The preparation is already confirmed. A different administrator now signs off.")
        m = ReviewStepMark(month=month, step_key=PREP, kind="confirm", action="set", note=note, user_id=user.id, created_at=now)
    elif single:
        m = ReviewStepMark(month=month, step_key=PREP, kind="single_signoff", action="set",
                           note=pol.SINGLE_OWNER_DISCLOSURE + (" " + note if note else ""), user_id=user.id, created_at=now)
    else:
        if so["confirm"] is None:
            raise PrepError("Two-person policy: one administrator confirms the preparation first, then a different administrator signs off.")
        if so["confirm"].user_id == user.id:
            raise PrepError("A different administrator must sign off: the person who confirmed cannot.")
        m = ReviewStepMark(month=month, step_key=PREP, kind="signoff", action="set", note=note, user_id=user.id, created_at=now)
    db.add(m)
    db.flush()
    return m


def _current(db: Session, month: date, kind: str) -> Optional[ReviewStepMark]:
    m = (db.query(ReviewStepMark).filter(ReviewStepMark.month == month, ReviewStepMark.step_key == PREP, ReviewStepMark.kind == kind)
         .order_by(ReviewStepMark.id.desc()).first())
    return m if m is not None and m.action == "set" else None
