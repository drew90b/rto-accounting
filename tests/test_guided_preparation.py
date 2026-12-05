"""
Guided Monthly Preparation, Slice 1a (owner decisions of 2026-12-05):
  PD-01  single-owner preparation sign-off only when explicitly configured; it records the reviewer and says independent review
         was not performed; never called reconciliation or close.
  PD-02  one administrator may record a source as not required for the month, with a reason and an evidence reference where one
         exists; the decision stays visible and auditable.
  PD-03  missing-record issues end as Evidence received, Not required, or Missing — disclosed to CPA; disclosure completes the
         handoff task but the gap stays visible in the app and the workbook.
  Undated snapshots: the upload is preserved; a supplied date is recorded with who, when and basis; Unknown is allowed.

Synthetic data only. The full preparation-to-workbook flow runs on SQLite here and on PostgreSQL in the browser acceptance run.
"""
import io
import re
from datetime import date
from decimal import Decimal

import openpyxl
import pytest
from sqlalchemy import text as sqltext

import app.services.monthly_review_service as svc
from app.database import Base
from app.models.enums import PurchaseCategory, UserRole
from app.models.frazer_intake import FrazerUpload
from app.models.monthly_review import (
    ImmutableReviewRecordError, PreparationPolicySetting, ReviewExportDate, ReviewIssue, ReviewSourceRecord, ReviewStepMark,
)
from app.models.user import User
from app.services import business_calendar as bc
from app.services import preparation_guide as pg
from app.services import preparation_policy as pol
from app.services import purchase_service
from tests.frazer_fixtures import (
    PAYMENT_NOV8_HEADER, build, customer_nov8, customers_nov8_csv, late_fee, payment, vehicle, vehicles_csv,
)

BASE = "/finance/review"
NOV = date(2026, 11, 1)
CODES = re.compile(r"\b(?:DEC-\d|REQ-|CL-[1-6]|Slice\b|BD\d|AC-)")


@pytest.fixture(autouse=True)
def today(monkeypatch):
    state = {"d": date(2026, 12, 3)}                      # after November has ended
    monkeypatch.setattr(bc, "chicago_today", lambda now=None: state["d"])
    prev = bc.set_calendar(bc.load_calendar())
    yield state
    bc.set_calendar(prev)


def txt(html: str) -> str:
    m = re.search(r"<main[^>]*>(.*?)</main>", html, re.S)
    body = re.sub(r"<style.*?</style>|<script.*?</script>", "", m.group(1) if m else html, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body)).strip().replace("&#39;", "'").replace("&#34;", '"').replace("&amp;", "&")


def page(client, month="2026-11"):
    r = client.get(f"{BASE}/?month={month}")
    assert r.status_code == 200, r.text[-600:]
    return r.text


def post(client, path, **data):
    return client.post(f"{BASE}{path}", data=data, follow_redirects=False)


def upload(client, data, name, **form):
    r = client.post("/finance/frazer/upload", data=form, files={"file": (name, data, "text/csv")}, follow_redirects=False)
    assert r.status_code == 303, r.text[:300]


def pay(i, **o):
    return payment(**{"Sequential ID": str(i), "Receipt Number": str(7000 + i), **o})


def user(db, name) -> User:
    return db.query(User).filter(User.username == name).one()


def issue(db, key, month=NOV):
    db.expire_all()
    return db.query(ReviewIssue).filter(ReviewIssue.month == month, ReviewIssue.auto_key == key).one_or_none()


def counts(db):
    return {t.name: db.execute(sqltext(f"select count(*) from {t.name}")).scalar() for t in Base.metadata.sorted_tables}


