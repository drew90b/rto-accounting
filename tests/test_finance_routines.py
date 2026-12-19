"""
January finance routines in the standard-work pilot (D-APP-67, D-APP-70). Synthetic data only.

cash_count, weekly_money_check and month_end_capture read records the app already keeps (Monthly Review source records and
the Frazer exports): no new tables, nothing ticked. A missed count stays a gap; it is never recorded later as counted.
"""
from datetime import date, datetime

import pytest

from app.models.frazer_intake import FrazerUpload
from app.models.monthly_review import ReviewSourceRecord
from app.models.user import User
from app.services import monthly_review_service as mr
from app.services import standard_work_service as svc

pytestmark = pytest.mark.skipif("cash_count" not in svc.RESPONSIBILITIES, reason="the Monthly Review is not in this release")


def user(db, name):
    return db.query(User).filter(User.username == name).one()


def at(y, m, d, h=18, mi=0):
    return datetime(y, m, d, h, mi)


def assign_count(admin_client, db, person, backup):
    r = admin_client.post("/standard-work/cash_count/assign", follow_redirects=False,
                          data={"person_id": str(person.id), "backup_id": str(backup.id), "escalate_id": "", "due_time": "17:30",
                                "reason": "pilot"})
    assert r.status_code == 303


def export(db, kind, uploaded_utc):
    up = FrazerUpload(export_type=kind, parser_version="t", original_filename=f"{kind}.csv", stored_path="/dev/null", size_bytes=1,
                      sha256="z" * 64, status="parsed", row_count=1, uploaded_by_user_id=db.query(User).first().id,
                      uploaded_at=uploaded_utc)
    db.add(up)
    db.flush()


# --- cash_count -----------------------------------------------------------------------------------------------------------

def test_cash_count_nothing_due_before_the_opening_date_or_on_a_closed_day(db):
    assert svc.evaluate(db, "cash_count", None, at(2026, 12, 30)).state == "nothing_due"
    assert svc.evaluate(db, "cash_count", None, at(2027, 1, 1)).state == "nothing_due"      # New Year's Day
    assert svc.evaluate(db, "cash_count", None, at(2027, 1, 2)).state == "nothing_due"      # Saturday (closed, provisional)


def test_cash_count_one_tap_by_the_assigned_people_only_and_a_missed_day_stays_a_gap(admin_client, employee_client, db):
    admin, emp = user(db, "testadmin"), user(db, "testemployee")
    assign_count(admin_client, db, admin, emp)
    ev = svc.evaluate(db, "cash_count", emp, at(2027, 1, 4, 18))
    assert ev.state == "overdue" and not ev.items[0].done
    rec = svc.record_cash_count(db, emp, at(2027, 1, 4, 17, 45))       # the backup (an employee) records it
    assert (rec.coverage_start, rec.coverage_end, rec.month) == (date(2027, 1, 1), date(2027, 1, 4), date(2027, 1, 1))
    assert rec.where_kept == svc.CASH_COUNT_KEPT and rec.user_id == emp.id
    assert svc.evaluate(db, "cash_count", emp, at(2027, 1, 4, 18)).state == "done"
    with pytest.raises(svc.StandardWorkError, match="already recorded"):
        svc.record_cash_count(db, admin, at(2027, 1, 4, 19))
    # Tuesday is missed; Wednesday's tap covers Wednesday only, so Tuesday stays a gap
    rec = svc.record_cash_count(db, admin, at(2027, 1, 6, 17, 40))
    assert (rec.coverage_start, rec.coverage_end) == (date(2027, 1, 6), date(2027, 1, 6))
    ev = svc.evaluate(db, "cash_count", admin, at(2027, 1, 6, 18))
    assert ev.state == "done" and any("Jan 5" in b[0] for b in ev.blockers)
    # The Monthly Review sees the same gap: partial coverage, never "received" for the whole month
    assert db.query(ReviewSourceRecord).filter_by(source_key="cash_count").count() == 2
    with pytest.raises(svc.StandardWorkError, match="not an operating day"):
        svc.record_cash_count(db, admin, at(2027, 1, 9, 12))


def test_cash_count_refuses_someone_not_assigned(employee_client, db):
    emp = user(db, "testemployee")
    with pytest.raises(svc.StandardWorkError, match="assigned"):
        svc.record_cash_count(db, emp, at(2027, 1, 4))


