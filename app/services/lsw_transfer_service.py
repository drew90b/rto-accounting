"""
Reviewed import of the preview's LSW records into another database (D-APP-63: preserve all employee feedback and proposal
history when moving from the preview to production). The source is the preview's store file
(~/rto-live-preview/store/lsw-store.json, written nightly by store.py); the tool is app/scripts/lsw_import.py.

Rules enforced:
  - Two steps. plan() reads the file and the target and reports exactly what would be written, without writing; a person
    reviews that report. apply() writes only if it is given the file's SHA-256 from the reviewed plan and the reviewer's
    name, in one transaction, and records the import (lsw_imports): the same file is never imported twice.
  - Only LSW records: suggestions with every revision and event (timestamps and authors kept), unplanned work, days away,
    Help Build Your Workday answers and marks, schedules and pilot windows. Never a business record.
  - People are matched by username. If anyone named in the file has no account in the target, nothing is written: accounts
    are never created by an import (production accounts need the owner's approval).
  - Proposed (provisional) assignments, and answers to them, are imported only on request (with_proposed=True), and then
    stay PROPOSED. Official assignments are never created. Answers to the preview's official assignments are not carried
    (the target's assignments are different records); they are counted in the plan.
  - A suggestion number already used in the target gets the next free number; the plan lists every renumbering.
  - Tables the target does not have yet (an earlier release) are skipped and named in the plan.

Caller commits (apply flushes; the script commits after the import row is written).
"""
import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.models.lsw import (LswAbsence, LswAssignmentResponse, LswImport, LswPilot, LswProposal, LswProposalEvent,
                            LswProposalRevision, LswSchedule, LswUnplannedWork, LswWorkdayItem, LswWorkdayMark)
from app.models.standard_work import StandardWorkAssignment
from app.models.user import User

CARRIED = ("lsw_proposals", "lsw_proposal_revisions", "lsw_proposal_events", "lsw_unplanned_work", "lsw_absences",
           "lsw_workday_items", "lsw_workday_marks", "lsw_schedules", "lsw_pilots")


class TransferError(ValueError):
    pass


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


@dataclass
class Plan:
    sha: str
    counts: dict
    users_needed: list
    users_missing: list
    renumbered: list              # (old, new)
    skipped_tables: list
    proposed_assignments: int
    official_answers_skipped: int
    already_imported: bool
    with_proposed: bool
    problems: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.users_missing and not self.already_imported and not self.problems


def _load(raw: bytes) -> dict:
    try:
        st = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise TransferError("The file is not a store export (JSON).")
    if not isinstance(st, dict) or "users" not in st or "lsw_proposals" not in st:
        raise TransferError("The file is not a store export: no users or suggestions section.")
    for t in CARRIED + ("assignments", "lsw_assignment_responses"):
        st.setdefault(t, [])
    st["users"] = {int(k): v for k, v in st["users"].items()}
    return st


def _user_refs(st: dict, with_proposed: bool) -> set:
    cols = {"lsw_proposals": ["author_user_id"], "lsw_proposal_revisions": ["author_user_id"],
            "lsw_proposal_events": ["actor_user_id"], "lsw_unplanned_work": ["user_id"],
            "lsw_absences": ["user_id", "recorded_by_user_id", "cancelled_by_user_id"],
            "lsw_workday_items": ["user_id", "other_user_id"], "lsw_workday_marks": ["user_id"],
            "lsw_schedules": ["user_id", "set_by_user_id"], "lsw_pilots": ["set_by_user_id"]}
    if with_proposed:
        cols["assignments"] = ["person_user_id", "backup_user_id", "escalate_to_user_id", "set_by_user_id"]
        cols["lsw_assignment_responses"] = ["user_id"]
    ids = set()
    for t, cs in cols.items():
        for r in st[t]:
            for c in cs:
                if r.get(c) is not None:
                    ids.add(r[c])
    return ids


def plan(db: Session, raw: bytes, with_proposed: bool = False) -> Plan:
    st = _load(raw)
    sha = sha256(raw)
    have = set(inspect(db.get_bind()).get_table_names())
    skipped = [t for t in CARRIED if st[t] and t not in have]
    names = {st["users"].get(i, f"?{i}") for i in _user_refs(st, with_proposed)}
    existing = {u.username for u in db.query(User).all()}
    taken = {p for (p,) in db.query(LswProposal.proposal_id).all()} if "lsw_proposals" in have else set()
    nxt = (db.query(LswProposal).count() if "lsw_proposals" in have else 0)
    renumbered = []
    for p in st["lsw_proposals"]:
        if p["proposal_id"] in taken:
            nxt += 1
            renumbered.append((p["proposal_id"], "next free number"))
    proposed_ids = {a["id"] for a in st["assignments"]}
    official_answers = sum(1 for r in st["lsw_assignment_responses"] if r["assignment_id"] not in proposed_ids)
    problems = []
    for t in ("lsw_proposal_revisions", "lsw_proposal_events"):
        known = {p["id"] for p in st["lsw_proposals"]}
        if any(r["proposal_pk"] not in known for r in st[t]):
            problems.append(f"{t}: rows that belong to no suggestion in the file.")
    done = "lsw_imports" in have and db.query(LswImport).filter(LswImport.source_sha256 == sha).first() is not None
    counts = {t: len(st[t]) for t in CARRIED if t not in skipped}
    if with_proposed:
        counts["proposed_assignments"] = len(st["assignments"])
        counts["answers_to_proposed"] = len(st["lsw_assignment_responses"]) - official_answers
    return Plan(sha, counts, sorted(names), sorted(n for n in names if n not in existing), renumbered, skipped,
                len(st["assignments"]), official_answers, done, with_proposed, problems)