def second_admin(db, name="steve2"):
    from fastapi.testclient import TestClient
    from app.main import app as fastapi_app
    from app.services import user_service
    from tests.conftest import TEST_PASSWORD
    user_service.create_user(db, username=name, display_name="Steve", role=UserRole.admin, password=TEST_PASSWORD, must_change_password=False)
    db.commit()
    c2 = TestClient(fastapi_app, headers={"Origin": "http://testserver"})
    c2.__enter__()
    assert c2.post("/login", data={"username": name, "password": TEST_PASSWORD}, follow_redirects=False).status_code == 303
    return c2


def set_policy(client, key, value, reason="Drew decided this on Dec 5 2026 (PD decision)"):
    r = post(client, "/policies", month="2026-11", policy_key=key, value=value, reason=reason)
    assert r.status_code == 303, txt(r.text)[:400]


def guide(db, d=date(2026, 12, 3)):
    data = svc.build_review(db, NOV, d, sync=False)
    return pg.build_guide(db, data)


def item(g, key):
    return next(i for s in g["steps"] for i in s.get("items", []) if i["key"] == key)


# ---- the month used by the end-to-end tests --------------------------------------------------------------------------

def november(client, db):
    """A synthetic November: two payments exports (the later one drops entry 2 and changes entry 3), a dated customer snapshot, an
    undated vehicle snapshot, a late fee, a CA down payment, purchases (one pending, one with unknown shipping)."""
    upload(client, build(PAYMENT_NOV8_HEADER, [
        pay(1, **{"Transaction Date": "11/02/26"}),
        pay(2, **{"Transaction Date": "11/05/26", "Amount": "250.00"}),
        pay(3, **{"Transaction Date": "11/06/26", "Amount": "80.00"}),
        pay(4, **{"Transaction Date": "11/07/26", "Amount": "1000.00", "Description": "Down Payment", "Transaction Type": "A",
                  "Transaction Method": "CA"}),
        late_fee(**{"Sequential ID": "5", "Transaction Date": "11/09/26"}),
    ]), "frazer-payments-2026-11-01-through-2026-11-15.csv")
    upload(client, build(PAYMENT_NOV8_HEADER, [
        pay(1, **{"Transaction Date": "11/02/26"}),
        pay(3, **{"Transaction Date": "11/06/26", "Amount": "85.00"}),                       # differs: conflict
        pay(4, **{"Transaction Date": "11/07/26", "Amount": "1000.00", "Description": "Down Payment", "Transaction Type": "A",
                  "Transaction Method": "CA"}),
        late_fee(**{"Sequential ID": "5", "Transaction Date": "11/09/26"}),
        pay(6, **{"Transaction Date": "11/24/26", "Amount": "300.00"}),
    ]), "frazer-payments-2026-11-01-through-2026-11-30.csv")                               # entry 2 not listed: absent
    upload(client, customers_nov8_csv([customer_nov8()]), "frazer-customer-balances-as-of-2026-11-30.CSV")
    upload(client, vehicles_csv([vehicle()]), "vehicles.csv")                                # no export date anywhere
    p1 = purchase_service.record_purchase(purchase_date=date(2026, 11, 10), purchaser="Drew", vendor_name="O Reilly Test",
                                          amount=Decimal("120.00"), category=PurchaseCategory.parts_rto_car_repair, db=db)
    p2 = purchase_service.record_purchase(purchase_date=date(2026, 11, 12), purchaser="Drew", vendor_name="Auction Test",
                                          amount=Decimal("40.00"), category=PurchaseCategory.parts_rto_car_repair, db=db)
    p2.shipping_cost = None                                                                # unknown, not $0.00
    purchase_service.mark_reviewed(p2, user(db, "testadmin"), db)
    p3 = purchase_service.record_purchase(purchase_date=date(2026, 10, 30), purchaser="Drew", vendor_name="October Test",
                                          amount=Decimal("15.00"), category=PurchaseCategory.parts_rto_car_repair, db=db)
    db.commit()
    page(client)                                                                           # the page raises the automatic issues
    return p1, p2, p3


# ---- policies (PD-01, PD-02) ------------------------------------------------------------------------------------------

