"""
Unit cash trace (read-only service). The Terrain case mirrors the shape of the first real trace
(U-0569, 2026-11-16): amounts and dates as traced, every name and VIN invented.
"""
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.models.enums import (BusinessLine, PurchaseCategory, ReviewStatus, TransactionType, UnitStatus,
                              UnitType, UserRole)
from app.models.frazer_intake import FrazerSourceRow, FrazerUpload
from app.models.purchase import Purchase
from app.models.transaction import Transaction
from app.models.unit import Unit
from app.models.vendor import Vendor
from app.services import user_service
from app.services.unit_cash_trace import trace_unit

AS_OF = date(2026, 11, 16)
D = Decimal
TAG = "68453"
FAKE_VIN = "TSTVIN000000" + TAG          # 17 characters, invented; ends in the tag
STOCK = "10022"

TERRAIN_PARTS = [("2026-01-23", "101.84"), ("2026-01-23", "129.32"), ("2026-02-13", "37.00"), ("2026-02-13", "66.42"),
                 ("2026-02-19", "52.57"), ("2026-02-25", "21.03"), ("2026-02-27", "50.91"), ("2026-03-04", "133.83"),
                 ("2026-05-21", "80.18")]


# --- builders -----------------------------------------------------------------------------------------------------------

@pytest.fixture
def ctx(db):
    user = user_service.create_user(db, username="tracer", display_name="Tracer", role=UserRole.admin,
                                    password="a-long-test-password", must_change_password=False)
    vendor = Vendor(name="Test Auction")
    db.add(vendor)
    db.flush()
    return {"db": db, "user": user, "vendor": vendor, "n": [0]}


def make_unit(ctx, **over) -> Unit:
    ctx["n"][0] += 1
    u = Unit(unit_id=f"U-T{ctx['n'][0]:03d}", unit_type=UnitType.car, business_line=BusinessLine.car,
             year=2010, make="GMC", model="Terrain", status=UnitStatus.acquired, **over)
    ctx["db"].add(u)
    ctx["db"].flush()
    return u


def buy(ctx, unit, day, amount, category=PurchaseCategory.parts_rto_car_wip, tag=TAG, with_transaction=True, **over):
    ctx["n"][0] += 1
    db = ctx["db"]
    p = Purchase(purchase_id=f"PO-T{ctx['n'][0]:04d}", purchase_date=date.fromisoformat(day), purchaser="Test",
                 vendor_id=ctx["vendor"].id, amount=D(amount), category=category, stock_number=tag,
                 unit_id=unit.id if unit else None, review_status=ReviewStatus.reviewed, **over)
    if with_transaction:      # the copy every purchase gets; it must never be counted as well
        t = Transaction(transaction_date=p.purchase_date, transaction_type=TransactionType.purchase,
                        business_line=BusinessLine.car, amount=D(amount), unit_id=unit.id if unit else None)
        db.add(t)
        db.flush()
        p.transaction_id = t.id
    db.add(p)
    db.flush()
    return p


def upload(ctx, upload_id, export_type, uploaded, start=None, end=None) -> FrazerUpload:
    up = FrazerUpload(upload_id=upload_id, export_type=export_type, parser_version="test", original_filename="x.csv",
                      stored_path="/dev/null", size_bytes=1, sha256=upload_id, status="parsed",
                      observed_coverage_start=start, observed_coverage_end=end,
                      uploaded_by_user_id=ctx["user"].id, uploaded_at=datetime.fromisoformat(uploaded))
    ctx["db"].add(up)
    ctx["db"].flush()
    return up


def row(ctx, up, record_type, identity, fields, entry_class=None, content=None):
    ctx["n"][0] += 1
    ctx["db"].add(FrazerSourceRow(upload_id=up.id, row_number=ctx["n"][0], record_type=record_type, identity=identity,
                                  content_hash=content or f"h-{identity}-{sorted(fields.items())}",
                                  entry_class=entry_class, raw_json={}, fields_json=fields))
    ctx["db"].flush()


def pay(sid, day, amount, contract="0.00", fees="0.00", stock=STOCK):
    return {"sequential_id": sid, "transaction_date": day, "stock": stock, "amount": amount, "description": "PayMyCar (CC)",
            "applied_contract": contract, "applied_interest": "0.00", "applied_fees": fees, "applied_pickup_note": "0.00",
            "applied_other_receivables": "0.00", "applied_repairs": "0.00", "applied_recurring_fees": "0.00",
            "last_name": "FAKE", "first_name": "TEST"}


