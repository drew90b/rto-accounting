"""
Shop operations: a part bought on the normal purchase screen reaches Parts from the same save
(docs/specs/shop-operations-spec.md section 7, AC-SO-11..17). Everything goes through the real HTTP routes.
"""
import re
from decimal import Decimal

from sqlalchemy import func

from app.models.purchase import Purchase
from app.models.purchase_event import PurchaseEvent
from app.models.shop import ShopOrder, ShopOrderLine, ShopReceipt
from app.models.transaction import Transaction
from app.models.unit import Unit
from tests.test_shop_parts import financial_state, mkbin, mkunit, order, summary

PARTS = 'PARTS - "RTO" car parts (Repair)'



def refused(r):
    """A refused save re-shows the form (400) with the reason and what was typed; nothing is saved (D-APP-05)."""
    return r.status_code == 400 and "alert-error" in r.text

def form_token(client):
    return re.search(r'name="form_token" value="([^"]+)"', client.get("/purchases/new").text).group(1)


def buy(client, unit=None, token=None, **overrides):
    data = {"purchaser": "Tester", "purchase_date": "2026-11-13", "vendor": "TESTPARTS", "amount": "86.40", "category": PARTS,
            "site_location": "Eunice", "stock_number": unit.unit_id if unit else "", "description": "Front brake rotor",
            "payment_source": "Cash", "form_token": token or form_token(client)}
    data.update(overrides)
    return client.post("/purchases/new", data=data, follow_redirects=False)


def totals(db):
    db.expire_all()
    return (db.query(Purchase).count(), db.query(func.sum(Purchase.amount)).scalar(),
            db.query(Transaction).count(), db.query(func.sum(Transaction.amount)).scalar())


# --- The reported gap, and the fix ---------------------------------------------------------------------------------

def test_a_parts_purchase_without_tracking_stays_out_of_parts(employee_client, db):
    unit = mkunit(db)
    assert buy(employee_client, unit).status_code == 303
    assert db.query(Purchase).count() == 1 and db.query(ShopOrderLine).count() == 0
    assert "No parts have been ordered" in employee_client.get(f"/shop/vehicles/{unit.id}").text


def test_awaiting_delivery_creates_the_outstanding_line_in_the_same_save(employee_client, db):
    unit = mkunit(db)
    r = buy(employee_client, unit, parts_track="1", part_quantity="2")           # no parts_status sent: defaults to awaiting
    assert r.status_code == 303 and "/purchases/" in r.headers["location"]
    purchase, line = db.query(Purchase).one(), db.query(ShopOrderLine).one()
    assert (line.unit_id, line.description, line.quantity_ordered, line.fulfilment) == (unit.id, "Front brake rotor", 2, "delivery")
    assert line.source_purchase_id == purchase.id and line.order.purchase_id == purchase.id
    assert line.order.vendor_id == purchase.vendor_id
    text, page = summary(employee_client, unit)
    assert "2 still outstanding" in text and "Awaiting delivery." in page and "No tracking recorded yet" in page
    assert unit.unit_id in employee_client.get("/shop/").text                    # listed under vehicles waiting on parts
    # tracking and ETA are added later, from Parts
    assert employee_client.post(f"/shop/lines/{line.id}/shipments", follow_redirects=False,
                                data={"tracking": "TRK9", "expected_date": "2026-11-20", "quantity": "2"}).status_code == 303
    assert "expected Nov 20, 2026" in employee_client.get(f"/shop/vehicles/{unit.id}").text
    # the purchase page points back at the part
    edit = employee_client.get(f"/purchases/{purchase.id}/edit").text
    assert 'id="parts-card"' in edit and "2 awaiting delivery" in edit and 'name="parts_track"' not in edit
    ev = db.query(PurchaseEvent).filter(PurchaseEvent.purchase_id == purchase.id).first()
    assert "awaiting delivery" in ev.changes["parts_tracking"][1]


def test_already_in_hand_goes_to_the_receiving_step_for_quantity_and_bin(employee_client, db):
    unit, b3 = mkunit(db), mkbin(db)
    r = buy(employee_client, unit, parts_track="1", parts_status="in_hand", part_quantity="2", part_description="Wiper blade")
    line = db.query(ShopOrderLine).one()
    assert r.status_code == 303 and r.headers["location"].startswith(f"/shop/lines/{line.id}/receive")
    assert line.fulfilment == "in_hand" and db.query(ShopReceipt).count() == 0      # nothing is put away until someone confirms
    page = employee_client.get(f"/shop/lines/{line.id}/receive").text
    assert "Confirm part in hand" in page and 'name="usable" min="0" max="2" value="2"' in page
    vehicle = employee_client.get(f"/shop/vehicles/{unit.id}").text
    assert "Already in hand: 2 not put away yet" in vehicle and "Awaiting delivery." not in vehicle and "Add tracking" not in vehicle
    token = re.search(r'name="token" value="([^"]+)"', page).group(1)
    assert employee_client.post(f"/shop/lines/{line.id}/receive", follow_redirects=False,
                                data={"token": token, "usable": "2", "location_id": str(b3.id)}).status_code == 303
    text, _ = summary(employee_client, unit)
    assert "Nothing outstanding" in text and "2 in Bin B3" in text