def test_policies_default_to_two_people_and_change_only_when_saved_with_a_reason(client, db):
    assert pol.value(db, "signoff_mode") == "two_person" and pol.value(db, "not_required_mode") == "two_admin"
    r = post(client, "/policies", month="2026-11", policy_key="signoff_mode", value="single_owner", reason="short")
    assert r.status_code == 400 and "at least 15" in txt(r.text)
    assert pol.value(db, "signoff_mode") == "two_person"
    set_policy(client, "signoff_mode", "single_owner")
    assert post(client, "/policies", month="2026-11", policy_key="signoff_mode", value="single_owner",
                reason="Saving the same setting again").status_code == 400
    set_policy(client, "signoff_mode", "two_person", "Steve has a login now and will co-review")
    rows = db.query(PreparationPolicySetting).order_by(PreparationPolicySetting.id).all()
    assert [r.value for r in rows] == ["single_owner", "two_person"] and all(r.user_id and r.created_at and r.reason for r in rows)
    with pytest.raises(ImmutableReviewRecordError):
        rows[0].value = "x"
        db.flush()
    db.rollback()


def test_not_required_is_never_switched_by_admin_count(client, db):
    """One active administrator and no saved policy: still a proposal needing a second administrator."""
    assert db.query(User).filter(User.role == UserRole.admin).count() == 1
    r = post(client, "/records", month="2026-11", source_key="square", status="not_required",
             note="Square was not used in November at all", where_kept="Square dashboard shows no sales")
    assert r.status_code == 303
    row = next(r for r in svc.build_review(db, NOV, date(2026, 12, 3), sync=False)["records"] if r["key"] == "square")
    assert row["status"] == "missing" and "different administrator" in row["coverage"]


def test_single_admin_not_required_counts_at_once_without_invented_evidence_and_stays_auditable(client, db):
    page(client)
    set_policy(client, "not_required_mode", "single_admin")
    r = post(client, "/records", month="2026-11", source_key="floor_plan_statement", status="not_required",
             note="There was no floor-plan loan in November", where_kept="")
    assert r.status_code == 303, txt(r.text)[:300]
    rec = db.query(ReviewSourceRecord).filter(ReviewSourceRecord.source_key == "floor_plan_statement").one()
    assert rec.status == "not_required_admin" and rec.where_kept == "" and rec.user_id == user(db, "testadmin").id
    row = next(r for r in svc.build_review(db, NOV, date(2026, 12, 3), sync=False)["records"] if r["key"] == "floor_plan_statement")
    assert row["status"] == "not_required" and "single-administrator policy" in row["coverage"] and "no evidence reference given" in row["coverage"]
    page(client)
    i = issue(db, "source:floor_plan_statement")
    assert i.status == "resolved" and svc.issue_outcome(i) == "Not required"
    # still only for the two sources the rules allow; mandatory records cannot be waived
    r = post(client, "/records", month="2026-11", source_key="bank_statement", status="not_required", note="We had no bank activity at all")
    assert r.status_code == 400 and "mandatory" in txt(r.text)
    # a second administrator later does not change what was recorded
    c2 = second_admin(db)
    row = next(r for r in svc.build_review(db, NOV, date(2026, 12, 3), sync=False)["records"] if r["key"] == "floor_plan_statement")
    assert row["status"] == "not_required"
    c2.__exit__(None, None, None)


