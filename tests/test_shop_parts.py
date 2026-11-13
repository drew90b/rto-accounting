"""
Shop operations, slice 1: parts ordering, shipments and receiving (docs/specs/shop-operations-spec.md, AC-SO-01..09).
Everything goes through the real HTTP routes with a signed-in client; nothing is bypassed.
"""
import re
import secrets
from decimal import Decimal

import pytest

from app.models.enums import BusinessLine, UnitStatus, UnitType
from app.models.purchase import Purchase
from app.models.shop import ShopLocation, ShopOrder, ShopOrderLine, ShopReceipt, ShopShipment
from app.models.transaction import Transaction
from app.models.unit import Unit
from app.models.user import User
from app.models.vendor import Vendor
from app.services import shop_service as svc
from tests.test_vehicle_recon import mkpurchase, mkuser


def mkunit(db, n=1, status=UnitStatus.in_repair):
    u = Unit(unit_type=UnitType.car, business_line=BusinessLine.car, vin_serial=f"TESTVIN{n:010d}", year=2016, make="TESTMAKE",
             model=f"MODEL{n}", status=status, acquisition_cost=Decimal("4000.00"))
    db.add(u)
    db.flush()
    u.unit_id = f"U-{u.id:04d}"
    db.commit()
    return u


def mkbin(db, name="Bin B3"):
    admin = mkuser(db, "binadmin", "admin")
    loc = svc.add_location(db, admin, name)
    db.commit()
    return loc


def order(client, unit, description="Front brake rotor", quantity="2", vendor="TESTPARTS", ref="ORD-1001"):
    r = client.post(f"/shop/vehicles/{unit.id}/lines", follow_redirects=False,
                    data={"vendor": vendor, "description": description, "quantity": quantity, "order_reference": ref})
    assert r.status_code == 303, r.text
    return r


def token_for(client, line):
    page = client.get(f"/shop/lines/{line.id}/receive")
    assert page.status_code == 200
    m = re.search(r'name="token" value="([^"]+)"', page.text)
    # No form is offered when nothing is outstanding or no bin exists; a hand-made request is still tried against the server.
    return m.group(1) if m else secrets.token_urlsafe(24)


def receive(client, line, usable, location, token=None, **extra):
    data = {"token": token or token_for(client, line), "usable": str(usable), "location_id": str(location.id) if location else ""}
    data.update(extra)
    return client.post(f"/shop/lines/{line.id}/receive", data=data, follow_redirects=False)


def summary(client, unit):
    page = client.get(f"/shop/vehicles/{unit.id}").text
    return re.sub(r"\s+", " ", re.search(r'<p id="shop-summary">(.*?)</p>', page, re.S).group(1)), page


def financial_state(db):
    db.expire_all()
    return (
        [(p.id, p.amount, p.unit_id, p.transaction_id, p.review_status, p.updated_at) for p in db.query(Purchase).order_by(Purchase.id)],
        [(t.id, t.amount, t.unit_id) for t in db.query(Transaction).order_by(Transaction.id)],
        [(u.id, u.unit_id, u.vin_serial, u.status, u.acquisition_cost, u.repair_status, u.updated_at) for u in db.query(Unit).order_by(Unit.id)],
    )


# --- The acceptance flow (AC-SO-01, 02, 03, 06) --------------------------------------------------------------------

def test_order_two_receive_one_then_the_other_and_a_repeat_counts_once(employee_client, db):
    unit = mkunit(db)
    mkpurchase(db, "X", unit)
    b3 = mkbin(db)
    before = financial_state(db)

    order(employee_client, unit, quantity="2")
    line = db.query(ShopOrderLine).one()
    text, _ = summary(employee_client, unit)
    assert "2 still outstanding" in text

    first_token = token_for(employee_client, line)
    assert receive(employee_client, line, 1, b3, token=first_token).status_code == 303
    text, page = summary(employee_client, unit)
    assert "1 still outstanding" in text and "1 in Bin B3" in text
    assert "1 usable in <strong>Bin B3</strong>" in page

    # the same form sent again: nothing new, and the person is told so
    again = receive(employee_client, line, 1, b3, token=first_token)
    assert again.status_code == 303 and "already" in again.headers["location"]
    assert db.query(ShopReceipt).count() == 1
    text, _ = summary(employee_client, unit)
    assert "1 still outstanding" in text and "1 in Bin B3" in text

    assert receive(employee_client, line, 1, b3).status_code == 303
    text, page = summary(employee_client, unit)
    assert "Nothing outstanding" in text and "2 in Bin B3" in text
    assert "Receive</a>" not in page
    assert db.query(ShopReceipt).count() == 2

    # no expense, no vehicle, no status change (REQ-SO-01, REQ-SO-07)
    assert financial_state(db) == before
    assert db.query(Unit).count() == 1 and db.query(Unit).one().status == UnitStatus.in_repair