def late_fee(sid, day, amount, stock=STOCK):
    f = pay(sid, day, amount, stock=stock)
    f["description"] = "Late Fee"
    return f


def contract(balance, received, fees_owed, stock=STOCK, vin=FAKE_VIN):
    return {"stock": stock, "vin": vin, "sale_date": "2026-04-23", "sales_price": "13749.83", "down_payment": "1500.00",
            "amount_financed": "12249.83", "total_payments_received": received, "contract_balance_received": "3209.50",
            "balance": balance, "principal_balance": balance, "fees_owed": fees_owed,
            "first_name": "TEST", "last_name": "FAKE"}


def vehicle(stock=STOCK, vin=FAKE_VIN, cost="3880.00"):
    return {"stock": stock, "vin": vin, "original_cost": cost, "total_cost": cost}


def terrain(ctx):
    """The traced Terrain: 1 acquisition + 9 parts, a Frazer contract, entries repeated across uploads."""
    u = make_unit(ctx, acquisition_cost=D("1984.00"))
    buy(ctx, u, "2026-01-22", "1984.00", PurchaseCategory.auction_car_rto)
    for day, amt in TERRAIN_PARTS:
        buy(ctx, u, day, amt)

    fu1 = upload(ctx, "FU-0001", "customer_balances", "2026-11-09T11:18:00")
    row(ctx, fu1, "customer_balance", STOCK, contract("10625.33", "1792.00", "50.00"))
    fu2 = upload(ctx, "FU-0002", "payments", "2026-11-09T11:19:00", date(2026, 11, 2), date(2026, 11, 7))
    row(ctx, fu2, "payment_entry", "1170", late_fee("1170", "2026-11-03", "50.00"), "fee_assessment")
    fu3 = upload(ctx, "FU-0003", "vehicles", "2026-11-09T11:29:00")
    row(ctx, fu3, "vehicle", STOCK, vehicle())

    fu5 = upload(ctx, "FU-0005", "customer_balances", "2026-11-16T11:36:41")
    row(ctx, fu5, "customer_balance", STOCK, contract("10540.33", "1877.00", "0.00"))
    fu6 = upload(ctx, "FU-0006", "payments", "2026-11-16T11:36:45", date(2026, 11, 2), date(2026, 11, 16))
    row(ctx, fu6, "payment_entry", "1170", late_fee("1170", "2026-11-03", "50.00"), "fee_assessment")
    row(ctx, fu6, "payment_entry", "1189", pay("1189", "2026-11-08", "45.00", fees="45.00"), "payment_entry")
    row(ctx, fu6, "payment_entry", "1216", pay("1216", "2026-11-13", "40.00", contract="35.00", fees="5.00"), "payment_entry")
    fu8 = upload(ctx, "FU-0008", "payments", "2026-11-16T12:00:00", date(2026, 11, 9), date(2026, 11, 16))
    row(ctx, fu8, "payment_entry", "1216", pay("1216", "2026-11-13", "40.00", contract="35.00", fees="5.00"), "payment_entry")
    # Another customer's entry in the same file must not be picked up.
    row(ctx, fu8, "payment_entry", "1300", pay("1300", "2026-11-14", "999.00", stock="10099"), "payment_entry")
    return u


def codes(trace):
    return {f.code for f in trace.flags}


# --- the Terrain --------------------------------------------------------------------------------------------------------

def test_terrain_recorded_costs_come_from_purchases_only(ctx):
    t = trace_unit(ctx["db"], terrain(ctx).id, AS_OF)
    c = t.recorded_costs
    assert c.acquisition == D("1984.00") and c.parts == D("673.10") and c.total == D("2657.10")
    assert len(c.lines) == 10
    # Neither the copy transactions nor units.acquisition_cost were added on top.
    assert "acquisition_cost_differs" not in codes(t)


def test_terrain_receipts_are_85_on_a_proposed_match_and_not_confirmed(ctx):
    t = trace_unit(ctx["db"], terrain(ctx).id, AS_OF)
    assert t.match.status == "proposed" and t.match.stock == STOCK and t.match.tags == [TAG]
    r = t.proposed_receipts
    assert r.total == D("85.00")
    assert r.applied == {"contract": D("35.00"), "interest": D("0.00"), "fees": D("50.00"), "other": D("0.00")}
    assert [e.sequential_id for e in r.entries] == ["1189", "1216"]
    assert t.confirmed_receipts is None              # a VIN ending is a lead; nothing is a confirmed receipt
    assert "match_proposed" in codes(t)