def test_single_owner_step_review_needs_no_second_person_and_says_so(client, db):
    set_policy(client, "signoff_mode", "single_owner")
    for k, s, e in (("bank_statement", "2026-11-01", "2026-11-30"), ("cash_count", "2026-11-01", "2026-11-30")):
        assert post(client, "/records", month="2026-11", source_key=k, status="received", coverage_start=s, coverage_end=e,
                    where_kept="Business drive / Close_Evidence").status_code == 303
    assert post(client, "/steps/CL-1", month="2026-11", kind="confirm", action="set").status_code == 400
    r = post(client, "/steps/CL-1", month="2026-11", kind="review", action="set", note="Looked at both")
    assert r.status_code == 303, txt(r.text)[:300]
    m = db.query(ReviewStepMark).filter(ReviewStepMark.step_key == "CL-1", ReviewStepMark.kind == "review").one()
    assert m.note.startswith(pol.SINGLE_OWNER_DISCLOSURE)
    step = next(s for s in svc.build_review(db, NOV, date(2026, 12, 3), sync=False)["close"]["steps"] if s["key"] == "CL-1")
    review = next(c for c in step["criteria"] if c["key"] == "review")
    assert review["met"] and "no independent review" in review["label"]
    assert not any(c["key"] == "confirm" for c in step["criteria"])
    assert step["status"] != "complete"                                                    # reconciliation is still not built


# ---- missing records (PD-03) ------------------------------------------------------------------------------------------

def test_disclosure_keeps_the_record_missing_and_receiving_it_later_closes_the_issue(client, db, today):
    today["d"] = date(2026, 11, 20)
    page(client)
    r = post(client, "/disclose", month="2026-11", source_key="bank_statement", note="Statement not issued yet; Drew requests it")
    assert r.status_code == 400 and "has not ended" in txt(r.text)
    today["d"] = date(2026, 12, 3)
    page(client)
    assert post(client, "/disclose", month="2026-11", source_key="bank_statement", note="short").status_code == 400
    r = post(client, "/disclose", month="2026-11", source_key="bank_statement", note="Bank statement not yet downloaded; Drew gets it Dec 8")
    assert r.status_code == 303
    i = issue(db, "source:bank_statement")
    assert i.status == "disclosed" and i.events[-1].body.startswith("Bank statement not yet")
    g = guide(db)
    it = item(g, "bank_statement")
    assert it["state"] == "cpa" and it["row"]["status"] == "missing" and it["status_text"] == "Missing — disclosed to CPA"
    t = txt(page(client))
    assert "Disclosed to the CPA" in t and "The record is still missing" in t
    assert post(client, "/disclose", month="2026-11", source_key="bank_statement", note="Disclosing it a second time").status_code == 400
    # the employee assignee cannot quietly move it back
    # the record arrives: the app closes the issue as Evidence received
    post(client, "/records", month="2026-11", source_key="bank_statement", status="received", coverage_start="2026-11-01",
         coverage_end="2026-11-30", where_kept="Bank portal PDF")
    page(client)
    i = issue(db, "source:bank_statement")
    assert i.status == "resolved" and svc.issue_outcome(i) == "Evidence received"
    assert "It had been disclosed to the CPA as missing." in i.events[-1].body


def test_payroll_disclosure_covers_each_missing_friday_without_amounts(client, db):
    page(client)
    r = post(client, "/disclose", month="2026-11", source_key="payroll_weekly", note="Payroll pay list for $1,250 is missing")
    assert r.status_code == 400 and "restricted" in txt(r.text)
    r = post(client, "/disclose", month="2026-11", source_key="payroll_weekly", note="Steve keeps the weekly sheets; not filed yet")
    assert r.status_code == 303
    db.expire_all()
    fridays = db.query(ReviewIssue).filter(ReviewIssue.auto_key.like("payroll:%"), ReviewIssue.month == NOV).all()
    assert fridays and all(i.status == "disclosed" for i in fridays)


# ---- undated snapshots ----------------------------------------------------------------------------------------------