def test_receipt_records_who_from_the_session(employee_client, db):
    unit, b3 = mkunit(db), mkbin(db)
    order(employee_client, unit)
    line = db.query(ShopOrderLine).one()
    receive(employee_client, line, 1, b3, received_by_user_id="1")       # a forged field is ignored
    r = db.query(ShopReceipt).one()
    assert db.query(User).get(r.received_by_user_id).username == "testemployee"
    assert db.query(User).get(line.created_by_user_id).username == "testemployee"


# --- Orders across vehicles, shipments (AC-SO-04, 05) --------------------------------------------------------------

def test_one_order_holds_lines_for_two_vehicles(client, db):
    a, b = mkunit(db, 1), mkunit(db, 2)
    order(client, a, "Alternator", "1")
    order(client, b, "Wiper motor", "1")            # same vendor and reference: joins the order
    order(client, b, "Battery", "1", ref="")        # blank reference: its own order
    order(client, b, "Hose", "1", ref="")
    assert db.query(ShopOrder).count() == 3
    shared = db.query(ShopOrder).filter(ShopOrder.order_reference == "ORD-1001").one()
    assert {l.unit_id for l in shared.lines} == {a.id, b.id}
    page_a = client.get(f"/shop/vehicles/{a.id}").text
    assert "Alternator" in page_a and "Wiper motor" not in page_a
    order_page = client.get(f"/shop/orders/{shared.id}").text
    assert "Alternator" in order_page and "Wiper motor" in order_page
    assert db.query(Vendor).filter(Vendor.name == "TESTPARTS").count() == 1


def test_an_order_can_ship_in_pieces(client, db):
    unit, b3 = mkunit(db), mkbin(db)
    order(client, unit, quantity="3")
    line = db.query(ShopOrderLine).one()
    post = lambda **d: client.post(f"/shop/lines/{line.id}/shipments", data=d, follow_redirects=False)
    assert post(tracking="1Z999AA10123456784", expected_date="2026-11-18", quantity="2").status_code == 303
    assert post(tracking="https://track.example/abc", expected_date="2026-11-25", quantity="1").status_code == 303
    assert post(tracking="THIRD", expected_date="", quantity="1").status_code == 400       # all 3 are already in shipments
    assert db.query(ShopShipment).count() == 2
    page = client.get(f"/shop/vehicles/{unit.id}").text
    assert "Tracking 1Z999AA10123456784" in page and "expected Nov 18, 2026" in page
    assert 'href="https://track.example/abc"' in page and "expected Nov 25, 2026" in page
    assert "3 still outstanding" in page                                                    # shipped is not received
    # receiving against one of them
    s1 = db.query(ShopShipment).order_by(ShopShipment.id).first()
    assert receive(client, line, 2, b3, shipment_id=str(s1.id)).status_code == 303
    assert db.query(ShopReceipt).one().shipment_id == s1.id
    assert "1 still outstanding" in summary(client, unit)[0]


def test_a_javascript_link_is_never_rendered_as_a_link(client, db):
    unit = mkunit(db)
    order(client, unit)
    line = db.query(ShopOrderLine).one()
    client.post(f"/shop/lines/{line.id}/shipments", data={"tracking": "javascript:alert(1)", "quantity": "1"})
    assert 'href="javascript' not in client.get(f"/shop/vehicles/{unit.id}").text


# --- Receiving rules (AC-SO-08, DEC-SO-03) ------------------------------------------------------------------------

def test_receiving_more_than_outstanding_is_refused(client, db):
    unit, b3 = mkunit(db), mkbin(db)
    order(client, unit, quantity="2")
    line = db.query(ShopOrderLine).one()
    assert receive(client, line, 3, b3).status_code == 400
    assert receive(client, line, 1, None).status_code == 400            # usable needs a place
    assert receive(client, line, 0, None).status_code == 400            # nothing arrived
    assert receive(client, line, 1, b3, token="short").status_code == 400
    assert db.query(ShopReceipt).count() == 0
    receive(client, line, 2, b3)
    assert receive(client, line, 1, b3).status_code == 400              # nothing left
    assert db.query(ShopReceipt).count() == 1


def test_a_retired_bin_cannot_be_chosen_but_still_shows_what_it_holds(client, db):
    unit, b3 = mkunit(db), mkbin(db)
    order(client, unit, quantity="2")
    line = db.query(ShopOrderLine).one()
    receive(client, line, 1, b3)
    assert client.post(f"/shop/locations/{b3.id}/active", data={"active": "0"}, follow_redirects=False).status_code == 303
    assert receive(client, line, 1, b3).status_code == 400
    assert "1 in Bin B3" in summary(client, unit)[0]


