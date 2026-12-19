"""
LSW-1 (D-APP-61): My Day, the management exception board, and three responsibilities checked from records production
already has (Frazer exports current, purchase review, Monthly Review questions). Synthetic data only.

Evidence before checkboxes; activity apart from outcome; permissions inherited (administrator-only sources need an
administrator; a person sees only their own questions); the board is read-only and administrator-only.
"""
from datetime import date, datetime, timedelta

from app.models.enums import ReviewStatus
from app.models.monthly_review import ReviewIssueEvent
from app.services import lsw_service as ls
from app.services import standard_work_service as svc
from tests.test_my_actions import assign as assign_issue, today  # noqa: F401  (autouse calendar fixture)
from tests.test_standard_work import DEV_LINE, assign, loc, user
from tests.test_vehicle_recon import mkpurchase

NOW = datetime(2026, 11, 9, 9, 0)            # local (Central), naive


def _ev(db, issue, kind, who, body="", frm=None, to=None):
    db.add(ReviewIssueEvent(issue_pk=issue.id, event_type=kind, body=body, user_id=who.id, from_value=frm, to_value=to,
                            created_at=datetime(2026, 11, 9, 15, 0)))         # 15:00 UTC = 9:00 AM Central, "today"


def test_a_note_alone_never_completes_a_question_progress_needs_the_next_date(admin_client, employee_client, db):
    """D-APP-61 item 8: resolution, documented progress with a valid next-action date, or an approved deferral."""
    from app.models.monthly_review import ReviewIssue
    emp, admin = user(db, "testemployee"), user(db, "testadmin")
    late = assign_issue(admin_client, db, emp, due_date="2026-11-05", title="Where is the October bank statement?")
    due = assign_issue(admin_client, db, emp, due_date="2026-11-09", title="Who signed the Nov 3 deposit slip?")
    soon = assign_issue(admin_client, db, emp, due_date="2026-11-12", title="Is the trailer insured?")
    d = svc.day(db, emp, NOW)                                # LSW-3: not accepted yet, so shown but never overdue
    assert not d["overdue"] and [e.label for e in d["proposed"] if "past due" in e.detail] == [f"{late.issue_id}: {late.title}"]
    svc.assign(db, admin, "review_questions", admin.id, "", "", "17:00")
    db.commit()
    ls.respond(db, emp, "review_questions", "accepted")      # the owner accepts their part of the responsibility
    db.commit()
    d = svc.day(db, emp, NOW)
    assert [e.label for e in d["overdue"]] == [f"{late.issue_id}: {late.title}"]
    assert [e.label for e in d["due"]] == [f"{due.issue_id}: {due.title}"]
    assert [e.label for e in d["later"]] == [f"{soon.issue_id}: {soon.title}"]     # a valid future date: nothing needed today
    assert d["done"] == []
    # a note alone: still overdue, and it says what would complete it
    _ev(db, late, "note", emp, "Asked the bank")
    db.commit()
    d = svc.day(db, emp, NOW)
    assert [e.label for e in d["done"]] == [] and [e.label for e in d["overdue"]] == [f"{late.issue_id}: {late.title}"]
    assert "resolve it or set the next date" in d["overdue"][0].detail
    # the note plus a new next-action date: documented progress
    db.get(ReviewIssue, late.id).due_date = date(2026, 11, 13)
    _ev(db, late, "due_date", emp, frm="2026-11-05", to="2026-11-13")
    # a date moved without any note: still open
    db.get(ReviewIssue, due.id).due_date = date(2026, 11, 16)
    _ev(db, due, "due_date", emp, frm="2026-11-09", to="2026-11-16")
    db.commit()
    d = svc.day(db, emp, NOW)
    assert [(e.label, e.detail) for e in d["done"]] == [(f"{late.issue_id}: {late.title}", "progress noted; next action Nov 13")]
    assert [e.label for e in d["due"]] == [f"{due.issue_id}: {due.title}"] and "without a note" in d["due"][0].detail
    # an administrator moving the date is an approved deferral, even without the owner's note
    db.get(ReviewIssue, soon.id).due_date = date(2026, 11, 9)
    db.commit()
    db.get(ReviewIssue, soon.id).due_date = date(2026, 11, 20)
    _ev(db, soon, "due_date", admin, frm="2026-11-09", to="2026-11-20")
    db.commit()
    assert f"{soon.issue_id}: {soon.title}" in [e.label for e in svc.day(db, emp, NOW)["done"]]


def test_my_day_page_is_hers_alone_and_links_straight_to_the_work(admin_client, employee_client, db):
    emp = user(db, "testemployee")
    i = assign_issue(admin_client, db, emp, due_date="2026-11-05")
    page = employee_client.get("/my-day/").text
    assert "My Day" in page and i.issue_id in page and f'href="/my-actions/{i.issue_id}"' in page
    assert "Management board" not in page and "/standard-work/board" not in page
    admin_page = admin_client.get("/my-day/").text
    assert i.issue_id not in admin_page                                     # not the administrator's question
    assert "Management board" in admin_page and "Purchase review" in admin_page   # unassigned responsibilities named
    assert 'href="/my-day/"' in page and 'href="/my-day/"' in admin_page    # in both menus