def test_an_undated_snapshot_gets_a_supplied_date_without_changing_the_upload(client, db):
    upload(client, vehicles_csv([vehicle()]), "vehicles.csv")
    u = db.query(FrazerUpload).filter(FrazerUpload.original_filename == "vehicles.csv").one()
    before = (u.declared_export_date, u.sha256, u.row_count, u.summary_json)
    assert before[0] is None
    r = post(client, "/export-date", month="2026-11", upload_pk=str(u.id), export_date="2026-11-30", basis="ok")
    assert r.status_code == 400 and "at least 15" in txt(r.text)
    r = post(client, "/export-date", month="2026-11", upload_pk=str(u.id), export_date="2030-01-01", basis="Belinda says she exported it at close")
    assert r.status_code == 400 and "after the file was uploaded" in txt(r.text)
    r = post(client, "/export-date", month="2026-11", upload_pk=str(u.id), export_date="2026-11-30", unknown="1",
             basis="Belinda says she exported it at close")
    assert r.status_code == 400 and "not both" in txt(r.text)
    r = post(client, "/export-date", month="2026-11", upload_pk=str(u.id), unknown="1", basis="Nobody remembers when this was exported")
    assert r.status_code == 303
    row = next(r for r in svc.build_review(db, NOV, date(2026, 12, 3), sync=False)["records"] if r["key"] == "frazer_vehicles")
    assert row["status"] == "missing" and "stated as Unknown" in row["detail"]
    r = post(client, "/export-date", month="2026-11", upload_pk=str(u.id), export_date="2026-11-30",
             basis="Belinda confirmed by text she exported it at close Nov 30")
    assert r.status_code == 303
    db.expire_all()
    u = db.get(FrazerUpload, u.id)
    assert (u.declared_export_date, u.sha256, u.row_count, u.summary_json) == before        # the upload is untouched
    rows = db.query(ReviewExportDate).filter(ReviewExportDate.upload_id == u.id).order_by(ReviewExportDate.id).all()
    assert [r.export_date for r in rows] == [None, date(2026, 11, 30)] and all(r.user_id and r.created_at and r.basis for r in rows)
    row = next(r for r in svc.build_review(db, NOV, date(2026, 12, 3), sync=False)["records"] if r["key"] == "frazer_vehicles")
    assert row["status"] == "received" and "date supplied by" in row["coverage"] and "Belinda confirmed" in row["coverage"]
    # a dated upload cannot be overridden
    upload(client, vehicles_csv([vehicle(**{"Stock #": "10002"})]), "frazer-vehicles-2026-11-08.csv")
    dated = db.query(FrazerUpload).filter(FrazerUpload.original_filename == "frazer-vehicles-2026-11-08.csv").one()
    r = post(client, "/export-date", month="2026-11", upload_pk=str(dated.id), export_date="2026-11-30", basis="Trying to move a dated file")
    assert r.status_code == 400 and "already carries the export date" in txt(r.text)


# ---- sign-off ---------------------------------------------------------------------------------------------------------

def test_signoff_waits_for_month_end_and_for_every_record_to_be_received_not_required_or_disclosed(client, db, today):
    november(client, db)
    today["d"] = date(2026, 11, 25)
    r = post(client, "/signoff", month="2026-11", kind="confirm")
    assert r.status_code == 400 and "sign-off opens the day after" in txt(r.text)
    today["d"] = date(2026, 12, 3)
    r = post(client, "/signoff", month="2026-11", kind="confirm", acknowledge="1")
    assert r.status_code == 400 and "record it, or disclose it" in txt(r.text)


def disclose_everything_missing(client, db):
    g = guide(db)
    for it in [i for s in g["steps"] for i in s.get("items", [])]:
        if it["state"] == "action":
            r = post(client, "/disclose", month="2026-11", source_key=it["key"], note=f"{it['label']} not obtained; Drew is requesting it")
            assert r.status_code == 303, (it["key"], txt(r.text)[:300])


