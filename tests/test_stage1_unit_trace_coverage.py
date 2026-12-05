"""
Stage 1 stabilisation (audit 2026-12-05: Carbon F1, Opus F-19). Unit Cash Trace coverage and completeness, from real Frazer CSV
files parsed by intake. Synthetic data only. Dates are in 2030 so every upload (made "today") is on or before the as-of date.
"""
from datetime import date
from decimal import Decimal as D

import pytest

from app.models.enums import BusinessLine, PurchaseCategory, ReviewStatus, UnitStatus, UnitType
from app.models.purchase import Purchase
from app.models.unit import Unit
from app.models.vendor import Vendor
from app.services.unit_cash_trace import trace_unit
from tests import frazer_fixtures as f

FRAZER = "/finance/frazer"
STOCK = "30001"


def up(client, data, name, **form):
    r = client.post(f"{FRAZER}/upload", data=form, files={"file": (name, data, "text/csv")}, follow_redirects=False)
    assert r.status_code == 303, r.text[:300]


def unit(db, n=31):
    u = Unit(unit_id=f"U-9{n:03d}", unit_type=UnitType.car, business_line=BusinessLine.car, vin_serial=f.vin(n), year=2015,
             make="TESTMAKE", model="TESTMODEL", status=UnitStatus.acquired)
    v = Vendor(name=f"Test Auction {n}")
    db.add_all([u, v]); db.flush()
    db.add(Purchase(purchase_id=f"PO-9{n:03d}", purchase_date=date(2029, 12, 1), purchaser="Test", vendor_id=v.id,
                    amount=D("3000.00"), shipping_cost=D("0.00"), other_fees=D("0.00"),
                    category=PurchaseCategory.auction_car_rto, unit_id=u.id, review_status=ReviewStatus.reviewed))
    db.flush()
    return u


def snapshot(client, down="0", stock=STOCK, n=31, extra_rows=()):
    rows = [f.customer_nov8(**{"Stock #": stock, "Vehicle VIN": f.vin(n), "Sale Date": "01/01/30", "Down Payment": down,
                               "Payment Amt": "150", "Pay Schedule": "WEEKLY"}), *extra_rows]
    up(client, f.customers_nov8_csv(rows), "customer-balances.csv", export_date="2030-01-02")


def pay(sid, day, desc="PayMyCar (CC)", amount="150.00"):
    return f.payment(**{"Sequential ID": sid, "Transaction Date": day, "Stock": STOCK, "Amount": amount,
                        "Applied to Contract": amount, "Description": desc, "VIN": f.vin(31), "Sale Date": "01/01/30",
                        "Date Entered": day})


JAN_FEB = [pay(str(6000 + i), d) for i, d in enumerate(
    ["01/07/30", "01/14/30", "01/21/30", "01/28/30", "02/04/30", "02/11/30", "02/18/30", "02/25/30"])]


def test_a_missing_export_window_is_a_gap_and_withholds_the_estimate(admin_client, db):
    u = unit(db); db.commit()
    snapshot(admin_client)
    up(admin_client, f.payments_csv(JAN_FEB), "Payments_2030-01-01-through-2030-02-28.csv")
    up(admin_client, f.payments_csv([pay("6100", "04/25/30")]), "Payments_2030-04-22-through-2030-04-28.csv")
    t = trace_unit(db, u.id, date(2030, 4, 25))
    assert any("2030-03-01 to 2030-04-21" in r for r in t.payback_reasons), t.payback_reasons
    assert t.lifetime_payback == "unknown" and t.break_even is None


def test_a_declared_period_with_quiet_last_days_is_still_covered(admin_client, db):
    u = unit(db); db.commit()
    snapshot(admin_client)
    up(admin_client, f.payments_csv(JAN_FEB), "Payments_2030-01-01-through-2030-02-28.csv")     # last payment Feb 25
    t = trace_unit(db, u.id, date(2030, 2, 28))
    assert t.payback_reasons == [], t.payback_reasons
    assert t.proposed_receipts.coverage_end == date(2030, 2, 28)
    assert t.break_even is not None and t.break_even.status == "estimated"


def test_a_reported_down_payment_must_be_in_the_history(admin_client, db):
    u = unit(db); db.commit()
    snapshot(admin_client, down="500")
    up(admin_client, f.payments_csv(JAN_FEB), "Payments_2030-01-01-through-2030-02-28.csv")
    t = trace_unit(db, u.id, date(2030, 2, 28))
    assert any("down payment of 500.00" in r and "DEC-37" in r for r in t.payback_reasons)
    assert t.break_even is None and t.lifetime_payback == "unknown"


def test_a_down_payment_entry_completes_the_history(admin_client, db):
    u = unit(db); db.commit()
    snapshot(admin_client, down="500")
    rows = [pay("5999", "01/01/30", desc="Down Payment", amount="500.00"), *JAN_FEB]
    up(admin_client, f.payments_csv(rows), "Payments_2030-01-01-through-2030-02-28.csv")
    t = trace_unit(db, u.id, date(2030, 2, 28))
    assert t.payback_reasons == [], t.payback_reasons
    assert t.confirmed_receipts == D("1700.00")


def test_another_stocks_vin_conflict_is_not_this_units_warning(admin_client, db):
    mine, other = unit(db, 31), unit(db, 32)
    db.commit()
    up(admin_client, f.vehicles_csv([f.vehicle(**{"Stock #": STOCK, "Vehicle VIN": f.vin(31)}),
                                     f.vehicle(**{"Stock #": "30002", "Vehicle VIN": f.vin(32)})]), "vehicles.csv",
       export_date="2030-01-02")
    # The balance list names stock 30002 with a different VIN: that stock now carries two VINs.
    snapshot(admin_client, extra_rows=[f.customer_nov8(**{"Stock #": "30002", "Vehicle VIN": f.vin(33)})])
    codes = lambda t: {fl.code for fl in t.flags}
    assert "frazer_vin_conflict" not in codes(trace_unit(db, mine.id, date(2030, 2, 28)))
    t = trace_unit(db, other.id, date(2030, 2, 28))
    assert "frazer_vin_conflict" in codes(t) and t.match.status == "ambiguous"
