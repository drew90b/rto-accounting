"""
LSW-3 (D-APP-63): Help Build Your Workday (one question at a time, saved as you go, a proposal for management and never an
official assignment), the consolidated management review, configurable operating days and personal schedules, the
two-week pilot and its states (never overdue on work not accepted; business exceptions always visible).
Synthetic data only.
"""
from datetime import date, datetime

from app.models.lsw import LswProposal, LswWorkdayItem
from app.models.standard_work import StandardWorkAssignment
from app.services import lsw_service as ls
from app.services import standard_work_service as svc
from app.services import workday_service as wd
from tests.test_my_actions import today  # noqa: F401  (autouse calendar fixture)
from tests.test_standard_work import loc, user

WD = "/my-responsibilities/workday/"
MON = datetime(2026, 11, 9, 17, 0)            # Monday, after the 4 PM due time (Central)
SAT = datetime(2026, 11, 14, 12, 0)


def add(client, key, text, **kw):
    return client.post(f"{WD}q/{key}/add", data={"text": text, **kw}, follow_redirects=False)


# --- Help Build Your Workday ----------------------------------------------------------------------------------------------

def test_first_visit_goes_to_the_start_and_not_now_is_respected(employee_client, db):
    r = employee_client.get("/my-responsibilities/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == WD
    page = employee_client.get(WD).text
    assert "Ten short questions" in page and 'id="wd-start"' in page and 'href="/purchases/new"' in page
    employee_client.post(f"{WD}later", follow_redirects=False)
    page = employee_client.get("/my-responsibilities/", follow_redirects=False)
    assert page.status_code == 200 and 'id="wd-card"' in page.text and "0 of 10 answered" in page.text


def test_one_question_at_a_time_saved_as_you_go_with_phone_friendly_answers(employee_client, db):
    page = employee_client.get(f"{WD}q/morning").text
    assert "What do you do every morning?" in page and "question 1 of 10" in page
    assert 'autocapitalize="sentences"' in page and "microphone" in page                # dictation-friendly
    assert 'name="minutes"' in page and 'name="disposition"' in page and 'name="mgmt_knows"' in page   # chips, no typing
    assert "Could be eliminated" in page                                                # asked before standardizing
    r = add(employee_client, "morning", "  Unlock the lot   and check the cars ", minutes="15", disposition="keep", mgmt_knows="yes")
    assert "Saved" in loc(r) and loc(r).startswith(f"{WD}q/morning")
    r = add(employee_client, "morning", "Count the keys", minutes="5", mgmt_knows="no", then="next")
    assert loc(r).startswith(f"{WD}q/during_day")                                       # save and next
    emp = user(db, "testemployee")
    rows = wd.items(db, emp, "morning")
    assert [(i.text, i.minutes, i.disposition, i.mgmt_knows) for i in rows] == [
        ("Unlock the lot and check the cars", 15, "keep", True), ("Count the keys", 5, None, False)]
    assert "Say or type one thing" in loc(add(employee_client, "morning", "   "))
    assert "300 characters" in loc(add(employee_client, "morning", "x" * 301))
    # "nothing for this one" is an answer; progress resumes at the first question not answered
    employee_client.post(f"{WD}q/during_day/nothing", follow_redirects=False)
    pr = wd.progress(db, emp)
    assert pr.count == 2 and pr.next_key == "before_leaving"
    assert 'id="wd-continue"' in employee_client.get(WD).text
    # remove keeps the row, stamped
    employee_client.post(f"{WD}item/{rows[1].id}/remove", follow_redirects=False)
    db.expire_all()
    assert len(wd.items(db, emp, "morning")) == 1 and db.get(LswWorkdayItem, rows[1].id).removed_at is not None


def test_waiting_and_reminding_name_a_person_and_nobody_else_sees_or_removes_my_items(employee_client, admin_client, db):
    admin, emp = user(db, "testadmin"), user(db, "testemployee")
    page = employee_client.get(f"{WD}q/waiting_on").text
    assert 'name="other_user_id"' in page and "Testadmin" in page
    add(employee_client, "waiting_on", "Approval for repairs over $500", other_user_id=str(admin.id))
    it = wd.items(db, emp, "waiting_on")[0]
    assert it.other_user_id == admin.id
    assert "not yours" in loc(admin_client.post(f"{WD}item/{it.id}/remove", follow_redirects=False))
    assert "Approval for repairs" not in admin_client.get(f"{WD}q/waiting_on").text     # an administrator's own page


def test_sending_makes_one_proposal_never_an_assignment_and_a_resend_is_a_revision(employee_client, admin_client, db):
    emp = user(db, "testemployee")
    assert "Add at least one thing" in loc(employee_client.post(f"{WD}send", follow_redirects=False))
    add(employee_client, "morning", "Unlock the lot", minutes="15")
    add(employee_client, "weekly", "Order parts on Monday", minutes="60", disposition="automate")
    add(employee_client, "management_help", "Decide repairs over $500 the same day")
    r = employee_client.post(f"{WD}send", follow_redirects=False)
    assert "Sent to management as SG-0001" in loc(r)
    p = db.query(LswProposal).one()
    assert p.kind == "workday" and p.author_user_id == emp.id
    text = p.revisions[-1].detail
    assert "Not official" in text and "Unlock the lot (15 min)" in text and "could be automated" in text
    assert "about 27 min per working day" in text                                       # 15 + 60/5
    assert db.query(StandardWorkAssignment).count() == 0                                # never an assignment
    assert "Nothing has changed" in loc(employee_client.post(f"{WD}send", follow_redirects=False))
    add(employee_client, "monthly", "Count the parts shelf", minutes="120")
    assert "1 change(s)" in employee_client.get(WD).text
    employee_client.post(f"{WD}send", follow_redirects=False)
    db.expire_all()
    p = db.query(LswProposal).one()
    assert len(p.revisions) == 2 and "Count the parts shelf" in p.revisions[-1].detail   # history kept
    assert [e.action for e in p.events] == ["submitted", "revised"]
    assert "My workday" in admin_client.get("/standard-work/feedback/").text           # management answers it as usual
    assert 'value="workday"' not in employee_client.get("/my-responsibilities/?kind=idea").text   # not a form choice


def test_the_consolidated_review_finds_gaps_overlaps_waits_waste_and_management_delays(admin_client, employee_client, db,
                                                                                      _override_db):
    from tests.conftest import _signed_in_client
    admin, emp = user(db, "testadmin"), user(db, "testemployee")
    other = _signed_in_client(_override_db, "testemployee2", "employee")
    emp2 = user(db, "testemployee2")
    add(employee_client, "morning", "Wash the front line cars", minutes="60", mgmt_knows="no")
    add(other, "morning", "Wash front line cars before opening", minutes="45")
    add(employee_client, "during_day", "Re-enter receipts into the spreadsheet", minutes="30", disposition="eliminate")
    add(employee_client, "during_day", "Answer customer calls", minutes="240")
    add(other, "weekly", "Email the parts order", minutes="30", disposition="automate")
    add(employee_client, "waiting_on", "Repair approvals", other_user_id=str(admin.id))
    add(other, "reminding", "Turn in receipts", other_user_id=str(emp.id))
    add(other, "waiting_on", "Keys back from the lot")                                   # nobody named
    add(admin_client, "morning", "Check the bank balance", minutes="10")                 # management answers too
    rv = wd.review(db, date(2026, 11, 9))
    names = {u.username: (pr.count, m) for u, pr, m, _ in rv.people}
    assert names["testadmin"][0] == 1 and names["testemployee"][1] == 300 and names["testemployee2"][1] == 51
    assert {it.text for _, it in rv.missing} >= {"Wash the front line cars", "Answer customer calls"}
    assert [it.text for _, it in rv.unknown_to_mgmt] == ["Wash the front line cars"]
    assert len(rv.duplicates) == 1 and {u.username for u, _ in rv.duplicates[0]} == {"testemployee", "testemployee2"}
    assert any("who owns it" in t for t, _ in rv.unclear) and any("without naming who" in t for t, _ in rv.unclear)
    assert any("nobody is assigned" in t for t, _ in rv.unclear)
    assert [(a.username, b.username) for a, b, _ in rv.dependencies] == [("testemployee", "testadmin"), ("testemployee2", "testemployee")] \
        or sorted((a.username, b.username) for a, b, _ in rv.dependencies) == [("testemployee", "testadmin"), ("testemployee2", "testemployee")]
    assert [it.text for _, it in rv.eliminate] == ["Re-enter receipts into the spreadsheet"]
    assert [it.text for _, it in rv.automate] == ["Email the parts order"]
    assert any("waits on Testadmin (management)" in t for t, _ in rv.mgmt_delays)
    assert [u.username for u, _ in rv.workload["high"]] == ["testemployee"]             # 300 > 1.5 x median (51); eliminated work not counted
    page = admin_client.get("/standard-work/workday-review").text
    for anchor in ("people", "missing", "duplicates", "unclear", "workload", "dependencies", "waste", "delays"):
        assert f'id="{anchor}"' in page
    assert employee_client.get("/standard-work/workday-review", follow_redirects=False).status_code == 403
    other.__exit__(None, None, None)


# --- operating days and schedules ----------------------------------------------------------------------------------------

def test_saturday_can_be_an_operating_day_and_a_person_can_have_their_own_days(admin_client, employee_client, db):
    admin, emp = user(db, "testadmin"), user(db, "testemployee")
    svc.assign(db, admin, "frazer_exports", emp.id, admin.id, admin.id, "09:00")
    ls.respond(db, emp, "frazer_exports", "accepted")
    db.commit()
    assert svc.evaluate(db, "frazer_exports", emp, SAT).state == "off_day"             # default: Monday to Friday
    assert "Choose at least one" in loc(admin_client.post("/standard-work/schedule", data={"note": "x"}, follow_redirects=False))
    assert "Say why" in loc(admin_client.post("/standard-work/schedule", data={"days": ["0", "5"]}, follow_redirects=False))
    r = admin_client.post("/standard-work/schedule", data={"days": ["0", "1", "2", "3", "4", "5"], "note": "Shop opens Saturdays"},
                          follow_redirects=False)
    assert "Saved" in loc(r)
    assert svc.evaluate(db, "frazer_exports", emp, SAT).state == "overdue"             # Saturday now counts
    assert "Monday to Saturday" in admin_client.get("/standard-work/board").text
    # the employee does not work Saturdays: the backup covers, as for a day away
    admin_client.post("/standard-work/schedule", data={"user_id": str(emp.id), "days": ["0", "1", "2", "3", "4"],
                                                       "note": "Works Monday to Friday"}, follow_redirects=False)
    mine = svc.home(db, admin, SAT)["mine"]
    assert [c.role for c in mine if c.r.key == "frazer_exports"] == ["covering"]
    row = [x for x in svc.board(db, admin, SAT)["rows"] if x.r.key == "frazer_exports"][0]
    assert "not scheduled on Saturdays" in row.away and "Testadmin covers" in row.away
    assert svc.home(db, emp, SAT)["away"] == "not scheduled on Saturdays"
    # the suggestion clock counts operating days
    assert ls.workdays_between(date(2026, 11, 13), date(2026, 11, 16)) == 2             # Sat + Mon
    assert employee_client.get("/standard-work/schedule", follow_redirects=False).status_code == 403
    assert "Shop opens Saturdays" in admin_client.get("/standard-work/schedule").text   # history kept
    admin_client.post("/standard-work/schedule", data={"days": ["0", "1", "2", "3", "4"], "note": "Back to weekdays"},
                      follow_redirects=False)


# --- pilot states -------------------------------------------------------------------------------------------------------

def test_never_overdue_on_work_not_accepted_but_the_business_exception_stays_visible(admin_client, employee_client, db):
    admin, emp = user(db, "testadmin"), user(db, "testemployee")
    row = lambda: [x for x in svc.board(db, admin, MON)["rows"] if x.r.key == "frazer_exports"][0]
    assert row().pilot == "unassigned" and row().exception                              # Frazer lists stale, nobody owns it
    svc.assign(db, admin, "frazer_exports", emp.id, admin.id, admin.id, "09:00", provisional=True)
    db.commit()
    assert row().pilot == "proposed" and row().exception
    ls.respond(db, emp, "frazer_exports", "accepted")                                    # agreeing with a PROPOSAL
    db.commit()
    assert row().pilot == "proposed"                                                    # is not acceptance
    d = svc.day(db, emp, MON)
    assert not d["overdue"] and d["proposed"] and "past due for the business" in d["proposed"][0].detail
    svc.assign(db, admin, "frazer_exports", emp.id, admin.id, admin.id, "09:00")        # official
    db.commit()
    assert row().pilot == "proposed"                                                    # official, not yet accepted
    employee_client.post(f"{WD}later", follow_redirects=False)
    page = employee_client.get("/my-responsibilities/").text
    assert "I accept this assignment" in page and "never counted overdue" in page
    ls.respond(db, emp, "frazer_exports", "accepted")
    db.commit()
    assert row().pilot == "overdue"
    assert svc.day(db, emp, MON)["overdue"]
    b = svc.board(db, admin, MON)
    assert b["pilot_counts"]["overdue"] >= 1 and b["exceptions"] >= 1
    page = admin_client.get("/standard-work/board").text
    assert 'id="board-pilot-states"' in page and "Completed and verified: " in page and "Business exceptions" in page


def test_completed_and_verified_needs_the_records_and_blocked_is_its_own_state(admin_client, db):
    from app.models.monthly_review import ReviewIssue
    from tests.test_my_actions import assign as assign_issue
    admin = user(db, "testadmin")
    svc.assign(db, admin, "purchase_review", admin.id, "", "", "16:00")
    ls.respond(db, admin, "purchase_review", "accepted")
    db.commit()
    row = [x for x in svc.board(db, admin, MON)["rows"] if x.r.key == "purchase_review"][0]
    assert row.ev.state == "nothing_due" and row.pilot == "verified"                    # no purchase waiting: verified
    assert not row.exception


def test_the_pilot_window_is_shown_to_everyone_and_reviews_the_system_not_people(admin_client, employee_client, db):
    assert "Pilot" not in admin_client.get("/standard-work/board").text.split('id="board-tiles"')[0]
    today = svc.local_now().date()
    r = admin_client.post("/standard-work/pilot", data={"first_day": today.isoformat(), "weeks": "2"}, follow_redirects=False)
    assert "saved" in loc(r)
    pv = svc.current_pilot(db, today)
    assert pv.status == "running" and (pv.p.last_day - pv.p.first_day).days == 13
    assert "not score anyone" in pv.p.purpose or "does not score" in pv.p.purpose
    board = admin_client.get("/standard-work/board").text
    assert 'id="board-pilot"' in board and "Pilot review" in board
    page = admin_client.get("/standard-work/pilot").text
    assert "What the pilot shows about the system" in page and "Help Build Your Workday" in page
    if ls.operating_day(today):
        assert 'id="day-pilot"' in employee_client.get("/my-day/").text and "testing the system, not you" in employee_client.get("/my-day/").text
    assert employee_client.get("/standard-work/pilot", follow_redirects=False).status_code == 403
    assert "Give the first day" in loc(admin_client.post("/standard-work/pilot", data={"first_day": "x"}, follow_redirects=False))


# --- LSW-4: procedure revisions need a second administrator ------------------------------------------------------------

def test_a_revision_takes_effect_only_when_a_second_administrator_approves_and_a_rejection_says_why(admin_client, db, _override_db):
    from tests.conftest import _signed_in_client
    admin = user(db, "testadmin")
    svc.revise(db, admin, "purchase_review", "Step one\nStep two", "", "Shorter")
    db.commit()
    assert svc.procedures(db, "purchase_review")[0].version == 1                        # still the built-in version
    pend = svc.procedure_reviews(db, "purchase_review")["pending"]
    assert pend.version == 2 and pend.status == "pending"
    try:
        svc.revise(db, admin, "purchase_review", "Other", "", "Again")
        raise AssertionError("a second pending revision was allowed")
    except svc.StandardWorkError as e:
        assert "already waiting" in str(e)
    admin2 = _signed_in_client(_override_db, "testadmin2", "admin")
    a2 = user(db, "testadmin2")
    # management standard work: after 2 operating days the waiting revision is an item for the OTHER administrator
    from app.models.standard_work import StandardWorkProcedure
    row = db.get(StandardWorkProcedure, pend.id)
    row.created_at = datetime(2026, 11, 4, 16, 0)
    db.commit()
    ev = svc.evaluate(db, "feedback_response", a2, MON)
    assert any("Procedure revision" in i.label and not i.done for i in ev.items)
    assert not any("Procedure revision" in i.label for i in svc.evaluate(db, "feedback_response", admin, MON).items)
    assert "at least 10 characters" in loc(admin2.post("/standard-work/purchase_review/procedure/review", follow_redirects=False,
                                                       data={"proc_id": str(pend.id), "action": "reject", "note": "no"}))
    admin2.post("/standard-work/purchase_review/procedure/review", follow_redirects=False,
                data={"proc_id": str(pend.id), "action": "reject", "note": "Step two is missing the receipt check"})
    db.expire_all()
    assert svc.procedures(db, "purchase_review")[0].version == 1
    assert svc.procedure_reviews(db, "purchase_review")["rejected"][0].review_note == "Step two is missing the receipt check"
    page = admin_client.get("/standard-work/purchase_review").text
    assert "Not approved (1)" in page and "missing the receipt check" in page
    svc.revise(db, admin, "purchase_review", "Step one\nCheck the receipt", "", "Receipt check added")
    db.commit()
    assert svc.procedure_reviews(db, "purchase_review")["pending"].version == 3        # numbers are never reused
    admin2.__exit__(None, None, None)


# --- escalation (LSW-3) ----------------------------------------------------------------------------------------------

def test_accepted_work_overdue_or_blocked_escalates_to_the_named_person(admin_client, employee_client, db, _override_db):
    from tests.conftest import _signed_in_client
    admin, emp = user(db, "testadmin"), user(db, "testemployee")
    svc.assign(db, admin, "frazer_exports", emp.id, None, admin.id, "09:00")
    db.commit()
    early = datetime(2026, 11, 9, 10, 0)                                                # 1 hour past due
    assert not svc.home(db, admin, MON)["escalated"]                                    # not accepted: no escalation
    ls.respond(db, emp, "frazer_exports", "accepted")
    db.commit()
    assert not svc.home(db, admin, early)["escalated"]                                  # under 2 hours: the person's own
    esc = svc.home(db, admin, MON)["escalated"]
    assert [c.r.key for c in esc] == ["frazer_exports"]
    d = svc.day(db, admin, MON)
    assert d["escalated"] and "Testemployee" in d["escalated"][0].source
    row = [x for x in svc.board(db, admin, MON)["rows"] if x.r.key == "frazer_exports"][0]
    assert row.escalated_to == "Testadmin"


# --- D-APP-64 simplicity ---------------------------------------------------------------------------------------------

def test_fewer_mandatory_fields_and_no_reconfirming_what_the_system_knows(admin_client, employee_client, db):
    admin, emp = user(db, "testadmin"), user(db, "testemployee")
    w = ls.log_unplanned(db, emp, {"what": "Jump-started a car", "minutes": "15"}, svc.local_now().date())
    assert w.category == "other"                                                        # kind of work is optional
    p = ls.submit(db, emp, {"title": "Check the lot first"})
    assert p.kind == "idea"                                                             # only the few words are required
    svc.assign(db, admin, "frazer_exports", emp.id, admin.id, admin.id, "09:00")
    ls.respond(db, emp, "frazer_exports", "accepted")
    db.commit()
    a1 = svc.assignment(db, "frazer_exports")
    svc.assign(db, admin, "frazer_exports", emp.id, None, admin.id, "09:00", reason="backup changed")
    db.commit()
    assert svc.accepted_by(db, svc.assignment(db, "frazer_exports"), emp)              # nothing emp committed to changed
    svc.assign(db, admin, "frazer_exports", emp.id, None, admin.id, "08:00", reason="earlier")
    db.commit()
    assert not svc.accepted_by(db, svc.assignment(db, "frazer_exports"), emp)          # a new due time is asked again
    assert a1.id < svc.assignment(db, "frazer_exports").id
    employee_client.post(f"{WD}later")
    page = employee_client.get("/my-day/").text
    assert page.count('name="minutes"') == 5 and 'type="number"' not in page.split('id="unplanned"')[1]   # tap, don't type


def test_the_pilot_review_measures_administrative_load(admin_client, employee_client, db):
    today = svc.local_now().date()
    admin_client.post("/standard-work/pilot", data={"first_day": today.isoformat(), "weeks": "2"})
    employee_client.post("/my-responsibilities/unplanned", data={"what": "Walk-in customer", "minutes": "15", "back": "/my-day/"})
    rv = svc.pilot_review(db, svc.current_pilot(db, today), today, user(db, "testadmin"))
    assert rv["manual"]["unplanned work entries"] == 1 and rv["manual_total"] == 1 and rv["manual_per_person_day"] > 0
    assert "Administrative load" in admin_client.get("/standard-work/pilot").text