def test_two_person_signoff_needs_a_different_second_administrator(client, db):
    november(client, db)
    disclose_everything_missing(client, db)
    r = post(client, "/signoff", month="2026-11", kind="confirm")
    assert r.status_code == 400 and "acknowledge" in txt(r.text)
    assert post(client, "/signoff", month="2026-11", kind="signoff", acknowledge="1").status_code == 400     # confirm first
    assert post(client, "/signoff", month="2026-11", kind="confirm", acknowledge="1").status_code == 303
    r = post(client, "/signoff", month="2026-11", kind="signoff", acknowledge="1")
    assert r.status_code == 400 and "different administrator" in txt(r.text)
    c2 = second_admin(db)
    assert post(c2, "/signoff", month="2026-11", kind="signoff", acknowledge="1").status_code == 303
    so = pg.signoff_state(db, NOV)
    assert so["signed"] and so["kind"] == "two_person" and "Confirmed by Testadmin" in so["disclosure"]
    c2.__exit__(None, None, None)


def test_single_owner_signoff_records_the_reviewer_and_discloses_no_independent_review(client, db):
    november(client, db)
    disclose_everything_missing(client, db)
    r = post(client, "/signoff", month="2026-11", kind="signoff", acknowledge="1")
    assert r.status_code == 400                                                                # two-person by default
    set_policy(client, "signoff_mode", "single_owner")
    r = post(client, "/signoff", month="2026-11", kind="signoff", acknowledge="1", note="November prepared")
    assert r.status_code == 303, txt(r.text)[:300]
    so = pg.signoff_state(db, NOV)
    assert so["signed"] and so["kind"] == "single_owner" and so["by"].username == "testadmin"
    assert so["note"].startswith("Single-owner preparation: independent review was not performed.")
    t = txt(page(client))
    assert "Signed off" in t and "independent review was not performed" in t
    assert "not a reconciliation and not a close" in t
    assert post(client, "/signoff", month="2026-11", kind="clear", note="short").status_code == 400
    assert post(client, "/signoff", month="2026-11", kind="clear", note="A missing statement turned up; redo").status_code == 303
    assert not pg.signoff_state(db, NOV)["signed"]
    assert db.query(ReviewStepMark).filter(ReviewStepMark.step_key == "PREP").count() == 2        # append-only history


# ---- the workbook ----------------------------------------------------------------------------------------------------

