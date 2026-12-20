"""
CQ-015 (Codex, rc.7) and SAT-01: the month-end capture window follows the business's OPERATING days (D-APP-74).

One rule, standard_work_service._month_end_window(): the window opens at MONTH_END_AFTER on the month's last operating day
and closes when trading resumes (the start of the next operating day). Exports taken after trading resumed hold the next
period's activity: they never satisfy the month, however late the accounting calendar keeps the check open, and they say
why (manual review). The check stays visible on the next accounting workday (Monday's review). Synthetic data only.
"""
from datetime import date, datetime

import pytest
from sqlalchemy import event

from app.models.frazer_intake import FrazerUpload
from app.services import lsw_service as ls
from app.services import monthly_review_service as mr
from app.services import standard_work_service as svc
from tests.test_finance_routines import KINDS, at, export, helper_run, user

pytestmark = pytest.mark.skipif("cash_count" not in svc.RESPONSIBILITIES, reason="the Monthly Review is not in this release")

MON_SAT, MON_FRI = "012345", "01234"


def W(d, nxt, h=15):
    return (d, datetime(d.year, d.month, d.day, h, 0), datetime(nxt.year, nxt.month, nxt.day))


# --- the rule: every month-end shape, Saturdays open or closed ------------------------------------------------------------

@pytest.mark.parametrize("ops,today,want", [
    # December 2026 (Thu 31; Fri 1 Jan holiday). Saturdays open: trading resumes Sat 2 Jan
    (MON_SAT, date(2026, 12, 31), W(date(2026, 12, 31), date(2027, 1, 2))),
    (MON_SAT, date(2027, 1, 2), W(date(2026, 12, 31), date(2027, 1, 2))),
    (MON_SAT, date(2027, 1, 4), W(date(2026, 12, 31), date(2027, 1, 2))),     # still shown on Monday's review
    (MON_SAT, date(2027, 1, 5), None),
    # Saturdays closed: unchanged, the window runs to Monday 4 Jan
    (MON_FRI, date(2026, 12, 31), W(date(2026, 12, 31), date(2027, 1, 4))),
    (MON_FRI, date(2027, 1, 4), W(date(2026, 12, 31), date(2027, 1, 4))),
    # January 2027: last trading day Sat 30 (SAT-01), Fri 29 with Saturdays closed
    (MON_SAT, date(2027, 1, 29), None),
    (MON_SAT, date(2027, 1, 30), W(date(2027, 1, 30), date(2027, 2, 1))),
    (MON_SAT, date(2027, 1, 31), W(date(2027, 1, 30), date(2027, 2, 1))),
    (MON_SAT, date(2027, 2, 1), W(date(2027, 1, 30), date(2027, 2, 1))),
    (MON_SAT, date(2027, 2, 2), None),
    (MON_FRI, date(2027, 1, 29), W(date(2027, 1, 29), date(2027, 2, 1))),
    # February 2027 ends on Sunday: Sat 27 Feb
    (MON_SAT, date(2027, 2, 27), W(date(2027, 2, 27), date(2027, 3, 1))),
    (MON_FRI, date(2027, 2, 26), W(date(2027, 2, 26), date(2027, 3, 1))),
    # May 2027 ends on Memorial Day (Mon 31): last trading day Sat 29 (or Fri 28); trading resumes Tue 1 Jun
    (MON_SAT, date(2027, 5, 29), W(date(2027, 5, 29), date(2027, 6, 1))),
    (MON_FRI, date(2027, 5, 28), W(date(2027, 5, 28), date(2027, 6, 1))),
    # March 2027 ends on a Wednesday: the same either way, closing on Thursday
    (MON_SAT, date(2027, 3, 31), W(date(2027, 3, 31), date(2027, 4, 1))),
    (MON_FRI, date(2027, 3, 31), W(date(2027, 3, 31), date(2027, 4, 1))),
])
def test_window_follows_operating_days(ops, today, want, monkeypatch):
    monkeypatch.setitem(ls._SCHED, "business", ops)
    monkeypatch.setitem(ls._SCHED, "people", {})
    assert svc._month_end_window(today) == want


def test_a_personal_schedule_never_moves_the_month_end(monkeypatch):
    monkeypatch.setitem(ls._SCHED, "business", MON_SAT)
    monkeypatch.setitem(ls._SCHED, "people", {1: MON_FRI})
    assert svc._month_end_window(date(2027, 1, 30))[0] == date(2027, 1, 30)


# --- Codex's reproduction (crossyear7, yearpartial7), through the administrator upload route ------------------------------

def _saturdays(admin_client):
    r = admin_client.post("/standard-work/schedule", data={"days": list(MON_SAT), "note": "Saturday trading approved"},
                          follow_redirects=False)
    assert r.status_code == 303 and "error=" not in r.headers["location"]