def test_unusable_arrivals_are_shown_and_stay_outstanding(client, db):
    unit, _ = mkunit(db), mkbin(db)
    order(client, unit, quantity="2")
    line = db.query(ShopOrderLine).one()
    assert receive(client, line, 0, None, unusable="1", note="cracked").status_code == 303
    text, page = summary(client, unit)
    assert "2 still outstanding" in text and "1 arrived unusable" in page


def test_a_token_from_one_line_cannot_be_replayed_on_another(client, db):
    unit, b3 = mkunit(db), mkbin(db)
    order(client, unit, "Part A", "1")
    order(client, unit, "Part B", "1")
    a, b = db.query(ShopOrderLine).order_by(ShopOrderLine.id).all()
    t = token_for(client, a)
    receive(client, a, 1, b3, token=t)
    assert receive(client, b, 1, b3, token=t).status_code == 400
    assert db.query(ShopReceipt).count() == 1


# --- Corrections (AC-SO-09) ---------------------------------------------------------------------------------------

def test_void_and_cancel_keep_the_record_and_fix_the_count(client, db):
    unit, b3 = mkunit(db), mkbin(db)
    order(client, unit, quantity="2")
    line = db.query(ShopOrderLine).one()
    receive(client, line, 1, b3)
    r = db.query(ShopReceipt).one()
    assert client.post(f"/shop/receipts/{r.id}/void", data={"reason": ""}).status_code == 400      # a reason is required
    assert client.post(f"/shop/receipts/{r.id}/void", data={"reason": "wrong car"}, follow_redirects=False).status_code == 303
    text, page = summary(client, unit)
    assert "2 still outstanding" in text and "Bin B3" not in text
    assert "Voided receipt" in page and "wrong car" in page
    assert client.post(f"/shop/receipts/{r.id}/void", data={"reason": "again"}).status_code == 400

    receive(client, line, 1, b3)
    assert client.post(f"/shop/lines/{line.id}/cancel", data={"reason": "vendor out of stock"}, follow_redirects=False).status_code == 303
    text, page = summary(client, unit)
    assert "Nothing outstanding" in text and "1 cancelled" in page and "vendor out of stock" in page
    assert db.query(ShopReceipt).count() == 2 and db.query(ShopOrderLine).count() == 1


# --- Purchase link (REQ-SO-07) ------------------------------------------------------------------------------------

def test_linking_a_purchase_changes_nothing_on_the_purchase(employee_client, admin_client, db):
    unit = mkunit(db)
    mkpurchase(db, "X", unit, ref="PO-0001")
    mkpurchase(db, "Y", unit, ref="PO-0002")
    order(employee_client, unit)
    o = db.query(ShopOrder).one()
    before = financial_state(db)
    link = lambda c, ref: c.post(f"/shop/orders/{o.id}/purchase", data={"purchase_ref": ref}, follow_redirects=False)
    assert link(employee_client, "PO-9999").status_code == 400
    assert link(employee_client, "po-0001").status_code == 303
    db.expire_all()
    assert o.purchase.purchase_id == "PO-0001"
    assert "PO-0001" in employee_client.get(f"/shop/orders/{o.id}").text
    # changing or removing an existing link is a correction: administrator only
    assert link(employee_client, "PO-0002").status_code == 403
    assert employee_client.post(f"/shop/orders/{o.id}/purchase/remove").status_code == 403
    db.expire_all()
    assert o.purchase.purchase_id == "PO-0001"
    assert link(admin_client, "PO-0002").status_code == 303
    assert admin_client.post(f"/shop/orders/{o.id}/purchase/remove", follow_redirects=False).status_code == 303
    db.expire_all()
    assert o.purchase_id is None
    assert financial_state(db) == before


# --- Permissions (AC-SO-07) ---------------------------------------------------------------------------------------

def _setup_received(db):
    unit, b3 = mkunit(db), mkbin(db)
    admin = mkuser(db, "binadmin", "admin")
    line = svc.add_line(db, admin, unit, "TESTPARTS", "Front brake rotor", 2, "ORD-1")
    shipment = svc.add_shipment(db, admin, line, "TRK1", "2026-11-20", 2)
    receipt, _ = svc.receive(db, admin, line, "token-0123456789", 1, 0, b3.id)
    db.commit()
    return unit, b3, line, shipment, receipt