def test_each_entry_counts_once_however_many_uploads_repeat_it(ctx):
    t = trace_unit(ctx["db"], terrain(ctx).id, AS_OF)
    e1216 = next(e for e in t.proposed_receipts.entries if e.sequential_id == "1216")
    assert e1216.uploads == ["FU-0006", "FU-0008"]
    assert t.assessed_fees.entries[0].uploads == ["FU-0002", "FU-0006"]
    assert "repeated_entries" in codes(t) and t.conflicts == []


def test_fees_cumulative_payments_and_balances_stay_apart_from_receipts(ctx):
    t = trace_unit(ctx["db"], terrain(ctx).id, AS_OF)
    assert t.assessed_fees.total == D("50.00")
    rep = t.reported_by_frazer
    assert rep.upload_id == "FU-0005" and rep.snapshots_seen == 2
    assert rep.values["total_payments_received"] == D("1877.00")
    assert rep.values["down_payment"] == D("1500.00")
    assert rep.values["balance"] == D("10540.33") and rep.values["fees_owed"] == D("0.00")
    assert t.proposed_receipts.total == D("85.00")    # none of the above was added in
    assert t.frazer_vehicle_cost == D("3880.00") and "frazer_cost_differs" in codes(t)


def test_lifetime_payback_stays_unknown(ctx):
    t = trace_unit(ctx["db"], terrain(ctx).id, AS_OF)
    assert t.lifetime_payback == "unknown"
    text = " ".join(t.payback_reasons)
    assert "No exact full-VIN match" in text and "2026-11-02" in text and "DEC-37" in text
    assert {"history_starts", "no_labour", "no_receipts", "costs_blank"} <= codes(t)


def test_tracing_writes_nothing(ctx):
    db = ctx["db"]
    u = terrain(ctx)
    db.flush()
    before = (db.query(Purchase).count(), db.query(Transaction).count(), db.query(FrazerSourceRow).count())
    trace_unit(db, u.id, AS_OF)
    assert not db.new and not db.dirty and not db.deleted
    assert (db.query(Purchase).count(), db.query(Transaction).count(), db.query(FrazerSourceRow).count()) == before


# --- conflicts, leads and gaps ------------------------------------------------------------------------------------------

def test_conflicting_versions_are_flagged_listed_and_left_out(ctx):
    u = terrain(ctx)
    later = upload(ctx, "FU-0009", "payments", "2026-11-16T13:00:00", date(2026, 11, 2), date(2026, 11, 16))
    row(ctx, later, "payment_entry", "1189", pay("1189", "2026-11-08", "54.00", fees="54.00"), "payment_entry")
    t = trace_unit(ctx["db"], u.id, AS_OF)
    assert [(c.sequential_id, c.uploads, c.versions) for c in t.conflicts] == [("1189", ["FU-0006", "FU-0009"], 2)]
    assert t.proposed_receipts.total == D("40.00")          # 1216 only; 1189 is out until resolved
    assert "conflicting_versions" in codes(t)


def test_a_tag_shared_with_another_unit_is_ambiguous_and_uses_no_frazer_figures(ctx):
    u = terrain(ctx)
    other = make_unit(ctx)
    buy(ctx, other, "2026-03-01", "10.00")                   # same tag on a different unit
    t = trace_unit(ctx["db"], u.id, AS_OF)
    assert t.match.status == "ambiguous"
    assert t.proposed_receipts is None and t.reported_by_frazer is None and t.assessed_fees is None
    assert t.recorded_costs.total == D("2657.10")            # direct costs are unaffected
    assert "match_ambiguous" in codes(t)


def test_two_frazer_vins_ending_in_the_tag_are_ambiguous(ctx):
    u = terrain(ctx)
    up = upload(ctx, "FU-0010", "vehicles", "2026-11-16T14:00:00")
    row(ctx, up, "vehicle", "10500", vehicle(stock="10500", vin="TSTVIN999999" + TAG))
    t = trace_unit(ctx["db"], u.id, AS_OF)
    assert t.match.status == "ambiguous" and t.match.candidates == [STOCK, "10500"]


def test_no_five_character_tag_means_no_lead(ctx):
    u = make_unit(ctx)
    buy(ctx, u, "2026-02-01", "500.00", PurchaseCategory.auction_car_rto, tag="1234")
    t = trace_unit(ctx["db"], u.id, AS_OF)
    assert t.match.status == "none" and t.proposed_receipts is None
    assert "no_tag" in codes(t) and t.lifetime_payback == "unknown"


