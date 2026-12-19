"""
Standard work, slice SW-1 (D-APP-51; docs/standard_work.md). Synthetic data only.

Evidence comes from the records the work creates (no checkboxes); activity and outcomes are reported apart; a stale source
or a missing assignment is a stated condition; permissions are inherited; assignments and procedures are insert-only.
"""
from datetime import date, datetime, timedelta

import pytest

from app.models.enums import UnitStatus
from app.models.shop_readiness import ShopAction
from app.models.standard_work import StandardWorkAssignment
from app.models.user import User
from app.services import standard_work_service as svc
from tests.test_shop_parts import mkunit

# The independent LSW release (D-APP-63) ships from production's version, where collections, readiness and listings are not
# yet present: those responsibilities are dormant there, and the tests that exercise them run on the development line only.
DEV_LINE = all(k in svc.RESPONSIBILITIES for k in ("collections_followup", "shop_readiness", "ad_verification"))
dev_line = pytest.mark.skipif(not DEV_LINE, reason="dormant in the independent LSW release: its module is not in this version")
if DEV_LINE:
    from app.services import collections_service as cs
    from tests.test_collections import grant, lst, row
KEY = "shop_readiness" if DEV_LINE else "frazer_exports"          # any responsibility an employee may own
PKEY, PSTEP = ("ad_verification", "Remove now comes first") if DEV_LINE else ("frazer_exports", "Update RTO Records")

HOME = "/standard-work/"


def user(db, name):
    return db.query(User).filter(User.username == name).one()


def assign(client, key, person, backup="", esc="", due="10:00"):
    return client.post(f"{HOME}{key}/assign", follow_redirects=False,
                       data={"person_id": str(person.id), "backup_id": str(backup.id) if backup else "",
                             "escalate_id": str(esc.id) if esc else "", "due_time": due, "reason": "pilot"})


def loc(r):
    return r.headers["location"].replace("+", " ").replace("%20", " ")


# --- assignments and procedures -----------------------------------------------------------------------------------------

def test_assignment_needs_an_administrator_a_different_backup_and_keeps_history(admin_client, employee_client, db, monkeypatch):
    admin, emp = user(db, "testadmin"), user(db, "testemployee")
    assert employee_client.post(f"{HOME}{KEY}/assign", data={"person_id": str(emp.id)},
                                follow_redirects=False).status_code == 403
    assert "backup must be someone else" in loc(assign(admin_client, KEY, emp, backup=emp))
    if DEV_LINE:
        assert "collections access" in loc(assign(admin_client, "collections_followup", emp))     # permission inherited
    assert "saved" in loc(assign(admin_client, KEY, emp, backup=admin, esc=admin))
    assert "saved" in loc(assign(admin_client, KEY, emp, due="09:30"))
    rows = db.query(StandardWorkAssignment).order_by(StandardWorkAssignment.id).all()
    assert [(r.due_time, r.backup_user_id) for r in rows] == [("10:00", admin.id), ("09:30", None)]
    assert svc.assignment(db, KEY).due_time == "09:30"
    assert "Assignment history (2)" in admin_client.get(HOME).text