def report(p: Plan, label: str) -> str:
    """The text a reviewer reads before approving."""
    out = [f"# LSW import plan: {label}", "", f"- Source SHA-256: `{p.sha}`",
           f"- Already imported into this database: {'YES (refused)' if p.already_imported else 'no'}",
           f"- People (matched by username): {', '.join(p.users_needed) or 'none'}",
           f"- **Missing in the target (import refused until they exist): {', '.join(p.users_missing) or 'none'}**",
           f"- Proposed assignments in the file: {p.proposed_assignments} "
           f"({'imported, as PROPOSED only' if p.with_proposed else 'not imported (pass --with-proposed to carry them as proposals)'})",
           f"- Answers to the preview's official assignments (not carried): {p.official_answers_skipped}",
           f"- Suggestion numbers already used here (renumbered): {', '.join(o for o, _ in p.renumbered) or 'none'}",
           f"- Tables this database does not have yet (skipped): {', '.join(p.skipped_tables) or 'none'}", "", "| Records | Count |",
           "|---|---|"]
    out += [f"| {k} | {v} |" for k, v in p.counts.items()]
    if p.problems:
        out += ["", "Problems:"] + [f"- {x}" for x in p.problems]
    out += ["", "Nothing is written by this plan. Official assignments are never created by an import.",
            f"To apply after review: `lsw_import.py apply <file> --sha256 {p.sha} --approved-by \"<name>\"`"
            + (" --with-proposed" if p.with_proposed else "")]
    return "\n".join(out)