def test_blank_values_are_unknown_not_zero(ctx):
    u = terrain(ctx)
    up = upload(ctx, "FU-0011", "customer_balances", "2026-11-16T15:00:00")
    f = contract("10540.33", "", "0.00")
    row(ctx, up, "customer_balance", STOCK, f)
    t = trace_unit(ctx["db"], u.id, AS_OF)
    assert t.reported_by_frazer.values["total_payments_received"] is None


def test_recorded_shipping_and_fees_are_included_and_blanks_flagged(ctx):
    u = make_unit(ctx)
    buy(ctx, u, "2026-02-01", "1000.00", PurchaseCategory.auction_car_rto, tag="11111",
        shipping_cost=D("150.00"), other_fees=D("25.00"))
    t = trace_unit(ctx["db"], u.id, AS_OF)
    assert t.recorded_costs.total == D("1175.00") and "costs_blank" not in codes(t)


def test_as_of_leaves_out_later_purchases_entries_and_uploads(ctx):
    u = terrain(ctx)
    t = trace_unit(ctx["db"], u.id, date(2026, 11, 10))
    assert t.recorded_costs.total == D("2657.10")
    # On Nov 10 only FU-0002 (Nov 2-7) had been uploaded: it holds the late fee and no payment.
    assert t.proposed_receipts.total == D("0.00") and t.proposed_receipts.coverage_end == date(2026, 11, 7)
    assert t.assessed_fees.total == D("50.00")
    assert t.reported_by_frazer.upload_id == "FU-0001"       # the Nov 16 snapshot did not exist yet
    # An entry already uploaded but dated after as_of is left out too.
    up = upload(ctx, "FU-0012", "payments", "2026-11-12T09:00:00", date(2026, 11, 2), date(2026, 11, 12))
    row(ctx, up, "payment_entry", "1250", pay("1250", "2026-11-15", "60.00", contract="60.00"), "payment_entry")
    assert trace_unit(ctx["db"], u.id, date(2026, 11, 13)).proposed_receipts.total == D("0.00")
    assert trace_unit(ctx["db"], u.id, date(2026, 11, 15)).proposed_receipts.total == D("60.00")
    early = trace_unit(ctx["db"], u.id, date(2026, 2, 1))
    assert early.recorded_costs.total == D("2215.16")        # acquisition + the two Jan 23 parts


def test_a_unit_that_does_not_exist_is_refused(ctx):
    with pytest.raises(LookupError):
        trace_unit(ctx["db"], 987654, AS_OF)


# --- exact full-VIN path ------------------------------------------------------------------------------------------------

VIN2 = "TSTEXACT000077777"            # invented; a second vehicle, stock 20001
STOCK2 = "20001"


def corolla(ctx, sale_date="2026-11-02", vin=VIN2, blank_fees=False, contract_extra=None):
    """A unit with a full VIN, a Frazer contract sold on sale_date, and payments from Nov 2 to Nov 16."""
    u = make_unit(ctx, vin_serial=vin)
    fees = {} if blank_fees else {"shipping_cost": D("100.00"), "other_fees": D("20.00")}
    buy(ctx, u, "2026-10-01", "3000.00", PurchaseCategory.auction_car_rto, tag=None, **fees)
    buy(ctx, u, "2026-10-10", "250.00", tag=None, shipping_cost=D("0.00"), other_fees=D("0.00"))
    cb = upload(ctx, "FU-E01", "customer_balances", "2026-11-16T11:00:00")
    snap = contract("6000.00", "1200.00", "0.00", stock=STOCK2, vin=vin)
    snap["sale_date"] = sale_date
    snap["down_payment"] = "1000.00"         # taken on the sale day; it is entry 5001 below, Frazer's own "Down Payment" line
    snap.update(contract_extra or {})        # e.g. payment_amount / pay_schedule for the break-even tests
    row(ctx, cb, "customer_balance", STOCK2, snap)
    vh = upload(ctx, "FU-E02", "vehicles", "2026-11-16T11:01:00")
    row(ctx, vh, "vehicle", STOCK2, vehicle(stock=STOCK2, vin=vin, cost="3100.00"))
    pm = upload(ctx, "FU-E03", "payments", "2026-11-16T11:02:00", date(2026, 11, 2), date(2026, 11, 16))
    down = pay("5001", "2026-11-02", "1000.00", contract="1000.00", stock=STOCK2)
    down["description"] = "Down Payment"
    row(ctx, pm, "payment_entry", "5001", down, "payment_entry")
    row(ctx, pm, "payment_entry", "5002", pay("5002", "2026-11-09", "200.00", contract="195.00", fees="5.00", stock=STOCK2), "payment_entry")
    row(ctx, pm, "payment_entry", "5003", late_fee("5003", "2026-11-10", "25.00", stock=STOCK2), "fee_assessment")
    return u