def test_procedures_ship_a_first_version_revisions_need_a_reason_and_everyone_can_read_and_print(admin_client, employee_client, db,
                                                                                                  _override_db):
    page = employee_client.get(f"{HOME}{PKEY}").text
    assert "How to do it (version 1)" in page and PSTEP in page and "There is nothing to tick" in page
    assert "Revise the procedure" not in page
    assert employee_client.post(f"{HOME}{PKEY}/procedure", data={"body": "x", "reason": "y"},
                                follow_redirects=False).status_code == 403
    assert "Say why" in loc(admin_client.post(f"{HOME}{PKEY}/procedure", data={"body": "Step one"}, follow_redirects=False))
    assert "http" in loc(admin_client.post(f"{HOME}{PKEY}/procedure", follow_redirects=False,
                                           data={"body": "Step one", "reason": "r", "video_url": "javascript:alert(1)"}))
    admin_client.post(f"{HOME}{PKEY}/procedure", follow_redirects=False,
                      data={"body": "Check every ad\nRemove gone cars first", "reason": "Shorter", "video_url": "https://example.test/v"})
    page = employee_client.get(f"{HOME}{PKEY}").text
    assert "How to do it (version 1)" in page                                           # LSW-4: not in force until approved
    from app.models.standard_work import StandardWorkProcedure
    from tests.conftest import _signed_in_client
    pend = db.query(StandardWorkProcedure).one()
    assert "second administrator approves" in loc(admin_client.post(f"{HOME}{PKEY}/procedure/review", follow_redirects=False,
                                                                     data={"proc_id": str(pend.id), "action": "approve"}))
    admin2 = _signed_in_client(_override_db, "testadmin2", "admin")
    assert "waiting for a second administrator" in admin2.get(f"{HOME}{PKEY}").text
    assert "Approved" in loc(admin2.post(f"{HOME}{PKEY}/procedure/review", follow_redirects=False,
                                         data={"proc_id": str(pend.id), "action": "approve"}))
    admin2.__exit__(None, None, None)
    page = employee_client.get(f"{HOME}{PKEY}").text
    assert "How to do it (version 2)" in page and "Watch the video" in page and "Earlier versions (1)" in page
    assert "approved by Testadmin2" in page
    printed = employee_client.get(f"{HOME}{PKEY}/print").text
    assert "Remove gone cars first" in printed and "version 2" in printed and "<nav" not in printed


# --- collections follow-up ----------------------------------------------------------------------------------------------

@dev_line
def test_collections_follow_up_is_done_by_the_attempt_itself_and_reports_outcome_apart(admin_client, db):
    today = svc.local_now().date()
    lst(db, [row("A", "12"), row("B", "20"), row("C", "30")], today)
    me = user(db, "testadmin")
    cs.record_plan(db, me, "A", "2026-06-01", me.id, "Call", today.isoformat(), today=today)
    cs.record_plan(db, me, "B", "2026-06-01", me.id, "Call", (today + timedelta(days=3)).isoformat(), today=today)
    db.commit()
    morning = datetime.combine(today, datetime.min.time()).replace(hour=9)
    ev = svc.evaluate(db, "collections_followup", me, morning)
    assert [i.label.split(":")[0] for i in ev.items] == ["Stock A", "1 past-due account with no owner"]   # B not due; C unowned
    assert ev.items[0].done is False and ev.items[0].evidence == "next action due " + today.isoformat()   # planned, not worked
    cs.record_attempt(db, me, "A", "2026-06-01", "call", "no_answer")
    db.commit()
    ev = svc.evaluate(db, "collections_followup", me, morning)
    a = ev.items[0]
    assert a.done and a.evidence == "attempt recorded today"
    assert "No promise of yours is judged" in ev.outcome                                   # outcome is not the attempt
    evening = morning.replace(hour=18)
    assert svc.evaluate(db, "collections_followup", me, evening).state == "overdue"         # the unowned account is still open


@dev_line
def test_a_stale_frazer_list_is_a_blocker_never_a_pass_and_no_access_is_stated(admin_client, employee_client, db):
    from app.services import performing_service as perf
    me = user(db, "testadmin")
    d = perf.add_definition(db, me, "Provisional", "10", "7", "")
    perf.put_in_use(db, me, d.id)
    db.commit()
    stale_day = svc.local_now().date() - timedelta(days=10)
    lst(db, [row("A", "12")], stale_day)
    ev = svc.evaluate(db, "collections_followup", me)
    assert any("10 days old" in t for t, _ in ev.blockers)
    assert svc.evaluate(db, "collections_followup", user(db, "testemployee")).state == "no_access"


# --- shop readiness ----------------------------------------------------------------------------------------------------

