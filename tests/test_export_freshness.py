"""
CQ-009 (Codex QA, P1 on rc.4): impossible or invalid cutoffs cleared the month-end capture.

One rule decides when Frazer took an export: standard_work_service.extraction_verdict(). It is used for every path that can
clear month_end_capture: the cutoff stated on an upload, a cutoff corrected by a later Frazer Intake note, and the file time
recorded by an Update RTO Records run (stored, identical duplicate or carried). The evidence counts only when it is one
complete, real, unambiguous time; not later than the file was received; not in the future; on the declared export date;
and inside the closing window. Anything invalid, ambiguous or contradictory leaves the routine open with the reason.

Synthetic data only. The first test is Codex's 48-scenario matrix, run through the real administrator routes.
"""
from datetime import date, datetime

import pytest
from sqlalchemy import event

from app.models.frazer_intake import FrazerUpload, FrazerUploadNote
from app.services import standard_work_service as svc
from tests.test_finance_routines import KINDS, at, export, helper_run, user

pytestmark = pytest.mark.skipif("cash_count" not in svc.RESPONSIBILITIES, reason="the Monthly Review is not in this release")

WD0 = date(2027, 1, 29)                                    # Friday 29 Jan 2027; the next workday is Monday 1 Feb
FRM, TO = datetime(2027, 1, 29, 15, 0), datetime(2027, 2, 1)
RECEIVED = datetime(2027, 1, 29, 22, 15)                   # 4:15 PM Central


def _route_uploads(admin_client, db, stated_for, via_note):
    """Three parsed uploads through the administrator route, all received 4:15 PM Central on WD0."""
    from tests.frazer_fixtures import customers_csv, payments_csv, vehicles_csv
    from tests.test_frazer_intake import upload_ok

    def clock(mapper, conn, row):
        row.uploaded_at = RECEIVED
    event.listen(FrazerUpload, "before_insert", clock)
    try:
        for kind, build in zip(KINDS, (vehicles_csv, customers_csv, payments_csv)):
            stated = stated_for(kind)
            pk = upload_ok(admin_client, build(), export_date="2027-01-28" if "-28 " in stated else "2027-01-29",
                           actual_cutoff="Unknown" if via_note else stated)
            if via_note:
                r = admin_client.post(f"/finance/frazer/uploads/{pk}/notes", follow_redirects=False,
                                      data={"note": "checked the extraction time", "actual_cutoff": stated})
                assert r.status_code == 303
            assert db.get(FrazerUpload, pk).status == "parsed"
    finally:
        event.remove(FrazerUpload, "before_insert", clock)
    db.expire_all()


CODEX_CUTOFFS = [                                          # (stated cutoff, counts as after closing)
    ("2027-01-28 10:00 Central", False),                   # the day before
    ("Unknown", False),
    ("2027-01-29 14:59", False),                           # one minute before the window
    ("2027-01-29 15:00", True),                            # at the boundary
    ("2027-01-29T16:00:00Z", False),                       # UTC: 10:00 AM Central
    ("2027-01-29 16:00 invalid", False),                   # trailing text: not one complete time
    ("2027-01-30 17:00", False),                           # after the file was received (and in the future)
    ("2027-01-29 15:30", True),
]


@pytest.mark.parametrize("cutoff,counts", CODEX_CUTOFFS)
@pytest.mark.parametrize("suspect", range(3))
@pytest.mark.parametrize("via_note", [False, True])
def test_cq009_codex_matrix(admin_client, db, cutoff, counts, suspect, via_note):
    """8 cutoffs x each export type x upload or correction note = 48 scenarios. The other two exports are valid (15:15)."""
    admin = user(db, "testadmin")
    _route_uploads(admin_client, db, lambda k: cutoff if k == KINDS[suspect] else "2027-01-29 15:15", via_note)
    svc.record_cash_count(db, admin, at(2027, 1, 29, 17, 32))
    db.commit()
    ev = svc.evaluate(db, "month_end_capture", admin, at(2027, 1, 29, 18))
    assert all(i.done for j, i in enumerate(ev.items) if j != suspect)
    assert ev.items[suspect].done is counts
    assert (ev.state == "done") is counts


def _verdict(stamp, received=RECEIVED, now=at(2027, 1, 29, 18), declared=WD0, zone=svc.CHICAGO):
    return svc.extraction_verdict(stamp, naive_zone=zone, received_utc=received, now_local=now, declared=declared, frm=FRM, to=TO)