def apply(db: Session, raw: bytes, expected_sha: str, approved_by: str, label: str, with_proposed: bool = False) -> dict:
    p = plan(db, raw, with_proposed)
    if (expected_sha or "").strip().lower() != p.sha:
        raise TransferError("The file is not the one that was reviewed (SHA-256 differs). Run the plan again and review it.")
    approved_by = (approved_by or "").strip()
    if len(approved_by) < 2:
        raise TransferError("Say who reviewed and approved the plan.")
    if p.already_imported:
        raise TransferError("This file has already been imported into this database.")
    if p.users_missing:
        raise TransferError(f"No account here for: {', '.join(p.users_missing)}. Accounts are never created by an import.")
    if p.problems:
        raise TransferError("; ".join(p.problems))
    st = _load(raw)
    have = set(inspect(db.get_bind()).get_table_names())
    by_name = {u.username: u.id for u in db.query(User).all()}
    uid = lambda old: by_name[st["users"][old]] if old is not None else None
    ts = lambda s: datetime.fromisoformat(s) if s else None
    day = lambda s: date.fromisoformat(s) if s else None

    amap = {}
    if with_proposed:
        for a in st["assignments"]:
            n = StandardWorkAssignment(responsibility_key=a["responsibility_key"], person_user_id=uid(a["person_user_id"]),
                                       backup_user_id=uid(a["backup_user_id"]), escalate_to_user_id=uid(a["escalate_to_user_id"]),
                                       due_time=a["due_time"], reason=a["reason"], set_by_user_id=uid(a["set_by_user_id"]),
                                       set_at=ts(a["set_at"]), provisional=True)
            db.add(n)
            db.flush()
            amap[a["id"]] = n.id
    pmap, ids = {}, {}
    taken = {x for (x,) in db.query(LswProposal.proposal_id).all()}
    for p0 in st["lsw_proposals"]:
        n = LswProposal(author_user_id=uid(p0["author_user_id"]), kind=p0["kind"], responsibility_key=p0["responsibility_key"],
                        created_at=ts(p0["created_at"]))
        db.add(n)
        db.flush()
        n.proposal_id = p0["proposal_id"] if p0["proposal_id"] not in taken else f"SG-{n.id:04d}"
        while n.proposal_id in taken:
            n.proposal_id = f"SG-{n.id:04d}I"
        taken.add(n.proposal_id)
        pmap[p0["id"]] = n.id
        ids[p0["proposal_id"]] = n.proposal_id
    for r in st["lsw_proposal_revisions"]:
        db.add(LswProposalRevision(proposal_pk=pmap[r["proposal_pk"]], rev=r["rev"], title=r["title"], detail=r["detail"],
                                   frequency=r["frequency"], timing=r["timing"], est_minutes=r["est_minutes"],
                                   dependencies=r["dependencies"], resources=r["resources"],
                                   author_user_id=uid(r["author_user_id"]), created_at=ts(r["created_at"])))
    for e in st["lsw_proposal_events"]:
        db.add(LswProposalEvent(proposal_pk=pmap[e["proposal_pk"]], actor_user_id=uid(e["actor_user_id"]), action=e["action"],
                                note=e["note"], defer_until=day(e["defer_until"]), created_at=ts(e["created_at"])))
    for w in st["lsw_unplanned_work"]:
        db.add(LswUnplannedWork(user_id=uid(w["user_id"]), worked_on=day(w["worked_on"]), minutes=w["minutes"], category=w["category"],
                                what=w["what"], why=w["why"], recurring=w["recurring"], responsibility_key=w["responsibility_key"],
                                created_at=ts(w["created_at"])))
    answers = 0
    if with_proposed:
        for r in st["lsw_assignment_responses"]:
            if r["assignment_id"] in amap:
                db.add(LswAssignmentResponse(assignment_id=amap[r["assignment_id"]], user_id=uid(r["user_id"]), response=r["response"],
                                             note=r["note"], proposal_pk=pmap.get(r["proposal_pk"]), created_at=ts(r["created_at"])))
                answers += 1
    for a in st["lsw_absences"]:
        db.add(LswAbsence(user_id=uid(a["user_id"]), first_day=day(a["first_day"]), last_day=day(a["last_day"]), note=a["note"],
                          recorded_by_user_id=uid(a["recorded_by_user_id"]), created_at=ts(a["created_at"]),
                          cancelled_at=ts(a["cancelled_at"]), cancelled_by_user_id=uid(a["cancelled_by_user_id"])))
    if "lsw_workday_items" in have:
        for w in st["lsw_workday_items"]:
            db.add(LswWorkdayItem(user_id=uid(w["user_id"]), question=w["question"], text=w["text"], minutes=w["minutes"],
                                  disposition=w["disposition"], mgmt_knows=w["mgmt_knows"], other_user_id=uid(w["other_user_id"]),
                                  created_at=ts(w["created_at"]), removed_at=ts(w["removed_at"]), sent_at=ts(w["sent_at"]),
                                  proposal_pk=pmap.get(w["proposal_pk"])))
        for m in st["lsw_workday_marks"]:
            db.add(LswWorkdayMark(user_id=uid(m["user_id"]), question=m["question"], mark=m["mark"], created_at=ts(m["created_at"])))
        for x in st["lsw_schedules"]:
            db.add(LswSchedule(user_id=uid(x["user_id"]), weekdays=x["weekdays"], note=x["note"],
                               set_by_user_id=uid(x["set_by_user_id"]), created_at=ts(x["created_at"])))
        for x in st["lsw_pilots"]:
            db.add(LswPilot(first_day=day(x["first_day"]), last_day=day(x["last_day"]), purpose=x["purpose"],
                            set_by_user_id=uid(x["set_by_user_id"]), created_at=ts(x["created_at"]),
                            cancelled_at=ts(x["cancelled_at"])))
    counts = dict(p.counts, answers_to_proposed=answers, renumbered={o: n for o, n in ids.items() if o != n})
    db.add(LswImport(source_sha256=p.sha, source_label=(label or "preview store")[:200], counts=json.dumps(counts, sort_keys=True),
                     approved_by=approved_by[:100]))
    db.flush()
    return counts


def export(db: Session) -> dict:
    """The same shape store.py writes in the preview: every LSW row, the proposed assignments, people by username."""
    def row(o):
        return {c.key: (v.isoformat() if isinstance(v, (date, datetime)) else v)
                for c in o.__table__.columns for v in [getattr(o, c.key)]}
    models = {"lsw_proposals": LswProposal, "lsw_proposal_revisions": LswProposalRevision, "lsw_proposal_events": LswProposalEvent,
              "lsw_unplanned_work": LswUnplannedWork, "lsw_assignment_responses": LswAssignmentResponse, "lsw_absences": LswAbsence,
              "lsw_workday_items": LswWorkdayItem, "lsw_workday_marks": LswWorkdayMark, "lsw_schedules": LswSchedule,
              "lsw_pilots": LswPilot}
    out = {"exported_at": datetime.utcnow().isoformat(), "users": {u.id: u.username for u in db.query(User).all()},
           "assignments": [row(a) for a in db.query(StandardWorkAssignment).filter(StandardWorkAssignment.provisional.is_(True))
                           .order_by(StandardWorkAssignment.id)]}
    for t, m in models.items():
        out[t] = [row(o) for o in db.query(m).order_by(m.id)]
    return out
