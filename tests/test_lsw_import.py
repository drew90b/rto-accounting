"""
Reviewed import of preview LSW records (D-APP-63): plan first (nothing written), apply only the reviewed file (SHA-256) with
the approver's name, once; history and authors kept; never accounts, never official assignments, never business records.
Synthetic data only.
"""
import json

import pytest

from app.models.lsw import (LswImport, LswProposal, LswProposalEvent, LswProposalRevision, LswUnplannedWork, LswWorkdayItem)
from app.models.standard_work import StandardWorkAssignment
from app.services import lsw_service as ls
from app.services import lsw_transfer_service as t
from app.services import standard_work_service as svc
from app.services import workday_service as wd
from tests.test_my_actions import today  # noqa: F401  (autouse calendar fixture)
from tests.test_standard_work import user


def _preview_records(db):
    admin, emp = user(db, "testadmin"), user(db, "testemployee")
    p = ls.submit(db, emp, {"kind": "idea", "title": "Check the lot before 9", "detail": "Cars get moved overnight"})
    ls.act(db, admin, p, "clarification_requested", "Which lot?", "", svc.local_now().date())
    ls.clarify(db, emp, p, "The back lot")
    ls.revise(db, emp, p, {"title": "Check the back lot before 9", "detail": "Cars get moved overnight", "reason": "clearer"})
    db.add(LswUnplannedWork(user_id=emp.id, worked_on=svc.local_now().date(), minutes=20, category="customer", what="Walk-in"))
    wd.add(db, emp, "morning", "Unlock the lot", 15)
    svc.assign(db, admin, "frazer_exports", emp.id, admin.id, admin.id, "09:00", provisional=True)
    ls.respond(db, emp, "frazer_exports", "accepted")
    db.commit()
    return json.dumps(t.export(db), default=str).encode()


def _wipe(db):
    from app.models.lsw import LswAssignmentResponse, LswWorkdayMark
    for m in (LswAssignmentResponse, LswWorkdayItem, LswWorkdayMark, LswProposalEvent, LswProposalRevision, LswProposal,
              LswUnplannedWork, StandardWorkAssignment):
        db.query(m).delete()
    db.commit()


def test_plan_writes_nothing_and_apply_needs_the_reviewed_file_and_an_approver(admin_client, employee_client, db):
    raw = _preview_records(db)
    _wipe(db)
    p = t.plan(db, raw)
    assert p.ok and p.users_missing == [] and p.counts["lsw_proposals"] == 1 and p.counts["lsw_proposal_events"] == 4
    assert p.proposed_assignments == 1 and "not imported" in t.report(p, "store.json")
    assert db.query(LswProposal).count() == 0                                          # a plan writes nothing
    with pytest.raises(t.TransferError, match="not the one that was reviewed"):
        t.apply(db, raw, "0" * 64, "Drew", "store.json")
    with pytest.raises(t.TransferError, match="who reviewed"):
        t.apply(db, raw, p.sha, "", "store.json")
    counts = t.apply(db, raw, p.sha, "Drew", "store.json")
    db.commit()
    q = db.query(LswProposal).one()
    assert q.proposal_id == "SG-0001" and q.author.username == "testemployee"
    assert [e.action for e in q.events] == ["submitted", "clarification_requested", "clarified", "revised"]
    assert [r.title for r in q.revisions] == ["Check the lot before 9", "Check the back lot before 9"]   # history kept
    assert ls.view(q, svc.local_now().date()).status == "awaiting_management"
    assert db.query(LswUnplannedWork).count() == 1 and db.query(LswWorkdayItem).count() == 1
    assert db.query(StandardWorkAssignment).count() == 0                                # proposals only on request
    assert db.query(LswImport).one().approved_by == "Drew" and counts["lsw_proposals"] == 1
    with pytest.raises(t.TransferError, match="already been imported"):                 # never twice
        t.apply(db, raw, p.sha, "Drew", "store.json")


def test_missing_people_refuse_the_whole_import_and_proposed_assignments_stay_proposed(admin_client, employee_client, db):
    raw = _preview_records(db)
    _wipe(db)
    st = json.loads(raw)
    st["users"] = {k: ("trevor" if v == "testemployee" else v) for k, v in st["users"].items()}
    bad = json.dumps(st).encode()
    p = t.plan(db, bad)
    assert not p.ok and p.users_missing == ["trevor"]
    with pytest.raises(t.TransferError, match="never created"):
        t.apply(db, bad, p.sha, "Drew", "x")
    assert db.query(LswProposal).count() == 0
    p = t.plan(db, raw, with_proposed=True)
    t.apply(db, raw, p.sha, "Drew", "x", with_proposed=True)
    db.commit()
    a = db.query(StandardWorkAssignment).one()
    assert a.provisional and svc.pilot_state(db, a, a.person, svc.evaluate(db, "frazer_exports", a.person)) == "proposed"


def test_a_used_suggestion_number_is_renumbered_and_listed(admin_client, employee_client, db):
    raw = _preview_records(db)                                                          # SG-0001 stays in the target
    db.query(StandardWorkAssignment).delete()
    db.commit()
    p = t.plan(db, raw)
    assert [o for o, _ in p.renumbered] == ["SG-0001"]
    counts = t.apply(db, raw, p.sha, "Drew", "x")
    db.commit()
    assert db.query(LswProposal).count() == 2 and list(counts["renumbered"]) == ["SG-0001"]
    assert t.plan(db, raw).already_imported
    with pytest.raises(t.TransferError, match="not a store export"):
        t.plan(db, b"[1, 2]")
