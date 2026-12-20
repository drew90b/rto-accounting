"""
CQ-013 (Codex, rc.6): a Monday cash count must never cover a missed Saturday once Saturdays are operating days (D-APP-74).

One rule decides how far back a count reaches: standard_work_service.cash_count_start(). It carries only CLOSED days (the
saved business operating days and the holiday calendar), never a missed operating day, never before the 1st of the month,
and never uses a person's own days off. Both management views (the board's missed list and the Monthly Review's
"Not covered") must keep every missed operating date. Synthetic data only.
"""
from datetime import date, datetime

import pytest

from app.models.monthly_review import ReviewSourceRecord
from app.models.user import User
from app.services import lsw_service as ls
from app.services import monthly_review_service as mr
from app.services import standard_work_service as svc

pytestmark = pytest.mark.skipif("cash_count" not in svc.RESPONSIBILITIES, reason="the Monthly Review is not in this release")

MON_SAT, MON_FRI = ["0", "1", "2", "3", "4", "5"], ["0", "1", "2", "3", "4"]


def user(db, name):
    return db.query(User).filter(User.username == name).one()


def at(y, m, d, h=17, mi=45):
    return datetime(y, m, d, h, mi)


def days(admin_client, ds, who=None, note="Saturdays are business days (D-APP-74)"):
    data = {"days": ds, "note": note}
    if who is not None:
        data["user_id"] = str(who.id)
    r = admin_client.post("/standard-work/schedule", data=data, follow_redirects=False)
    assert r.status_code == 303 and "error" not in r.headers["location"]


def assign(admin_client, person, backup):
    r = admin_client.post("/standard-work/cash_count/assign", follow_redirects=False,
                          data={"person_id": str(person.id), "backup_id": str(backup.id), "escalate_id": "", "due_time": "17:30",
                                "reason": "pilot"})
    assert r.status_code == 303


def rows(db):
    return [(r.coverage_start, r.coverage_end) for r in db.query(ReviewSourceRecord).filter_by(source_key="cash_count")
            .order_by(ReviewSourceRecord.id)]


def review_gaps(db, month, today):
    """The Monthly Review's own 'Not covered' text for the cash count row."""
    found = []

    def walk(x):
        if isinstance(x, dict):
            if x.get("key") == "cash_count" and "outstanding" in x:
                found.append(x)
            for v in x.values():
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
    walk(mr.build_review(db, month, today))
    assert found, "no cash_count row in the Monthly Review"
    return found[0]["outstanding"]


def board_missed(db, who, now):
    ev = svc.evaluate(db, "cash_count", who, now)
    return " ".join(b[0] for b in ev.blockers)


# --- the rule itself: every weekday, Saturdays open or closed, holidays, month starts ------------------------------------

@pytest.mark.parametrize("ops,today,want", [
    # Saturdays open: Monday reaches back over Sunday only, never over Saturday
    ("012345", date(2027, 1, 4), date(2027, 1, 3)),
    ("012345", date(2027, 1, 11), date(2027, 1, 10)),
    ("012345", date(2027, 1, 18), date(2027, 1, 17)),
    ("012345", date(2027, 1, 25), date(2027, 1, 24)),
    ("012345", date(2027, 1, 9), date(2027, 1, 9)),      # Saturday itself: Friday was open
    ("012345", date(2027, 1, 5), date(2027, 1, 5)),      # Tuesday
    # Saturdays closed: Monday reaches back over the weekend (unchanged behaviour)
    ("01234", date(2027, 1, 11), date(2027, 1, 9)),
    ("01234", date(2027, 1, 4), date(2027, 1, 1)),       # New Year's Day and the weekend, bounded by the 1st
    # First count of a month never reaches into the previous month
    ("012345", date(2027, 2, 1), date(2027, 2, 1)),
    ("012345", date(2027, 3, 1), date(2027, 3, 1)),
    ("012345", date(2027, 1, 2), date(2027, 1, 1)),      # Sat 2 Jan: only the 1 Jan holiday is carried
    # A holiday Monday: Tuesday reaches back over Monday and Sunday, never over the Saturday
    ("012345", date(2027, 6, 1), date(2027, 6, 1)),      # month boundary wins (Memorial Day is 31 May)
    ("012345", date(2027, 9, 7), date(2027, 9, 5)),      # Labor Day Mon 6 Sep: Sun 5 and Mon 6 carried, Sat 4 not
    ("01234", date(2027, 9, 7), date(2027, 9, 4)),       # Saturdays closed: Sat 4 carried as well
])
def test_cash_count_start_carries_only_closed_days(ops, today, want, monkeypatch):
    monkeypatch.setitem(ls._SCHED, "business", ops)
    monkeypatch.setitem(ls._SCHED, "people", {})
    assert svc.cash_count_start(today) == want