def test_purchase_review_needs_an_administrator_but_the_frazer_helper_does_not(admin_client, employee_client, db):
    emp = user(db, "testemployee")
    for key in ("purchase_review", "feedback_response"):
        assert svc.evaluate(db, key, emp, NOW).state == "no_access"
        assert "must be an administrator" in loc(assign(admin_client, key, emp))
    # the office runs the helper on the office PC: an employee can own it; their links go to the procedure, not the admin page
    ev = svc.evaluate(db, "frazer_exports", emp, NOW)
    assert ev.state != "no_access" and {i.url for i in ev.items} == {"/standard-work/frazer_exports"}
    assert "must be an administrator" not in loc(assign(admin_client, "frazer_exports", emp))
    assert employee_client.get("/standard-work/board", follow_redirects=False).status_code == 403


def test_frazer_exports_without_any_upload_are_open_items_never_done(admin_client, db):
    ev = svc.evaluate(db, "frazer_exports", user(db, "testadmin"), NOW)
    assert [i.done for i in ev.items] == [False, False, False]
    assert all("no export received" in i.label for i in ev.items)
    assert "3 of 3 Frazer lists stale" in ev.outcome
    assert ev.state == "in_progress"                                        # 9:00 AM exactly: not yet past the due time
    assert svc.evaluate(db, "frazer_exports", user(db, "testadmin"), NOW.replace(hour=10)).state == "overdue"


def test_purchase_review_counts_only_records_and_reports_the_backlog_apart(admin_client, db):
    admin = user(db, "testadmin")
    now = NOW.replace(hour=10)                                              # Monday 9 Nov, 10:00 AM Central = 16:00 UTC
    old = mkpurchase(db, "S1", ref="P-OLD")
    new = mkpurchase(db, "S2", ref="P-NEW")
    done = mkpurchase(db, "S3", ref="P-DONE")
    old.created_at = datetime(2026, 11, 4, 16, 0)                           # Wednesday: Thu, Fri, Mon = 3 workdays
    new.created_at = datetime(2026, 11, 6, 16, 0)                           # Friday: 1 workday (the weekend does not count)
    done.created_at = datetime(2026, 10, 30, 16, 0)
    done.review_status, done.reviewed_at = ReviewStatus.reviewed, datetime(2026, 11, 9, 15, 0)
    db.commit()
    ev = svc.evaluate(db, "purchase_review", admin, now)
    assert [(i.label.split(" ")[0], i.done) for i in ev.items] == [("P-OLD", False), ("P-DONE", True)]   # P-NEW is within 2 days
    assert ev.items[0].late and ev.items[0].url == f"/purchases/{old.id}/edit"
    assert ev.state == "overdue"                                            # 10:00, before the 4 PM due time: late items decide
    assert ev.outcome.startswith("2 purchases waiting for review")


def test_board_shows_every_responsibility_and_each_question_owner_exceptions_first(admin_client, employee_client, db):
    emp = user(db, "testemployee")
    assign_issue(admin_client, db, emp, due_date="2026-11-05")
    page = admin_client.get("/standard-work/board").text
    dev = ("Collections follow-up", "Vehicle preparation and shop readiness", "Advertisement verification and removal")
    for title in (dev if DEV_LINE else ()) + ("Frazer exports current", "Purchase review", "Monthly Review questions"):
        assert title in page, title
    assert f'id="board-review_questions-{emp.id}"' in page and "Owner: " in page
    b = svc.board(db, user(db, "testadmin"))
    states = [svc.ORDER[x.ev.state] for x in b["rows"]]
    assert states == sorted(states)
    finance = sum(k in svc.RESPONSIBILITIES for k in ("cash_count", "weekly_money_check", "month_end_capture"))   # D-APP-70
    assert finance in (0, 3)
    assert b["unassigned"] == (6 if DEV_LINE else 3) + finance          # five + answering suggestions (LSW-2); release: three dormant
    if not DEV_LINE:                                                               # dormant ones are not shown at all
        assert "Collections follow-up" not in page and "Advertisement verification" not in page
    assert 'id="board-review_questions-unowned"' not in page                       # every open question has an owner
    assert 'method="post"' not in page.split('id="board-tiles"', 1)[1]            # read-only: no forms on the board


def test_questions_without_an_owner_are_an_exception_on_the_board(admin_client, db, open_every_day):
    from app.models.monthly_review import ReviewIssue
    admin = user(db, "testadmin")
    i = assign_issue(admin_client, db, admin, due_date="2026-11-05")
    db.get(ReviewIssue, i.id).owner_user_id = None
    db.commit()
    rows = [x for x in svc.board(db, admin)["rows"] if x.r.key == "review_questions"]
    assert len(rows) == 1 and rows[0].who is None and rows[0].ev.state == "overdue"
    assert rows[0].ev.items[0].label == "1 open question with no owner (1 past due)"
    assert 'id="board-review_questions-unowned"' in admin_client.get("/standard-work/board").text