def test_cash_count_button_route(admin_client, employee_client, db, monkeypatch):
    admin, emp = user(db, "testadmin"), user(db, "testemployee")
    monkeypatch.setattr(svc, "local_now", lambda: at(2027, 1, 4, 17, 50))
    r = employee_client.post("/standard-work/cash_count/done", follow_redirects=False)
    assert r.status_code == 303 and "error=" in r.headers["location"]          # not assigned yet
    assign_count(admin_client, db, admin, emp)
    page = employee_client.get("/standard-work/cash_count").text
    assert "Count done and sheet filed" in page
    r = employee_client.post("/standard-work/cash_count/done", follow_redirects=False)
    assert r.status_code == 303 and "msg=" in r.headers["location"]
    assert db.query(ReviewSourceRecord).filter_by(source_key="cash_count").count() == 1


# --- weekly_money_check ---------------------------------------------------------------------------------------------------

def test_weekly_money_check_first_due_11_january_and_reads_statement_coverage(admin_client, employee_client, db):
    admin, emp = user(db, "testadmin"), user(db, "testemployee")
    assert svc.evaluate(db, "weekly_money_check", emp, at(2027, 1, 11, 13)).state == "no_access"
    ev = svc.evaluate(db, "weekly_money_check", admin, at(2027, 1, 4, 13))
    assert ev.state == "nothing_due" and "Jan 11" in ev.note
    ev = svc.evaluate(db, "weekly_money_check", admin, at(2027, 1, 11, 13))
    assert ev.state == "overdue" and "Jan 1 to Jan 10" in ev.items[0].label
    mr.add_attestation(db, admin, date(2027, 1, 1), source_key="bank_statement", coverage_start="2027-01-01",
                       coverage_end="2027-01-07", where_kept="evidence folder")
    assert svc.evaluate(db, "weekly_money_check", admin, at(2027, 1, 11, 13)).state == "overdue"     # 8-10 Jan missing
    mr.add_attestation(db, admin, date(2027, 1, 1), source_key="bank_statement", coverage_start="2027-01-08",
                       coverage_end="2027-01-10", where_kept="evidence folder")
    assert svc.evaluate(db, "weekly_money_check", admin, at(2027, 1, 11, 11)).state == "done"
    ev = svc.evaluate(db, "weekly_money_check", admin, at(2027, 1, 18, 10))
    assert ev.state == "in_progress" and "Jan 11 to Jan 17" in ev.items[0].label


# --- month_end_capture ----------------------------------------------------------------------------------------------------

def test_month_end_capture_needs_exports_after_closing_and_the_count_on_wd0(admin_client, db):
    admin = user(db, "testadmin")
    assert svc.evaluate(db, "month_end_capture", admin, at(2027, 1, 20)).state == "nothing_due"
    ev = svc.evaluate(db, "month_end_capture", admin, at(2027, 1, 29, 12))
    assert ev.state == "in_progress" and ev.due_at == datetime(2027, 1, 29, 17, 30) and len(ev.items) == 4
    for kind in ("vehicles", "customer_balances", "payments"):
        export(db, kind, datetime(2027, 1, 29, 16, 0))        # 10:00 local: before closing, does not count
    assert not any(i.done for i in svc.evaluate(db, "month_end_capture", admin, at(2027, 1, 29, 19)).items[:3])
    for kind in ("vehicles", "customer_balances", "payments"):
        export(db, kind, datetime(2027, 1, 29, 23, 40))       # 17:40 local
    svc.record_cash_count(db, admin, at(2027, 1, 29, 17, 35))
    assert svc.evaluate(db, "month_end_capture", admin, at(2027, 1, 29, 19)).state == "done"


def test_month_end_capture_late_on_the_next_workday_then_a_recorded_miss(admin_client, db):
    admin = user(db, "testadmin")
    ev = svc.evaluate(db, "month_end_capture", admin, at(2027, 2, 1, 9))       # Monday after WD0 Fri 29 Jan
    assert ev.state == "overdue" and all(i.late for i in ev.items)
    assert svc.evaluate(db, "month_end_capture", admin, at(2027, 2, 2, 9)).state == "nothing_due"


def test_year_end_capture_is_checked_on_monday_4_january(admin_client, db):
    admin = user(db, "testadmin")
    for kind in ("vehicles", "customer_balances", "payments"):
        export(db, kind, datetime(2027, 1, 1, 0, 30))         # 18:30 local on Thu 31 Dec
    ev = svc.evaluate(db, "month_end_capture", admin, at(2027, 1, 4, 8))
    assert [i.done for i in ev.items] == [True, True, True, False]            # the count was on paper only: no record
    assert "Dec 31" in ev.items[3].label