def test_a_personal_day_off_never_closes_a_trading_day(admin_client, employee_client, db):
    admin, emp = user(db, "testadmin"), user(db, "testemployee")
    days(admin_client, MON_SAT)
    days(admin_client, MON_FRI, who=emp, note="Works Monday to Friday")
    days(admin_client, MON_FRI, who=admin, note="Works Monday to Friday")
    assign(admin_client, emp, admin)
    rec = svc.record_cash_count(db, emp, at(2027, 1, 11))
    assert (rec.coverage_start, rec.coverage_end) == (date(2027, 1, 10), date(2027, 1, 11))   # Saturday 9 Jan not covered
    assert "Jan 9" in board_missed(db, emp, at(2027, 1, 11, 18))


# --- Codex's reproduction: Saturday/Monday pairs, through the service and through the form -------------------------------

@pytest.mark.parametrize("sat,mon", [((2027, 1, 2), (2027, 1, 4)), ((2027, 1, 9), (2027, 1, 11)),
                                     ((2027, 1, 16), (2027, 1, 18)), ((2027, 1, 23), (2027, 1, 25))])
@pytest.mark.parametrize("path", ["service", "form"])
def test_cq013_monday_count_never_covers_a_missed_saturday(sat, mon, path, admin_client, employee_client, db, monkeypatch):
    admin, emp = user(db, "testadmin"), user(db, "testemployee")
    days(admin_client, MON_SAT)
    assign(admin_client, admin, emp)
    # every operating day before Saturday is counted, so the Saturday is the only gap
    d = date(2027, 1, 1)
    while d < date(*sat):
        if ls.operating_day(d):
            svc.record_cash_count(db, admin, at(d.year, d.month, d.day))
        d = date.fromordinal(d.toordinal() + 1)
    ls._SCHED["business"] = "01234"            # a worker that never loaded the saved days must still use them
    if path == "service":
        svc.record_cash_count(db, emp, at(*mon))
    else:
        monkeypatch.setattr(svc, "local_now", lambda: at(*mon))
        r = employee_client.post("/standard-work/cash_count/done", follow_redirects=False)
        assert r.status_code == 303 and "msg=" in r.headers["location"]
    s, e = rows(db)[-1]
    assert e == date(*mon) and s > date(*sat), (s, e)
    sat_d = date(*sat)
    assert f"{sat_d:%b} {sat_d.day}" in board_missed(db, admin, at(*mon, h=18, mi=0))
    gaps = review_gaps(db, date(2027, 1, 1), date(*mon))
    assert f"{sat_d:%b} {sat_d.day}" in gaps, gaps


def test_completed_saturday_then_monday_leaves_no_gap(admin_client, employee_client, db):
    admin, emp = user(db, "testadmin"), user(db, "testemployee")
    days(admin_client, MON_SAT)
    assign(admin_client, admin, emp)
    assert rows(db) == []
    svc.record_cash_count(db, admin, at(2027, 1, 2))                  # Sat 2 Jan, carries the 1 Jan holiday
    svc.record_cash_count(db, emp, at(2027, 1, 4))                    # the backup records Monday
    assert rows(db) == [(date(2027, 1, 1), date(2027, 1, 2)), (date(2027, 1, 3), date(2027, 1, 4))]
    assert "No count recorded" not in board_missed(db, admin, at(2027, 1, 4, 18, 0))
    assert review_gaps(db, date(2027, 1, 1), date(2027, 1, 4)) == "Not covered: Jan 5 to Jan 31"


def test_saturdays_closed_keeps_weekend_carry(admin_client, employee_client, db):
    admin, emp = user(db, "testadmin"), user(db, "testemployee")
    assign(admin_client, admin, emp)
    with pytest.raises(svc.StandardWorkError, match="not an operating day"):
        svc.record_cash_count(db, admin, at(2027, 1, 9))
    svc.record_cash_count(db, admin, at(2027, 1, 8))
    rec = svc.record_cash_count(db, admin, at(2027, 1, 11))
    assert (rec.coverage_start, rec.coverage_end) == (date(2027, 1, 9), date(2027, 1, 11))


def test_holiday_monday_with_saturdays_open(admin_client, employee_client, db):
    admin, emp = user(db, "testadmin"), user(db, "testemployee")
    days(admin_client, MON_SAT)
    assign(admin_client, admin, emp)
    with pytest.raises(svc.StandardWorkError, match="not an operating day"):
        svc.record_cash_count(db, admin, at(2027, 9, 6))               # Labor Day
    rec = svc.record_cash_count(db, admin, at(2027, 9, 7))
    assert (rec.coverage_start, rec.coverage_end) == (date(2027, 9, 5), date(2027, 9, 7))   # Sat 4 Sep stays a gap
    assert "Sep 4" in review_gaps(db, date(2027, 9, 1), date(2027, 9, 7))