def test_exact_vin_match_confirms_receipts_and_gives_payback_when_history_is_complete(ctx):
    t = trace_unit(ctx["db"], corolla(ctx).id, AS_OF)
    assert t.match.status == "exact" and t.match.stock == STOCK2 and "match_exact" in codes(t)
    assert t.confirmed_receipts == D("1200.00") == t.proposed_receipts.total
    assert t.recorded_costs.total == D("3370.00")
    assert t.payback_reasons == [] and t.lifetime_payback == D("-2170.00")
    # Fees and Frazer's own figures stay apart from receipts and costs.
    assert t.assessed_fees.total == D("25.00") and t.frazer_vehicle_cost == D("3100.00")
    assert t.reported_by_frazer.values["total_payments_received"] == D("1200.00")
    assert "history_starts" not in codes(t)


def test_exact_match_with_history_before_the_first_export_leaves_payback_unknown(ctx):
    t = trace_unit(ctx["db"], corolla(ctx, sale_date="2026-06-01").id, AS_OF)
    assert t.match.status == "exact" and t.confirmed_receipts == D("1200.00")
    assert t.lifetime_payback == "unknown" and "history_starts" in codes(t)
    assert any("before 2026-11-02" in r for r in t.payback_reasons)


def test_exact_match_with_blank_costs_or_a_stale_export_leaves_payback_unknown(ctx):
    u = corolla(ctx, blank_fees=True)
    t = trace_unit(ctx["db"], u.id, AS_OF)
    assert t.lifetime_payback == "unknown" and any("left blank" in r for r in t.payback_reasons)
    later = trace_unit(ctx["db"], u.id, date(2026, 11, 20))
    assert any("2026-11-16 to 2026-11-20" in r for r in later.payback_reasons)


def test_conflict_on_an_exact_match_leaves_payback_unknown(ctx):
    u = corolla(ctx)
    up = upload(ctx, "FU-E04", "payments", "2026-11-16T12:00:00", date(2026, 11, 9), date(2026, 11, 16))
    row(ctx, up, "payment_entry", "5002", pay("5002", "2026-11-09", "900.00", contract="900.00", stock=STOCK2), "payment_entry")
    t = trace_unit(ctx["db"], u.id, AS_OF)
    assert t.confirmed_receipts == D("1000.00") and t.lifetime_payback == "unknown"


def test_full_vin_on_two_frazer_stocks_is_ambiguous(ctx):
    u = corolla(ctx)
    up = upload(ctx, "FU-E05", "vehicles", "2026-11-16T13:00:00")
    row(ctx, up, "vehicle", "20002", vehicle(stock="20002", vin=VIN2))
    t = trace_unit(ctx["db"], u.id, AS_OF)
    assert t.match.status == "ambiguous" and t.match.candidates == [STOCK2, "20002"]
    assert t.confirmed_receipts is None and t.proposed_receipts is None and t.reported_by_frazer is None


def test_a_unit_vin_not_in_frazer_does_not_fall_back_to_the_suffix(ctx):
    terrain(ctx)                                             # stock 10022 ends in TAG
    u = make_unit(ctx, vin_serial="TSTOTHER0000" + TAG)      # same ending, different full VIN
    buy(ctx, u, "2026-02-01", "500.00", PurchaseCategory.auction_car_rto, tag="99999")
    t = trace_unit(ctx["db"], u.id, AS_OF)
    assert t.match.status == "none" and t.proposed_receipts is None


def test_a_suffix_lead_on_a_vehicle_another_unit_holds_by_full_vin_is_ambiguous(ctx):
    u = terrain(ctx)
    make_unit(ctx, vin_serial=FAKE_VIN)                      # another unit has the Terrain's full VIN
    t = trace_unit(ctx["db"], u.id, AS_OF)
    assert t.match.status == "ambiguous" and t.proposed_receipts is None
    assert "another unit already has that full VIN" in t.match.basis