# --- Saving twice (AC-SO-13, 14) -----------------------------------------------------------------------------------

def test_the_same_new_purchase_form_sent_twice_records_one_purchase_and_one_line(employee_client, db):
    unit = mkunit(db)
    token = form_token(employee_client)
    first = buy(employee_client, unit, token=token, parts_track="1", part_quantity="2")
    after_first = totals(db)
    assert after_first == (1, Decimal("86.40"), 1, Decimal("86.40"))
    again = buy(employee_client, unit, token=token, parts_track="1", part_quantity="2")
    assert again.status_code == 303 and "already" in again.headers["location"]
    assert totals(db) == after_first
    assert db.query(ShopOrderLine).count() == 1 and db.query(ShopOrder).count() == 1
    assert first.headers["location"].split("?")[0] == again.headers["location"].split("?")[0]


def test_saving_the_purchase_again_does_not_add_a_line_or_change_totals(employee_client, db):
    unit = mkunit(db)
    buy(employee_client, unit, parts_track="1", part_quantity="2")
    purchase = db.query(Purchase).one()
    before, state = totals(db), financial_state(db)
    for _ in range(2):          # the edit form saved twice, tracking fields forged back in
        r = employee_client.post(f"/purchases/{purchase.id}/edit", follow_redirects=False, data={
            "purchaser": "Tester", "purchase_date": "2026-11-13", "vendor": "TESTPARTS", "amount": "86.40", "category": PARTS,
            "site_location": "Eunice", "stock_number": unit.unit_id, "description": "Front brake rotor", "payment_source": "Cash",
            "parts_track": "1", "parts_status": "in_hand", "part_quantity": "5", "part_description": "Something else"})
        assert r.status_code == 303 and "error" not in r.headers["location"]
    assert totals(db) == before
    assert [(t[0], t[1]) for t in financial_state(db)[1]] == [(t[0], t[1]) for t in state[1]]
    line = db.query(ShopOrderLine).one()
    assert (line.description, line.quantity_ordered, line.fulfilment) == ("Front brake rotor", 2, "delivery")
    assert "2 still outstanding" in summary(employee_client, unit)[0]


def test_tracking_can_be_turned_on_later_from_the_purchase(employee_client, db):
    unit = mkunit(db)
    buy(employee_client, unit)
    purchase = db.query(Purchase).one()
    before = totals(db)
    assert 'name="parts_track"' in employee_client.get(f"/purchases/{purchase.id}/edit").text
    data = {"purchaser": "Tester", "purchase_date": "2026-11-13", "vendor": "TESTPARTS", "amount": "86.40", "category": PARTS,
            "site_location": "Eunice", "stock_number": unit.unit_id, "description": "Front brake rotor", "payment_source": "Cash",
            "parts_track": "1"}
    assert employee_client.post(f"/purchases/{purchase.id}/edit", data=data, follow_redirects=False).status_code == 303
    assert db.query(ShopOrderLine).one().source_purchase_id == purchase.id
    assert totals(db) == before


# --- Linking instead of duplicating (AC-SO-15) ---------------------------------------------------------------------

def test_a_part_already_ordered_in_parts_is_linked_not_listed_twice(employee_client, db):
    unit, other = mkunit(db, 1), mkunit(db, 2)
    order(employee_client, unit, "Front brake rotor", "2", ref="ORD-1001")            # entered in Parts first
    order(employee_client, other, "Alternator", "1", ref="ORD-1001")
    buy(employee_client, unit, parts_track="1", part_quantity="9", part_order_reference="ORD-1001")
    purchase = db.query(Purchase).one()
    assert db.query(ShopOrder).count() == 1 and db.query(ShopOrderLine).count() == 2
    line = db.query(ShopOrderLine).filter(ShopOrderLine.unit_id == unit.id).one()
    assert line.source_purchase_id == purchase.id and line.quantity_ordered == 2       # the Parts entry wins; nothing doubled
    assert line.order.purchase_id == purchase.id
    assert "2 still outstanding" in summary(employee_client, unit)[0]
    # a different part on the same order number joins that order as a new line
    buy(employee_client, unit, parts_track="1", part_description="Brake pads", part_order_reference="ORD-1001")
    assert db.query(ShopOrder).count() == 1 and db.query(ShopOrderLine).count() == 3
    assert db.query(ShopOrder).one().purchase_id == purchase.id                        # the first link is kept


