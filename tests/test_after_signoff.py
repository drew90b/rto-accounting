"""
After a preparation sign-off (correction approved 2026-12-05): changes are flagged, the original sign-off and its disclosure stay
preserved and distinct from current data, the history shows who did what and why, a withdrawn sign-off is not presented as current,
earlier disclosures stay visible with their current status, and the workbook says when its figures are from.

Synthetic data only. Reuses the November month built in test_guided_preparation.
"""
import io
from datetime import date
from decimal import Decimal

import openpyxl

import tests.test_guided_preparation as T
from app.models.enums import PurchaseCategory
from app.models.monthly_review import ReviewStepMark
from app.models.purchase import Purchase
from app.models.transaction import Transaction
from app.services import preparation_guide as pg
from app.services import purchase_service

today = T.today                      # the same fixture: Dec 3, 2026 in Chicago
NOV = T.NOV


def signed_november(client, db):
    p1, p2, p3 = T.november(client, db)
    T.set_policy(client, "signoff_mode", "single_owner")
    T.disclose_everything_missing(client, db)
    assert T.post(client, "/signoff", month="2026-11", kind="signoff", acknowledge="1", note="November prepared").status_code == 303
    return p1, p2, p3


def guide_text(client):
    html = T.page(client)
    return T.txt(html[html.index('id="prep"'):html.index('id="close-detail"')])


def workbook(client, month="2026-11"):
    wb = openpyxl.load_workbook(io.BytesIO(client.get(f"/finance/review/cpa-pack.xlsx?month={month}").content))
    return {n: [[c for c in r if c not in (None, "")] for r in wb[n].iter_rows(values_only=True)] for n in wb.sheetnames}


def cover(w):
    return {r[0]: (r[1] if len(r) > 1 else "") for r in w["1_Cover_And_Scope"] if r}


def flat(rows):
    return " | ".join(str(c) for r in rows for c in r)


def edit_purchase(client, p, **over):
    data = {"purchaser": p.purchaser, "purchase_date": p.purchase_date.isoformat(), "vendor": p.vendor.name, "amount": f"{p.amount:.2f}",
            "category": p.category.value, "payment_source": "Business card", **over}
    r = client.post(f"/purchases/{p.id}/edit", data=data, follow_redirects=False)
    assert r.status_code == 303, r.text[:300]


def test_no_change_says_so_and_the_sign_off_keeps_a_summary_of_what_was_signed(client, db):
    signed_november(client, db)
    so = pg.build_guide(db, T.svc.build_review(db, NOV, date(2026, 12, 3), sync=False))["signoff"]
    assert so["signed"] and so["changes"] == []
    assert pg.FROZEN.strip() in so["note"] and "missing and disclosed to the CPA" in so["note"]
    t = guide_text(client)
    assert "Signed off by Testadmin" in t and "No changes detected since sign-off" in t and "Changed since sign-off" not in t
    c = cover(workbook(client))
    assert c["Changed since sign-off"] == "No changes detected" and c["Recorded at sign-off"].startswith("At sign-off:")


def test_new_evidence_after_sign_off_is_flagged_and_the_original_sign_off_is_preserved(client, db):
    signed_november(client, db)
    mark = db.query(ReviewStepMark).filter(ReviewStepMark.step_key == "PREP").one()
    original = (mark.id, mark.user_id, mark.created_at, mark.note)
    assert T.post(client, "/records", month="2026-11", source_key="cash_count", status="received", coverage_start="2026-11-01",
                  coverage_end="2026-11-30", where_kept="Count sheets found in the safe").status_code == 303
    T.page(client)
    db.expire_all()
    mark = db.query(ReviewStepMark).filter(ReviewStepMark.step_key == "PREP").one()
    assert (mark.id, mark.user_id, mark.created_at, mark.note) == original                  # untouched
    t = guide_text(client)
    assert "Changed since sign-off" in t and "Signed cash count sheets recorded as received" in t
    assert "current data, not what was signed" in t and "independent review was not performed" in t
    assert "Later satisfied: Evidence received" in t                                        # the disclosure stays, with its status
    w = workbook(client)
    c = cover(w)
    assert c["Preparation sign-off"].startswith("Signed off by Testadmin") and "as recorded then" in c["Preparation sign-off"]
    assert "change(s)" in c["Changed since sign-off"] and "current data" in c["Changed since sign-off"]
    assert "Signed cash count sheets recorded as received" in flat(w["1_Cover_And_Scope"])
    assert c["Change detection limits"].startswith("Changes are found")
    cash = next(r for r in w["6_Snapshots_And_Evidence"] if r and r[0] == "Signed cash count sheets")
    assert cash[1] == "Received" and "Now: Later satisfied: Evidence received" in cash[-1] and "not obtained" in cash[-1]
    assert not any("cash_count" in str(r) for r in w["7_Open_Exceptions"])


