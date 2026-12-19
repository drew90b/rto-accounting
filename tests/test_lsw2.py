"""
LSW-2 (D-APP-61): employees take part in designing their own standard work; management answers, visibly; unplanned work;
proposed (provisional) assignments; agreeing with or accepting an assignment; days away and backup cover; workdays.
Synthetic data only.
"""
from datetime import date, datetime

import pytest

from app.models.lsw import LswProposalEvent
from app.services import lsw_service as ls
from app.services import standard_work_service as svc
from tests.conftest import _signed_in_client
from tests.test_my_actions import today  # noqa: F401  (autouse calendar fixture)
from tests.test_standard_work import loc, user

MON = date(2026, 11, 9)                        # Monday, a workday
NOW = datetime(2026, 11, 9, 17, 0)             # local (Central), after the 4 PM due time
SAT = datetime(2026, 11, 14, 10, 0)


@pytest.fixture
def admin2_client(_override_db):
    c = _signed_in_client(_override_db, "testadmin2", "admin")
    yield c
    c.__exit__(None, None, None)


def suggest(client, **kw):
    data = {"kind": "idea", "title": "Check the lot before 9", "detail": "Cars get moved overnight"}
    data.update(kw)
    return client.post("/my-responsibilities/suggest", data=data, follow_redirects=False)


def stamp(db, p, when):
    """Backdate every event and revision of a suggestion (UTC)."""
    p.created_at = when
    for e in p.events:
        e.created_at = when
    db.commit()


# --- suggestions ----------------------------------------------------------------------------------------------------------

def test_an_employee_suggests_sees_only_their_own_and_every_answer(admin_client, employee_client, db):
    employee_client.post("/my-responsibilities/workday/later")   # LSW-3: past the first-visit start page
    r = suggest(employee_client, kind="new_responsibility", title="Walk the lot at opening", frequency="daily",
                timing="before 9 AM", est_minutes="15", dependencies="keys from the office", resources="a clipboard")
    assert r.status_code == 303 and "/my-responsibilities/s/" in r.headers["location"]
    p = db.query(ls.LswProposal).one()
    assert p.proposal_id == "SG-0001" and p.revisions[0].est_minutes == 15
    page = employee_client.get(f"/my-responsibilities/s/{p.id}").text
    assert "Walk the lot at opening" in page and "Waiting for management" in page and "keys from the office" in page
    assert "Management&#39;s answer" not in page and 'action="/standard-work/feedback/' not in page
    # management sees it in the inbox; the employee cannot open the inbox
    assert "SG-0001" in admin_client.get("/standard-work/feedback/").text
    assert employee_client.get("/standard-work/feedback/", follow_redirects=False).status_code == 403
    # a question stops the clock and is shown to the author
    assert "saved" not in loc(admin_client.post(f"/standard-work/feedback/{p.id}/act", data={"action": "clarification_requested",
                                                                                           "note": ""}, follow_redirects=False))
    admin_client.post(f"/standard-work/feedback/{p.id}/act", data={"action": "clarification_requested",
                                                                  "note": "Which gate do you open first?"})
    db.expire_all()
    assert ls.view(p, MON).status == "awaiting_author"
    page = employee_client.get(f"/my-responsibilities/s/{p.id}").text
    assert "Which gate do you open first?" in page and "Answer management" in page
    employee_client.post(f"/my-responsibilities/s/{p.id}/clarify", data={"note": "The east gate"})
    db.expire_all()
    assert ls.view(p, MON).status == "awaiting_management"
    # not approving needs an explanation the person will read
    assert "Explain why" in loc(admin_client.post(f"/standard-work/feedback/{p.id}/act", data={"action": "rejected", "note": "no"},
                                                  follow_redirects=False))
    admin_client.post(f"/standard-work/feedback/{p.id}/act", data={"action": "rejected",
                                                                  "note": "The night man already does this walk."})
    db.expire_all()
    assert ls.view(p, MON).status == "rejected"
    mine = employee_client.get("/my-responsibilities/").text
    assert "Not approved" in mine and "The night man already does this walk." in mine