# --- What stays out, and what is refused (AC-SO-16, 17) ------------------------------------------------------------

def test_an_ordinary_expense_never_reaches_parts(employee_client, db):
    unit = mkunit(db)
    r = buy(employee_client, unit, category="EXPENSE - General operating (Car)", parts_track="1")
    assert refused(r)
    assert totals(db)[0] == 0 and db.query(ShopOrderLine).count() == 0                 # refused before anything was saved
    assert buy(employee_client, unit, category="EXPENSE - General operating (Car)").status_code == 303
    assert totals(db)[0] == 1 and db.query(ShopOrderLine).count() == 0


def test_tracking_needs_a_vehicle_on_file_and_never_creates_one(employee_client, db):
    # rc.9 (Drew, D-APP-108): no vehicle on file no longer blocks the save. The purchase is saved unlinked, the part
    # is not listed in Parts until a vehicle is matched, and no vehicle record is ever created.
    r = buy(employee_client, None, stock_number="NOPE-1", parts_track="1")
    assert r.status_code == 303 and "part=pending" in r.headers["location"]
    r = buy(employee_client, None, parts_track="1")
    assert r.status_code == 303 and "part=pending" in r.headers["location"]
    assert db.query(Unit).count() == 0 and db.query(Purchase).count() == 2 and db.query(ShopOrderLine).count() == 0
    assert all(p.unit_id is None for p in db.query(Purchase).all())


def test_bad_quantity_or_missing_description_is_refused_before_saving(employee_client, db):
    unit = mkunit(db)
    assert refused(buy(employee_client, unit, parts_track="1", part_quantity="0"))
    assert refused(buy(employee_client, unit, parts_track="1", description="", part_description=""))
    assert db.query(Purchase).count() == 0 and db.query(Transaction).count() == 0


def test_the_form_offers_tracking_with_awaiting_delivery_preselected(employee_client, db):
    page = employee_client.get("/purchases/new").text
    assert 'name="parts_track"' in page
    assert re.search(r'name="parts_status" value="awaiting" checked', page)
    assert not re.search(r'name="parts_status" value="in_hand" checked', page)


def test_a_reviewed_purchase_cannot_start_tracking(admin_client, db):
    unit = mkunit(db)
    buy(admin_client, unit)
    purchase = db.query(Purchase).one()
    admin_client.post(f"/purchases/{purchase.id}/reviewed")
    r = admin_client.post(f"/purchases/{purchase.id}/edit", data={
        "purchaser": "Tester", "purchase_date": "2026-11-13", "vendor": "TESTPARTS", "amount": "86.40", "category": PARTS,
        "stock_number": unit.unit_id, "description": "Front brake rotor", "parts_track": "1"})
    assert r.status_code == 403 and db.query(ShopOrderLine).count() == 0


def test_no_vehicle_on_file_saves_with_a_clear_pending_notice(employee_client, db):
    """rc.9 (D-APP-108): replaces the old refusal. New purchase and edit both keep the save and say what is pending."""
    mkunit(db)
    r = buy(employee_client, None, stock_number="U-0042", parts_track="1")
    assert r.status_code == 303 and "part=pending" in r.headers["location"]
    page = employee_client.get(r.headers["location"]).text
    assert 'data-part-pending="1"' in page and "not listed in Parts yet" in page
    purchase = db.query(Purchase).one()
    r = employee_client.post(f"/purchases/{purchase.id}/edit", follow_redirects=False, data={
        "purchaser": "Changed", "purchase_date": "2026-11-13", "vendor": "TESTPARTS", "amount": "99.00", "category": PARTS,
        "stock_number": "U-0042", "description": "Front brake rotor", "payment_source": "Cash", "parts_track": "1"})
    assert r.status_code == 303 and "part=pending" in r.headers["location"]
    db.expire_all()
    assert purchase.purchaser == "Changed" and purchase.unit_id is None and db.query(ShopOrderLine).count() == 0


def test_the_stock_number_field_offers_vehicles_on_file(employee_client, db):
    """The browser suggestion list (which iPhone Safari never showed) was replaced by Choose vehicle (REQ-SO-20)."""
    unit = mkunit(db)
    page = employee_client.get("/purchases/new").text
    assert 'id="vp-open"' in page
    units = employee_client.get("/shop/units/picker").json()["units"]
    assert [(u["unit_number"], u["vehicle"]) for u in units] == [(unit.unit_id, "2016 TESTMAKE MODEL1")]
    assert "4000" not in page                       # identity only: no cost