@pytest.mark.parametrize("stamp,ok", [
    ("2027-01-29 15:15", True),
    ("2027-01-29T15:15", True),
    ("2027-01-29 15:15:59", True),
    ("2027-01-29 15:15 Central", True),
    ("2027-01-29 15:15 ct", True),
    ("2027-01-29T21:15:00Z", True),                        # 3:15 PM Central, converted
    ("2027-01-29 15:15 -06:00", True),
    ("2027-01-29 15:15-0600", True),
    ("2027-01-29 21:15 +00:00", True),
    ("2027-01-29 16:15 -05:00", True),                     # Eastern 4:15 = 3:15 Central
    ("2027-01-29T16:00:00+00:00", False),                  # 10:00 AM Central
    ("2027-01-29 15:15 +99:00", False),                    # impossible offset
    ("2027-01-29 15:30-05:60", False),                     # CQ-010: 60 minutes is not an offset (was read as -06:00)
    ("2027-01-29 15:30-0560", False),
    ("2027-01-29 15:30 +05:60", False),
    ("2027-01-29 16:14 -05:59", True),                     # 59 minutes is: 22:13 UTC = 4:13 PM Central
    ("2027-01-29 15:15 -06:00", True),
    ("2027-01-30 11:15 +14:00", True),                     # the largest real offset: 21:15 UTC
    ("2027-01-30 11:16 +14:01", False),
    ("2027-01-30 12:15 +15:00", False),
    ("2027-01-29 15:00 -24:00", False),
    ("2027-01-29 15:00:60", False),
    ("2027-01-29 15:00:00Z extra", False),
    ("2027-01-29T20:59:59Z", False),                       # one second before the window
    ("2027-01-29T21:00:00Z", True),                        # the window opens
    ("2027-01-29T22:15:00Z", True),                        # the receipt second
    ("2027-01-29T22:15:01Z", False),                       # one second after receipt
    ("２０２７-０１-２９ １５:１５", False),                   # non-ASCII digits are not accepted
    ("2027-01-29\u00a015:15", False),                       # nor a non-breaking space
    ("2027-01-29 15:15 EST", False),                       # unsupported zone name: not guessed
    ("2027-01-29 15:15 PM", False),
    ("2027-01-29 3:15", False),
    ("2027-01-29", False),                                 # a date alone
    ("15:15", False),
    ("29/01/2027 15:15", False),
    ("01/29/2027 3:15 PM", False),
    ("2027-02-30 15:15", False),                           # not a real date
    ("2027-01-29 24:00", False),
    ("2027-01-29 15:61", False),
    ("2027-01-29 15:15 Central extra", False),
    ("2027-01-29 15:15\n2027-01-28 10:00", False),
    (" ", False), ("", False), (None, False), ("unknown", False), ("UNKNOWN", False),
])
def test_cq009_only_one_complete_valid_time_is_evidence(stamp, ok):
    assert _verdict(stamp)[0] is ok


def test_cq009_extraction_cannot_be_after_receipt_or_in_the_future():
    assert _verdict("2027-01-29 16:15")[0]                                   # same minute as receipt
    got, _, why = _verdict("2027-01-29 16:16")
    assert not got and "after the file was received" in why
    got, _, why = _verdict("2027-01-29 18:30", received=None)               # nothing to compare: the clock still applies
    assert not got and "in the future" in why


def test_cq009_cutoff_contradicting_the_declared_export_date_stays_open():
    got, _, why = _verdict("2027-01-29 15:15", declared=date(2027, 1, 28))
    assert not got and "contradicts the declared export date" in why
    assert _verdict("2027-01-29 15:15", declared=None)[0]                    # nothing declared: nothing to contradict


@pytest.mark.parametrize("stamp", ["2027-11-07 01:30", "2027-03-14 02:30"])
def test_cq009_central_time_inside_a_daylight_saving_change_is_ambiguous(stamp):
    local, why = svc._when(stamp, svc.CHICAGO)
    assert local is None and "daylight-saving" in why
    assert svc._when(stamp + " -06:00", svc.CHICAGO)[0] is not None          # an explicit offset resolves it


def test_cq009_the_newest_note_is_the_correction_in_both_directions(admin_client, db):
    admin = user(db, "testadmin")
    good = export(db, "vehicles", RECEIVED, cutoff="2027-01-29 15:15", export_date=WD0)
    fixed = export(db, "customer_balances", RECEIVED, cutoff="2027-01-29 61:15", export_date=WD0)    # typo, then corrected
    for up, text in ((good, "Unknown"), (fixed, "2027-01-29 15:16")):
        db.add(FrazerUploadNote(upload_id=up.id, note="checked", actual_cutoff=text, created_by_user_id=admin.id,
                                created_at=datetime(2027, 1, 29, 23)))
    db.flush()
    db.expire_all()
    items = svc.evaluate(db, "month_end_capture", admin, at(2027, 1, 29, 18)).items
    assert [items[0].done, items[1].done] == [False, True]
    assert "unknown" in items[0].evidence
    db.add(FrazerUploadNote(upload_id=fixed.id, note="wrong again", actual_cutoff="2027-01-29 16:00 invalid",
                            created_by_user_id=admin.id, created_at=datetime(2027, 1, 29, 23, 5)))
    db.flush()
    db.expire_all()
    item = svc.evaluate(db, "month_end_capture", admin, at(2027, 1, 29, 18)).items[1]
    assert not item.done and "not one complete date and time" in item.evidence and "Correct it with a note" in item.evidence