def test_another_employee_never_sees_a_suggestion(admin_client, employee_client, db, _override_db):
    suggest(employee_client)
    p = db.query(ls.LswProposal).one()
    other = _signed_in_client(_override_db, "otheremployee", "employee")
    try:
        r = other.get(f"/my-responsibilities/s/{p.id}", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/my-responsibilities/"
        assert "Changed" not in other.post(f"/my-responsibilities/s/{p.id}/revise", data={"title": "Changed"},
                                           follow_redirects=False).headers["location"]
        assert len(db.query(ls.LswProposal).one().revisions) == 1
    finally:
        other.__exit__(None, None, None)


def test_revisions_keep_history_and_a_change_needs_its_responsibility(employee_client, db):
    assert "Choose the responsibility" in loc(suggest(employee_client, kind="change"))
    suggest(employee_client, kind="change", responsibility_key="purchase_review", title="Review twice a week", est_minutes="30")
    p = db.query(ls.LswProposal).one()
    employee_client.post(f"/my-responsibilities/s/{p.id}/revise", data={"title": "Review on Tuesdays and Fridays",
                                                                       "est_minutes": "40", "reason": "Fridays are quieter"})
    db.expire_all()
    assert [r.title for r in p.revisions] == ["Review twice a week", "Review on Tuesdays and Fridays"]
    assert [e.action for e in p.events] == ["submitted", "revised"]
    page = employee_client.get(f"/my-responsibilities/s/{p.id}").text
    assert "Earlier versions (1)" in page and "Review twice a week" in page
    employee_client.post(f"/my-responsibilities/s/{p.id}/withdraw", data={"note": ""})
    db.expire_all()
    assert ls.view(p, MON).status == "withdrawn"
    assert "closed" in loc(employee_client.post(f"/my-responsibilities/s/{p.id}/clarify", data={"note": "x"},
                                                follow_redirects=False))


def test_an_administrator_never_decides_their_own_suggestion(admin_client, admin2_client, db):
    suggest(admin_client, kind="support", title="Need a second scanner")
    p = db.query(ls.LswProposal).one()
    assert "different administrator" in loc(admin_client.post(f"/standard-work/feedback/{p.id}/act",
                                                              data={"action": "approved"}, follow_redirects=False))
    admin2_client.post(f"/standard-work/feedback/{p.id}/act", data={"action": "approved", "note": "Ordered"})
    db.expire_all()
    assert ls.view(p, MON).status == "approved"
    assert "already approved" in loc(admin2_client.post(f"/standard-work/feedback/{p.id}/act",
                                                        data={"action": "rejected", "note": "changed my mind entirely"},
                                                        follow_redirects=False))


def test_the_clock_counts_workdays_and_only_a_decision_stops_it(admin_client, employee_client, db):
    suggest(employee_client)
    p = db.query(ls.LswProposal).one()
    stamp(db, p, datetime(2026, 11, 4, 16, 0))                     # Wednesday: Thu, Fri, Mon = 3 workdays by Monday
    v = ls.view(p, MON)
    assert (v.status, v.waiting_days, v.late) == ("awaiting_management", 3, True)
    assert ls.view(p, date(2026, 11, 6)).waiting_days == 2 and not ls.view(p, date(2026, 11, 6)).late
    admin = user(db, "testadmin")
    ls.act(db, admin, p, "acknowledged", "Thanks, looking at it", today=MON)
    db.commit()
    v = ls.view(p, MON)
    assert v.status == "acknowledged" and v.late and v.awaiting_management   # an acknowledgement is not an answer
    # management standard work: the late suggestion is an overdue item; a decision today completes it
    ev = svc.evaluate(db, "feedback_response", admin, NOW)
    assert ev.state == "overdue" and ev.items[0].late and "acknowledged, no decision" in ev.items[0].evidence
    assert "Defer by at most a year" in str(pytest.raises(ls.LswError, ls.act, db, admin, p, "deferred", "After the busy season",
                                                          "2028-01-01", MON).value)
    assert "after today" in str(pytest.raises(ls.LswError, ls.act, db, admin, p, "deferred", "After the busy season",
                                              "2026-11-09", MON).value)
    ls.act(db, admin, p, "deferred", "After the busy season", "2026-11-20", today=MON)
    db.commit()
    assert ls.view(p, MON).status == "deferred" and not ls.view(p, MON).late
    # the deferral runs out: it waits on management again from that day
    v = ls.view(p, date(2026, 11, 24))
    assert (v.status, v.waiting_since, v.waiting_days) == ("awaiting_management", date(2026, 11, 20), 2)


def test_management_work_appears_on_an_administrators_my_day_until_assigned(admin_client, employee_client, db):
    suggest(employee_client, kind="support", title="The shop needs a parts budget")
    p = db.query(ls.LswProposal).one()
    stamp(db, p, datetime(2026, 11, 4, 16, 0))
    admin = user(db, "testadmin")
    d = svc.day(db, admin, NOW)                              # not assigned yet: shown, flagged late, never "overdue"
    assert not d["overdue"] and any("SG-0001" in e.label and "past due" in e.detail for e in d["proposed"])
    ev = svc.evaluate(db, "feedback_response", admin, NOW)
    assert any("support from management" in t for t, _ in ev.blockers)
    # the employee sees what management owes them
    emp = user(db, "testemployee")
    w = svc.day(db, emp, NOW)["waiting"]
    assert len(w) == 1 and "waiting on management, 3 workdays (late)" in w[0].detail
    assert "Waiting on management" in employee_client.get("/my-day/").text


# --- unplanned work -------------------------------------------------------------------------------------------------------

def test_unplanned_work_is_logged_with_minutes_and_summed_by_kind_for_management(admin_client, employee_client, db):
    r = employee_client.post("/my-responsibilities/unplanned", data={"what": "Jump-started a car", "minutes": "20",
                                                                    "category": "vehicle", "recurring": "1", "back": "/my-day/"},
                             follow_redirects=False)
    assert r.headers["location"].startswith("/my-day/?msg=")
    assert "minutes" in loc(employee_client.post("/my-responsibilities/unplanned", data={"what": "x y z", "minutes": "0",
                                                                                         "category": "vehicle"},
                                                 follow_redirects=False)).lower()
    assert "13 days" in loc(employee_client.post("/my-responsibilities/unplanned",
                                                 data={"what": "Future", "minutes": "5", "category": "other",
                                                       "worked_on": "2099-01-01"}, follow_redirects=False))
    rows = ls.unplanned_for(db, None, date(2000, 1, 1))
    assert len(rows) == 1 and rows[0].recurring and rows[0].user.username == "testemployee"
    s = ls.unplanned_summary(rows)
    assert (s["minutes"], s["recurring"], s["categories"][0]["label"]) == (20, 1, "Vehicle or shop")
    page = admin_client.get("/standard-work/feedback/").text
    assert "Jump-started a car" in page and "Vehicle or shop" in page
    assert "Unplanned, 7 days" in admin_client.get("/standard-work/board").text


# --- proposed assignments, answers, absences ------------------------------------------------------------------------------

def test_a_proposed_assignment_may_name_someone_without_access_and_is_labelled_with_the_gap(admin_client, employee_client, db):
    admin, emp = user(db, "testadmin"), user(db, "testemployee")
    with pytest.raises(svc.StandardWorkError):                       # an official assignment keeps every check
        svc.assign(db, admin, "purchase_review", emp.id, admin.id, admin.id, "16:00")
    a = svc.assign(db, admin, "purchase_review", emp.id, admin.id, admin.id, "16:00", "D-APP-61 matrix", provisional=True)
    emp.active = False
    db.commit()
    assert a.provisional
    w = svc.warnings(a)
    assert any("switched off" in x for x in w) and any("not an administrator" in x for x in w)
    page = admin_client.get("/standard-work/board").text
    assert "Proposed assignment" in page and "PROPOSED" in page and "not an administrator" in page
    # confirming without "proposed" is a new, official row; the proposal stays in the history
    emp.active = True
    db.commit()
    a2 = svc.assign(db, admin, "frazer_exports", emp.id, admin.id, admin.id, "09:00")
    assert not a2.provisional and len(svc.assignment_history(db, "purchase_review")) == 1


def test_the_person_agrees_or_raises_concerns_and_concerns_reach_management(admin_client, employee_client, db):
    employee_client.post("/my-responsibilities/workday/later")   # LSW-3: past the first-visit start page
    admin, emp = user(db, "testadmin"), user(db, "testemployee")
    assert "names you" in loc(employee_client.post("/my-responsibilities/respond/frazer_exports", data={"response": "accepted"},
                                                   follow_redirects=False))
    svc.assign(db, admin, "frazer_exports", emp.id, admin.id, admin.id, "09:00", provisional=True)
    db.commit()
    page = employee_client.get("/my-responsibilities/").text
    assert "Proposed by management" in page and "Looks right" in page and "Frazer exports current" in page
    employee_client.post("/my-responsibilities/respond/frazer_exports", data={"response": "accepted"})
    assert "Agreed" in employee_client.get("/my-responsibilities/").text
    employee_client.post("/my-responsibilities/respond/frazer_exports",
                         data={"response": "concerns", "note": "The office PC is off until 9:30 on Mondays."})
    p = db.query(ls.LswProposal).one()
    assert p.kind == "change" and p.responsibility_key == "frazer_exports" and "9:30" in p.revisions[0].detail
    assert "Concerns about my assignment" in admin_client.get("/standard-work/feedback/").text
    # official: the wording changes to accepting
    svc.assign(db, admin, "frazer_exports", emp.id, admin.id, admin.id, "09:30")
    db.commit()
    page = employee_client.get("/my-responsibilities/").text
    assert "Official" in page and "I accept this assignment" in page


def test_while_someone_is_away_the_backup_covers_and_the_board_says_so(admin_client, employee_client, db):
    admin, emp = user(db, "testadmin"), user(db, "testemployee")
    svc.assign(db, admin, "frazer_exports", emp.id, admin.id, admin.id, "09:00")
    db.commit()
    assert not [c for c in svc.home(db, admin, NOW)["mine"] if c.r.key == "frazer_exports"]
    assert "a week ago" in loc(employee_client.post("/my-responsibilities/absence", data={"first_day": "2026-11-09"},
                                                    follow_redirects=False))      # the real today is weeks later
    a = ls.record_absence(db, emp, emp, "2026-11-09", "2026-11-10", "Dentist", MON)
    ls.respond(db, admin, "frazer_exports", "accepted")          # the backup accepted the official assignment
    db.commit()
    mine = svc.home(db, admin, NOW)["mine"]
    assert [c.role for c in mine if c.r.key == "frazer_exports"] == ["covering"]
    assert "covering for Testemployee" in " ".join(e.source for e in svc.day(db, admin, NOW)["overdue"])
    row = [x for x in svc.board(db, admin, NOW)["rows"] if x.r.key == "frazer_exports"][0]
    assert "is away today; Testadmin covers." in row.away
    assert svc.home(db, emp, NOW)["away"] is not None
    with pytest.raises(ls.LswError):
        ls.record_absence(db, emp, admin, "2026-11-09", "", "", MON)      # an employee records only their own
    ls.cancel_absence(db, emp, a.id)
    db.commit()
    assert not [c for c in svc.home(db, admin, NOW)["mine"] if c.r.key == "frazer_exports" and c.role == "covering"]


def test_nothing_becomes_overdue_by_the_clock_on_a_day_that_is_not_a_workday(admin_client, db):
    admin = user(db, "testadmin")
    svc.assign(db, admin, "frazer_exports", admin.id, "", "", "09:00")
    ls.respond(db, admin, "frazer_exports", "accepted")
    db.commit()
    ev = svc.evaluate(db, "frazer_exports", admin, SAT.replace(hour=12))
    assert ev.state == "off_day" and ev.due_at is None and "not an operating day" in ev.note
    d = svc.day(db, admin, SAT.replace(hour=12))
    assert not d["overdue"] and not d["workday"]
    assert any("next operating day" in e.detail for e in d["later"])


def test_my_responsibilities_and_my_day_keep_new_purchase_one_tap_away(employee_client):
    employee_client.post("/my-responsibilities/workday/later")   # LSW-3: past the first-visit start page
    for url in ("/my-day/", "/my-responsibilities/"):
        page = employee_client.get(url).text
        assert 'href="/purchases/new"' in page.split('class="mr-page', 1)[1], url
    page = employee_client.get("/my-responsibilities/").text
    assert "Nothing is assigned to you yet" in page and 'href="/my-responsibilities/"' in page   # in the menu