def test_the_full_preparation_to_workbook_flow(client, db):
    p1, p2, p3 = november(client, db)
    set_policy(client, "signoff_mode", "single_owner")
    set_policy(client, "not_required_mode", "single_admin")
    # a supplied date for the undated vehicle snapshot
    u = db.query(FrazerUpload).filter(FrazerUpload.original_filename == "vehicles.csv").one()
    assert post(client, "/export-date", month="2026-11", upload_pk=str(u.id), export_date="2026-11-30",
                basis="Belinda exported it at close on Nov 30 (her text)").status_code == 303
    # records: bank received, Square not required, cash count disclosed missing, floor plan not required, payroll disclosed
    assert post(client, "/records", month="2026-11", source_key="bank_statement", status="received", coverage_start="2026-11-01",
                coverage_end="2026-11-30", where_kept="Bank portal PDF in Close_Evidence/2026-11").status_code == 303
    assert post(client, "/records", month="2026-11", source_key="square", status="not_required",
                note="Square was not used for any sale in November", where_kept="Square dashboard screenshot").status_code == 303
    assert post(client, "/records", month="2026-11", source_key="floor_plan_statement", status="not_required",
                note="No floor-plan loan existed in November").status_code == 303
    page(client)
    disclose_everything_missing(client, db)
    g = guide(db)
    assert item(g, "cash_count")["state"] == "cpa" and item(g, "cash_count")["row"]["status"] == "missing"
    assert g["ready"] and g["exceptions"]["undecided"] and g["exceptions"]["revised"]
    before = counts(db)
    r = client.get(f"{BASE}/cpa-pack.xlsx?month=2026-11")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert 'Mudbugs_CPA_Pack_2026-11.xlsx' in r.headers["content-disposition"]
    assert counts(db) == before                                                               # the download writes nothing
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["1_Cover_And_Scope", "2_Purchases_Month", "3_NonPurchase_Transactions", "4_Frazer_Payment_Entries",
                             "5_Frazer_Late_Fee_Entries", "6_Snapshots_And_Evidence", "7_Open_Exceptions"]
    allcells = {n: [[c for c in row] for row in wb[n].iter_rows(values_only=True)] for n in wb.sheetnames}
    flat = {n: " | ".join(str(c) for row in rows for c in row if c is not None) for n, rows in allcells.items()}
    for n, text in flat.items():
        assert "Not reconciled" in text or "not reconciled" in text, n
        assert "Month Closed" not in text and "Reconciled." not in text
    cover = flat["1_Cover_And_Scope"]
    assert "Not signed off" in cover and "UNRECONCILED" in cover and "single_owner" not in cover
    # purchases: November only, unknown shipping shown as Unknown, never $0.00
    rows2 = [r for r in allcells["2_Purchases_Month"] if r and r[0] and str(r[0]).startswith(("PO-", "#"))]
    ids = {r[0] for r in rows2}
    assert p1.purchase_id in ids and p2.purchase_id in ids and p3.purchase_id not in ids
    r2 = next(r for r in rows2 if r[0] == p2.purchase_id)
    assert r2[7] == "Unknown"
    # transactions: a purchase's own transaction never appears again
    txn_ids = {r[0] for r in allcells["3_NonPurchase_Transactions"][4:] if r and r[0]}
    assert not txn_ids & {p1.transaction.transaction_id, p2.transaction.transaction_id}
    # Frazer entries: CA kept verbatim, late fee only on tab 5, conflicting entry 3 not counted, absent entry 2 counted and flagged
    t4 = [r for r in allcells["4_Frazer_Payment_Entries"] if r and r[0] in ("1", "2", "3", "4", "5", "6")]
    by = {r[0]: r for r in t4}
    assert "5" not in by and "3" not in by
    assert by["4"][4] == "CA" and by["4"][3] == "Down Payment"
    assert "unreconciled" in by["2"][8]
    t5 = [r for r in allcells["5_Frazer_Late_Fee_Entries"] if r and r[0] == "5"]
    assert t5 and "pending CPA confirmation" in flat["5_Frazer_Late_Fee_Entries"]
    total_row = next(r for r in allcells["4_Frazer_Payment_Entries"] if r and r[0] and str(r[0]).startswith("Total counted"))
    assert total_row[6] == pytest.approx(100 + 250 + 1000 + 300)
    # snapshots and evidence: supplied date shown with its basis; disclosed record still missing
    t6 = flat["6_Snapshots_And_Evidence"]
    assert "date supplied by" in t6 and "Belinda exported it" in t6 and "not performing contracts" in t6
    cash = next(r for r in allcells["6_Snapshots_And_Evidence"] if r and r[0] == "Signed cash count sheets")
    assert cash[1] == "Missing — disclosed to CPA" and "Drew is requesting it" in (cash[4] or "")
    sq = next(r for r in allcells["6_Snapshots_And_Evidence"] if r and r[0] == "Square sales and payouts")
    assert sq[1] == "Not required" and "single-administrator policy" in sq[2]
    # open exceptions
    t7 = flat["7_Open_Exceptions"]
    for need in ("Missing record", "Signed cash count sheets", "Frazer entry no longer listed", "Frazer entry differs between uploads",
                 "Purchase pending review", p1.purchase_id):
        assert need in t7, need
    # no payroll amounts anywhere
    assert not re.search(r"payroll[^|]*\$\s?\d", " ".join(flat.values()), re.I)

    # sign off (single owner), then the cover says so
    assert post(client, "/signoff", month="2026-11", kind="signoff", acknowledge="1").status_code == 303
    wb = openpyxl.load_workbook(io.BytesIO(client.get(f"{BASE}/cpa-pack.xlsx?month=2026-11").content))
    cover = " | ".join(str(c) for row in wb["1_Cover_And_Scope"].iter_rows(values_only=True) for c in row if c)
    assert "Signed off by Testadmin" in cover and "independent review was not performed" in cover
    assert "Monthly preparation. Not reconciled. Not closed." in cover