def _uploads(admin_client, db, days):
    from tests.test_frazer_intake import customers_csv, payments_csv, upload_ok, vehicles_csv
    for fn, (day, hm, rec) in zip((vehicles_csv, customers_csv, payments_csv), days):
        def clock(mapper, conn, row, rec=rec):
            row.uploaded_at = rec
        event.listen(FrazerUpload, "before_insert", clock)
        try:
            pk = upload_ok(admin_client, fn(), export_date=day.isoformat(), actual_cutoff=f"{day.isoformat()} {hm} Central")
        finally:
            event.remove(FrazerUpload, "before_insert", clock)
        assert db.get(FrazerUpload, pk).status == "parsed"


def _counted(db, a, month, day):
    mr.add_attestation(db, a, month, source_key="cash_count", coverage_start=day.isoformat(), coverage_end=day.isoformat(),
                       where_kept="Signed sheet")
    db.commit()


DEC31 = (date(2026, 12, 31), "17:30", datetime(2026, 12, 31, 23, 40))
JAN2 = (date(2027, 1, 2), "17:30", datetime(2027, 1, 2, 23, 40))
JAN2_EARLY = (date(2027, 1, 2), "06:30", datetime(2027, 1, 2, 12, 40))


@pytest.mark.parametrize("days,done", [
    ((DEC31, DEC31, DEC31), True),                    # the valid year-end capture
    ((JAN2, JAN2, JAN2), False),                      # all three taken after trading resumed
    ((JAN2, DEC31, DEC31), False),                    # one substitution at a time
    ((DEC31, JAN2, DEC31), False),
    ((DEC31, DEC31, JAN2), False),
    ((JAN2_EARLY, JAN2_EARLY, JAN2_EARLY), False),   # Saturday before opening: not proven, a person reviews it
])
def test_cq015_exports_after_trading_resumed_never_satisfy_december(days, done, admin_client, db):
    a = user(db, "testadmin")
    _saturdays(admin_client)
    _uploads(admin_client, db, days)
    _counted(db, a, date(2026, 12, 1), date(2026, 12, 31))
    ev = svc.evaluate(db, "month_end_capture", a, datetime(2027, 1, 4, 9))
    assert (ev.state == "done") is done, [(i.label, i.done, i.evidence) for i in ev.items]
    for i, d in zip(ev.items, days):
        if d[0] == date(2027, 1, 2):
            assert not i.done and "after trading resumed on Sat Jan 2" in i.evidence and "manual review" in i.evidence


def test_cq015_helper_file_written_after_trading_resumed_is_not_evidence(admin_client, db):
    a = user(db, "testadmin")
    _saturdays(admin_client)
    helper_run(db, {"vehicles": datetime(2027, 1, 2, 23, 30),               # 5:30 PM Central, Sat 2 Jan
                    "customer_balances": datetime(2027, 1, 1, 0, 20),       # 6:20 PM Central, Thu 31 Dec
                    "payments": datetime(2027, 1, 2, 23, 30)}, outcome="duplicate")
    for r in db.query(__import__("app.models.frazer_helper", fromlist=["FrazerHelperRun"]).FrazerHelperRun):
        r.results_json = {k: {**v, "received_at": "2027-01-02T23:45:00"} for k, v in r.results_json.items()}
    db.flush()
    _counted(db, a, date(2026, 12, 1), date(2026, 12, 31))
    items = svc.evaluate(db, "month_end_capture", a, datetime(2027, 1, 4, 9)).items
    assert [i.done for i in items] == [False, True, False, True]
    assert "after trading resumed" in items[0].evidence and "after trading resumed" in items[2].evidence


def test_sat01_january_capture_is_after_saturday_closing(admin_client, db):
    a = user(db, "testadmin")
    _saturdays(admin_client)
    for kind in KINDS:                                                        # a Friday capture, 4:30 PM Central
        export(db, kind, datetime(2027, 1, 29, 22, 45), cutoff="2027-01-29 16:30", export_date=date(2027, 1, 29))
    _counted(db, a, date(2027, 1, 1), date(2027, 1, 30))
    ev = svc.evaluate(db, "month_end_capture", a, at(2027, 1, 30, 18))
    assert "Sat Jan 30" in ev.items[0].label and ev.state != "done"
    for kind in KINDS:                                                        # after Saturday's close
        export(db, kind, datetime(2027, 1, 30, 23, 40), cutoff="2027-01-30 17:30", export_date=date(2027, 1, 30))
    assert svc.evaluate(db, "month_end_capture", a, at(2027, 1, 30, 18)).state == "done"


def test_a_worker_that_never_loaded_the_saved_days_still_uses_them(admin_client, db):
    a = user(db, "testadmin")
    _saturdays(admin_client)
    ls._SCHED["business"] = MON_FRI                                           # a cold worker (CQ-013 lesson)
    _uploads(admin_client, db, (JAN2, JAN2, JAN2))
    _counted(db, a, date(2026, 12, 1), date(2026, 12, 31))
    assert svc.evaluate(db, "month_end_capture", a, datetime(2027, 1, 4, 9)).state != "done"