@dev_line
def test_shop_readiness_is_done_by_in_date_next_actions_and_names_parts_as_blockers(employee_client, admin_client, db):
    from tests.test_shop_parts import order
    from tests.test_shop_readiness import act, mark
    u1 = mkunit(db, 1, status=UnitStatus.waiting_parts)
    u2 = mkunit(db, 2, status=UnitStatus.in_repair)
    mark(employee_client, u1)
    mark(employee_client, u2)
    act(employee_client, u1)                                                        # in date
    order(employee_client, u1, quantity="1")
    ev = svc.evaluate(db, "shop_readiness", user(db, "testemployee"))
    assert [i.done for i in ev.items] == [True, False]                              # u2 has no next action
    assert any("outstanding" in t for t, _ in ev.blockers)
    assert "reached Frontline ready in the last 7 days" in ev.outcome
    act(employee_client, u2, due=(svc.local_now().date() - timedelta(days=1)).isoformat())   # overdue (Central yesterday)
    ev = svc.evaluate(db, "shop_readiness", user(db, "testemployee"))
    assert [i.done for i in ev.items] == [True, False] and "(overdue)" in ev.items[1].evidence
    a = db.query(ShopAction).filter(ShopAction.unit_id == u2.id).one()
    employee_client.post(f"/shop/readiness/actions/{a.id}/handoff", follow_redirects=False,
                         data={"new_owner": "Relief", "reason": "out", "expected_owner": "Trevor"})
    db.expire_all()
    assert "Relief" in svc.evaluate(db, "shop_readiness", user(db, "testemployee")).items[1].label    # hand-off is visible


# --- advertisement verification -----------------------------------------------------------------------------------------

@dev_line
def test_ads_are_done_by_checking_and_a_gone_car_must_come_down(employee_client, db):
    from tests.test_listings import add, listing
    ready = mkunit(db, 1, status=UnitStatus.frontline_ready)
    add(employee_client, ready)
    ev = svc.evaluate(db, "ad_verification", user(db, "testemployee"))
    assert [(i.done, i.evidence) for i in ev.items] == [(False, "never checked")]
    l = listing(db)
    employee_client.post(f"/shop/listings/{l.id}/verified", follow_redirects=False)
    db.expire_all()
    ev = svc.evaluate(db, "ad_verification", user(db, "testemployee"))
    assert ev.state == "done" and ev.items[0].evidence == "checked 0 days ago"
    ready.status = UnitStatus.leased_rto_active
    db.commit()
    ev = svc.evaluate(db, "ad_verification", user(db, "testemployee"))
    assert ev.items[0].label.startswith("Take down") and not ev.items[0].done
    assert "1 ad still up for a car that has gone" in ev.outcome


# --- the home screen ----------------------------------------------------------------------------------------------------

@dev_line
def test_my_actions_answers_the_five_questions_for_the_owner_and_shows_cover_to_the_backup(admin_client, employee_client, db):
    from tests.test_shop_readiness import mark
    admin, emp = user(db, "testadmin"), user(db, "testemployee")
    u = mkunit(db, 1, status=UnitStatus.in_repair)
    mark(employee_client, u)
    assign(admin_client, "shop_readiness", emp, backup=admin, esc=admin, due="00:00")   # already past due today
    page = employee_client.get("/my-actions/").text
    card = page[page.index('id="sw-card-shop_readiness"'):]
    assert "Not yet accepted" in card and "Business exception" in card and ">Overdue<" not in card   # LSW-3: not accepted
    employee_client.post("/my-responsibilities/respond/shop_readiness", data={"response": "accepted"}, follow_redirects=False)
    page = employee_client.get("/my-actions/").text
    card = page[page.index('id="sw-card-shop_readiness"'):]
    assert "My standard work" in page and ">Overdue<" in card                           # accepted: what is overdue
    assert "give it a next action" in card                                              # what to do today, linked
    assert "How to do this" in card and "/standard-work/shop_readiness" in card         # how
    assert "If you can't: tell Test Admin" in card or "If you can't: tell" in card       # who to tell
    assert "Collections follow-up" not in page                                          # no collections access
    admin_page = admin_client.get("/my-actions/").text
    assert "Backing up" in admin_page and "Not assigned: Collections follow-up, Advertisement verification and removal" in admin_page