def test_cq009_helper_evidence_follows_the_same_rule(admin_client, db):
    admin = user(db, "testadmin")
    r = helper_run(db, {"vehicles": datetime(2027, 1, 29, 21, 30),          # 3:30 PM Central, but received at 3:20
                        "customer_balances": datetime(2027, 1, 29, 21, 30),  # export date declared as the 28th
                        "payments": datetime(2027, 1, 29, 21, 30)})
    r.results_json = {
        "vehicles": {**r.results_json["vehicles"], "received_at": "2027-01-29T21:20:00"},
        "customer_balances": {**r.results_json["customer_balances"], "received_at": "2027-01-29T21:31:00", "export_date": "2027-01-28"},
        "payments": {"outcome": "stored", "file_written_at": "not a time", "received_at": "2027-01-29T21:31:00"},
    }
    db.flush()
    items = svc.evaluate(db, "month_end_capture", admin, at(2027, 1, 29, 18)).items
    assert [i.done for i in items[:3]] == [False, False, False]
    assert "after the file was received" in items[0].evidence
    assert "contradicts the declared export date" in items[1].evidence
    assert "not one complete date and time" in items[2].evidence


def test_cq009_helper_time_in_the_future_or_with_an_offset(admin_client, db):
    admin = user(db, "testadmin")
    helper_run(db, {"vehicles": datetime(2027, 1, 30, 1, 30)})              # 7:30 PM Central, evaluated at 6 PM
    r = helper_run(db, {})
    r.results_json = {"customer_balances": {"outcome": "duplicate", "file_written_at": "2027-01-29T15:30:00-06:00",
                                            "received_at": "2027-01-29T21:40:00"}}
    db.flush()
    items = svc.evaluate(db, "month_end_capture", admin, at(2027, 1, 29, 18)).items
    assert not items[0].done and "in the future" in items[0].evidence
    assert items[1].done                                                     # 3:30 PM Central stated with its offset


def test_cq009_one_valid_piece_is_enough_and_bad_pieces_do_not_hide_it(admin_client, db):
    admin = user(db, "testadmin")
    for kind in KINDS:
        export(db, kind, RECEIVED, cutoff="2027-01-29 16:00 invalid", export_date=WD0)
    helper_run(db, {k: datetime(2027, 1, 29, 23, 40) for k in KINDS}, outcome="duplicate")     # valid 5:40 PM Central
    svc.record_cash_count(db, admin, at(2027, 1, 29, 17, 32))
    assert svc.evaluate(db, "month_end_capture", admin, at(2027, 1, 29, 18)).state == "done"


def test_cq009_the_count_requirement_is_unchanged(admin_client, db):
    admin = user(db, "testadmin")
    for kind in KINDS:
        export(db, kind, RECEIVED, cutoff="2027-01-29 15:15", export_date=WD0)
    ev = svc.evaluate(db, "month_end_capture", admin, at(2027, 1, 29, 18))
    assert [i.done for i in ev.items] == [True, True, True, False] and ev.state != "done"


@pytest.mark.parametrize("stamp", ["2027-01-29 15:30-05:60", "2027-01-29 15:30-0560"])
@pytest.mark.parametrize("suspect", range(3))
@pytest.mark.parametrize("via_note", [False, True])
def test_cq010_impossible_offset_minutes_never_clear_the_capture(admin_client, db, stamp, suspect, via_note):
    """Codex CQ-010: 2 inputs x each export type x original or correction of a valid time = 12 scenarios."""
    admin = user(db, "testadmin")
    _route_uploads(admin_client, db, lambda k: stamp if k == KINDS[suspect] else "2027-01-29 15:15", via_note)
    svc.record_cash_count(db, admin, at(2027, 1, 29, 17, 32))
    db.commit()
    ev = svc.evaluate(db, "month_end_capture", admin, at(2027, 1, 29, 18))
    assert not ev.items[suspect].done and "impossible time-zone offset" in ev.items[suspect].evidence
    assert ev.state != "done"


def test_cq010_helper_offsets_follow_the_same_rule(admin_client, db):
    admin = user(db, "testadmin")
    r = helper_run(db, {})
    r.results_json = {"vehicles": {"outcome": "stored", "file_written_at": "2027-01-29T15:30:00-05:60", "received_at": "2027-01-29T22:00:00"},
                      "payments": {"outcome": "stored", "file_written_at": "2027-01-29T15:59:00-05:59", "received_at": "2027-01-29T22:00:00"}}
    db.flush()
    items = svc.evaluate(db, "month_end_capture", admin, at(2027, 1, 29, 18)).items
    assert not items[0].done and "impossible time-zone offset" in items[0].evidence
    assert items[2].done                                                     # 21:58 UTC = 3:58 PM Central, before receipt