def test_signed_out_visitors_reach_nothing(anon_client, db):
    unit, b3, line, shipment, receipt = _setup_received(db)
    for p in ["/shop/", f"/shop/vehicles/{unit.id}", f"/shop/lines/{line.id}/receive", f"/shop/orders/{line.order_id}", "/shop/locations"]:
        r = anon_client.get(p, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/login"), p
    posts = [f"/shop/vehicles/{unit.id}/lines", f"/shop/lines/{line.id}/shipments", f"/shop/lines/{line.id}/receive",
             f"/shop/receipts/{receipt.id}/void", f"/shop/shipments/{shipment.id}/void", f"/shop/lines/{line.id}/cancel",
             f"/shop/orders/{line.order_id}/purchase", f"/shop/orders/{line.order_id}/purchase/remove", "/shop/locations",
             f"/shop/locations/{b3.id}/active"]
    for p in posts:
        r = anon_client.post(p, follow_redirects=False, data={"token": "another-token-0123", "usable": "1", "location_id": str(b3.id),
                                                              "reason": "x", "name": "Bin Z", "unit_id": str(unit.id)})
        assert r.status_code == 303 and r.headers["location"].startswith("/login"), p
    db.expire_all()
    assert db.query(ShopReceipt).count() == 1 and db.query(ShopReceipt).one().voided_at is None
    assert db.query(ShopLocation).count() == 1


def test_employee_cannot_void_cancel_or_manage_bins(employee_client, db):
    unit, b3, line, shipment, receipt = _setup_received(db)
    refused = [
        (f"/shop/receipts/{receipt.id}/void", {"reason": "x"}),
        (f"/shop/shipments/{shipment.id}/void", {"reason": "x", "unit_id": str(unit.id)}),
        (f"/shop/lines/{line.id}/cancel", {"reason": "x"}),
        ("/shop/locations", {"name": "Bin Z"}),
        (f"/shop/locations/{b3.id}/active", {"active": "0"}),
    ]
    for path, data in refused:
        assert employee_client.post(path, data=data).status_code == 403, path
    assert employee_client.get("/shop/locations").status_code == 403
    db.expire_all()
    r = db.query(ShopReceipt).one()
    assert r.voided_at is None and r.quantity_usable == 1
    assert db.query(ShopShipment).one().voided_at is None
    assert db.query(ShopOrderLine).one().quantity_cancelled == 0
    assert db.query(ShopLocation).one().active is True
    page = employee_client.get(f"/shop/vehicles/{unit.id}").text
    assert "Void receipt" not in page and "Cancel remaining" not in page
    assert "1 still outstanding" in page


def test_service_refuses_admin_actions_from_an_employee(db):
    unit, b3, line, shipment, receipt = _setup_received(db)
    emp = mkuser(db, "svcemployee", "employee")
    for call in (lambda: svc.void_receipt(db, emp, receipt, "x"), lambda: svc.void_shipment(db, emp, shipment, "x"),
                 lambda: svc.cancel_remaining(db, emp, line, "x"), lambda: svc.add_location(db, emp, "Bin Z"),
                 lambda: svc.set_location_active(db, emp, b3, False)):
        with pytest.raises(svc.NotAllowed):
            call()


def test_cross_origin_post_is_refused(employee_client, db):
    unit, b3, line, shipment, receipt = _setup_received(db)
    r = employee_client.post(f"/shop/lines/{line.id}/receive", headers={"Origin": "http://evil.example"},
                             data={"token": "another-token-0123", "usable": "1", "location_id": str(b3.id)})
    assert r.status_code == 403
    assert db.query(ShopReceipt).count() == 1


def test_employee_sees_identity_only(employee_client, db):
    unit = mkunit(db)
    home = employee_client.get("/shop/?q=testmake").text
    assert unit.unit_id in home and unit.vin_serial in home
    page = employee_client.get(f"/shop/vehicles/{unit.id}").text
    assert "4000" not in page and "4,000" not in page and "in_repair" not in page and "In Repair" not in page
    assert employee_client.get("/shop/vehicles/999999").status_code == 404


def test_parts_cannot_be_ordered_for_a_vehicle_that_does_not_exist(client, db):
    r = client.post("/shop/vehicles/424242/lines", data={"vendor": "V", "description": "D", "quantity": "1", "order_reference": ""})
    assert r.status_code == 404
    assert db.query(Unit).count() == 0 and db.query(ShopOrderLine).count() == 0 and db.query(Vendor).count() == 0


def test_bad_order_lines_are_refused(client, db):
    unit = mkunit(db)
    post = lambda **d: client.post(f"/shop/vehicles/{unit.id}/lines", data=d).status_code
    assert post(vendor="", description="D", quantity="1") == 400
    assert post(vendor="V", description="", quantity="1") == 400
    assert post(vendor="V", description="D", quantity="0") == 400
    assert post(vendor="V", description="D", quantity="1.5") == 400
    assert db.query(ShopOrderLine).count() == 0 and db.query(Vendor).count() == 0


def test_admin_pages_link_to_the_parts_page(client, db):
    unit = mkunit(db)
    assert f"/shop/vehicles/{unit.id}" in client.get(f"/units/{unit.id}/edit").text
    order(client, unit)
    assert unit.unit_id in client.get("/shop/").text       # listed under "waiting on parts"