def test_an_edited_purchase_is_flagged_including_one_moved_out_of_the_month(client, db):
    p1, p2, p3 = signed_november(client, db)
    edit_purchase(client, p1, amount="135.00")
    T.page(client)
    changes = pg.build_guide(db, T.svc.build_review(db, NOV, date(2026, 12, 3), sync=False))["signoff"]["changes"]
    hit = [c for c in changes if c["what"].startswith(f"Purchase {p1.purchase_id} edited")]
    assert hit and "amount" in hit[0]["what"] and hit[0]["who"] == "Testadmin"
    edit_purchase(client, p1, amount="135.00", purchase_date="2026-12-02")                  # now dated December
    db.expire_all()
    changes = pg.build_guide(db, T.svc.build_review(db, NOV, date(2026, 12, 3), sync=False))["signoff"]["changes"]
    assert any("moved into or out of this month" in c["what"] for c in changes)
    t = guide_text(client)
    assert "Changed since sign-off" in t and f"Purchase {p1.purchase_id} edited" in t


def test_a_non_purchase_transaction_edit_is_flagged_with_its_limit(client, db):
    signed_november(client, db)
    t = Transaction(transaction_date=date(2026, 11, 20), transaction_type="overhead", business_line="shared", amount=Decimal("50.00"),
                    description="Synthetic utility")
    db.add(t)
    db.commit()
    changes = pg.build_guide(db, T.svc.build_review(db, NOV, date(2026, 12, 3), sync=False))["signoff"]["changes"]
    assert any(c["what"].endswith("added") and c["who"] == "unknown" for c in changes)


def test_a_withdrawn_sign_off_is_not_presented_as_current_and_the_history_shows_who_when_why(client, db):
    signed_november(client, db)
    assert T.post(client, "/signoff", month="2026-11", kind="clear", note="Cash sheets turned up; redoing November").status_code == 303
    t = guide_text(client)
    assert "Not signed off. The sign-off by Testadmin" in t and "was withdrawn by Testadmin" in t and "Cash sheets turned up" in t
    assert "Signed off by Testadmin" not in t and "Changed since sign-off" not in t
    assert "Sign-off history (2)" in t and "Signed off (single owner)" in t and "Sign-off withdrawn" in t
    so = pg.signoff_state(db, NOV)
    assert not so["signed"] and [h["action"] for h in so["history"]] == ["clear", "set"]
    w = workbook(client)
    c = cover(w)
    assert c["Preparation sign-off"].startswith("Not signed off. The sign-off by Testadmin") and "redoing November" in c["Preparation sign-off"]
    assert "Sign-off withdrawn" in flat(w["1_Cover_And_Scope"]) and "Signed off (single owner)" in flat(w["1_Cover_And_Scope"])
    # signing again keeps the whole history
    assert T.post(client, "/signoff", month="2026-11", kind="signoff", acknowledge="1").status_code == 303
    assert len(pg.signoff_state(db, NOV)["history"]) == 3


def test_changes_belonging_to_other_months_are_not_flagged(client, db):
    p1, p2, p3 = signed_november(client, db)
    # October: a record, an edit to an October purchase, an October payments upload, a December purchase
    assert T.post(client, "/records", month="2026-10", source_key="bank_statement", status="received", coverage_start="2026-10-01",
                  coverage_end="2026-10-31", where_kept="October statement").status_code == 303
    edit_purchase(client, p3, amount="16.00")                                               # dated Oct 30
    T.upload(client, T.build(T.PAYMENT_NOV8_HEADER, [T.pay(50, **{"Transaction Date": "10/05/26"})]),
             "frazer-payments-2026-10-01-through-2026-10-31.csv")
    purchase_service.record_purchase(purchase_date=date(2026, 12, 2), purchaser="Drew", vendor_name="December Test", amount=Decimal("9.00"),
                                     category=PurchaseCategory.parts_rto_car_repair, db=db)
    db.commit()
    T.page(client, "2026-10")
    T.page(client)
    so = pg.build_guide(db, T.svc.build_review(db, NOV, date(2026, 12, 3), sync=False))["signoff"]
    assert so["signed"] and so["changes"] == [], so["changes"]
    assert "No changes detected since sign-off" in guide_text(client)