def test_the_guided_view_shows_no_internal_codes_and_says_not_reconciled(client, db):
    november(client, db)
    html = page(client)
    gsec = html[html.index('id="prep"'):html.index('id="close-detail"')]
    t = txt(gsec)
    assert "Not reconciled · Not closed" in t
    assert not CODES.search(t), CODES.search(t)
    for five in ("What to gather", "Acceptable evidence", "Who acts", "Decision needed", "What remains unresolved"):
        assert t.count(five) == 4, five
    # the section summaries visible before expanding hold no codes either
    for s in re.findall(r'<summary class="mr-sum"[^>]*>(.*?)</summary>', html, re.S):
        assert not CODES.search(txt(s)), txt(s)


def test_one_success_banner_and_typed_input_kept_on_a_refusal(client, db):
    page(client)
    r = client.post(f"{BASE}/records", data={"month": "2026-11", "source_key": "bank_statement", "status": "received",
                                             "coverage_start": "2026-11-01", "coverage_end": "2026-11-30", "where_kept": "",
                                             "guide_step": "2"})
    assert r.status_code == 400
    assert 'id="prep-step-2" open' in r.text and 'value="2026-11-30"' in r.text
    r = client.post(f"{BASE}/disclose", data={"month": "2026-11", "source_key": "cash_count", "note": "too short"})
    assert r.status_code == 400 and "too short</textarea>" in r.text
    r = client.post(f"{BASE}/records", data={"month": "2026-11", "source_key": "bank_statement", "status": "received",
                                             "coverage_start": "2026-11-01", "coverage_end": "2026-11-30", "where_kept": "Portal",
                                             "guide_step": "2"})
    assert r.status_code == 200 and r.text.count('class="alert alert-success"') == 1


# ---- the purchase review queue's month filter ------------------------------------------------------------------------

def test_the_review_queue_filters_to_one_month_and_returns_to_it(client, db):
    p1, p2, p3 = november(client, db)
    t = txt(client.get("/review/?month=2026-11").text)
    assert "O Reilly Test" in t and "October Test" not in t and "Return to Nov 2026 preparation" in t
    t = txt(client.get("/review/?month=2026-10").text)
    assert "October Test" in t and "O Reilly Test" not in t
    assert "October Test" in txt(client.get("/review/").text) and "O Reilly Test" in txt(client.get("/review/").text)
    assert client.get("/review/?month=nonsense").status_code == 400
    r = client.post(f"/review/purchases/{p1.id}/reviewed", data={"show": "purchases", "month": "2026-11"}, follow_redirects=False)
    assert r.status_code == 303 and "month=2026-11" in r.headers["location"] and "show=purchases" in r.headers["location"]


# ---- access ----------------------------------------------------------------------------------------------------------

def test_employees_and_visitors_are_refused_every_new_page_and_write(employee_client, anon_client, db):
    for c, code in ((employee_client, 403), (anon_client, 303)):
        assert c.get(f"{BASE}/cpa-pack.xlsx?month=2026-11", follow_redirects=False).status_code == code
        for path, data in (("/policies", {"policy_key": "signoff_mode", "value": "single_owner", "reason": "x" * 20}),
                           ("/disclose", {"source_key": "bank_statement", "note": "x" * 20}),
                           ("/export-date", {"upload_pk": "1", "unknown": "1", "basis": "x" * 20}),
                           ("/signoff", {"kind": "signoff", "acknowledge": "1"})):
            assert c.post(f"{BASE}{path}", data={"month": "2026-11", **data}, follow_redirects=False).status_code == code, (path, code)
    assert db.query(PreparationPolicySetting).count() == 0 and db.query(ReviewStepMark).count() == 0
