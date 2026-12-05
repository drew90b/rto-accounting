"""
Receiving option "Inside the intended vehicle" (docs/specs/shop-operations-spec.md REQ-SO-24, AC-SO-21..25).
The vehicle is the line's existing link; shelf/bin receiving is unchanged. Everything goes through the real routes.
"""
import re
import secrets

import pytest
from sqlalchemy.exc import IntegrityError

from app.models.shop import ShopOrderLine, ShopReceipt
from app.models.unit import Unit
from app.services import shop_service as svc
from tests.test_shop_parts import financial_state, mkbin, mkunit, order, receive, summary, token_for
from tests.test_shop_purchase_parts import buy
from tests.test_shop_readiness import HOME, mark
from tests.test_vehicle_recon import mkuser


def inside(client, line, usable, token=None, **extra):
    """Post the receive form with the "Inside the intended vehicle" choice."""
    data = {"token": token or token_for(client, line), "usable": str(usable), "location_id": svc.INSIDE_VEHICLE}
    data.update(extra)
    return client.post(f"/shop/lines/{line.id}/receive", data=data, follow_redirects=False)


def label(unit):
    return f"the vehicle ({unit.unit_id}, 2016 TESTMAKE MODEL1)"


# --- The option is offered, and works without any bins -------------------------------------------------------------

def test_the_receive_page_offers_the_option_with_the_vehicle_named(employee_client, db):
    unit = mkunit(db)
    order(employee_client, unit)
    line = db.query(ShopOrderLine).one()
    page = employee_client.get(f"/shop/lines/{line.id}/receive").text
    # The option text stays short so a phone's closed select does not clip it; the vehicle is named right under it.
    assert '<option value="vehicle" >Inside the intended vehicle</option>' in page
    assert f'id="intended-vehicle">Intended vehicle: <strong>{unit.unit_id}</strong> — 2016 TESTMAKE MODEL1' in page
    assert "No shelves or bins are set up yet" in page                        # still told, but the form is no longer blocked
    assert 'id="receive-form"' in page


def test_with_a_bin_both_choices_are_offered(employee_client, db):
    unit, _ = mkunit(db), mkbin(db)
    order(employee_client, unit)
    page = employee_client.get(f"/shop/lines/{db.query(ShopOrderLine).one().id}/receive").text
    assert 'value="vehicle"' in page and ">Bin B3</option>" in page and "No shelves or bins" not in page


def test_receiving_inside_the_vehicle_needs_no_bin_and_names_the_vehicle_everywhere(employee_client, db):
    unit = mkunit(db)
    before = financial_state(db)
    order(employee_client, unit, quantity="2")
    line = db.query(ShopOrderLine).one()
    assert inside(employee_client, line, 1).status_code == 303
    text, page = summary(employee_client, unit)
    assert "1 still outstanding" in text and f"1 in {label(unit)}" in text
    assert f"1 usable in <strong>{label(unit)}</strong>" in page
    assert f"1 usable into {label(unit)}" in re.sub(r"\s+", " ", page)         # the receipt history line
    receipt = db.query(ShopReceipt).one()
    assert (receipt.location_id, receipt.stored_inside_vehicle, receipt.quantity_usable) == (None, True, 1)
    assert receipt.received_by.username == "employee" or receipt.received_by_user_id
    assert financial_state(db) == before                                       # no expense, no vehicle or status change


def test_the_purchase_page_shows_the_vehicle_too(employee_client, db):
    unit = mkunit(db)
    buy(employee_client, unit, parts_track="1", part_quantity="2")
    line = db.query(ShopOrderLine).one()
    inside(employee_client, line, 2)
    purchase_id = line.source_purchase_id
    edit = employee_client.get(f"/purchases/{purchase_id}/edit").text
    assert f"2 in {label(unit)}" in edit and "Nothing outstanding" in edit


def test_shop_readiness_shows_the_vehicle_where_the_part_is(employee_client, db):
    unit = mkunit(db)
    order(employee_client, unit, quantity="2")
    line = db.query(ShopOrderLine).one()
    assert mark(employee_client, unit).status_code == 303
    inside(employee_client, line, 1)
    html = employee_client.get(HOME).text
    assert f"Received: 1 in <strong>{label(unit)}</strong>" in re.sub(r"\s+", " ", html)


# --- Shelf and bin receiving is unchanged --------------------------------------------------------------------------

def test_bin_receiving_still_works_and_can_be_mixed_with_the_vehicle(employee_client, db):
    unit, b3 = mkunit(db), mkbin(db)
    order(employee_client, unit, quantity="3")
    line = db.query(ShopOrderLine).one()
    assert receive(employee_client, line, 1, b3).status_code == 303
    assert inside(employee_client, line, 2).status_code == 303
    text, page = summary(employee_client, unit)
    assert "Nothing outstanding" in text and "1 in Bin B3" in text and f"2 in {label(unit)}" in text
    assert "1 usable in <strong>Bin B3</strong>" in page
    kinds = sorted((r.location_id is not None, r.stored_inside_vehicle) for r in db.query(ShopReceipt))
    assert kinds == [(False, True), (True, False)]


def test_a_bin_receipt_has_no_vehicle_flag(employee_client, db):
    unit, b3 = mkunit(db), mkbin(db)
    order(employee_client, unit)
    receive(employee_client, db.query(ShopOrderLine).one(), 1, b3)
    assert db.query(ShopReceipt).one().stored_inside_vehicle is False


# --- Refusals ------------------------------------------------------------------------------------------------------

def test_no_choice_is_still_refused_and_the_message_names_both_options(employee_client, db):
    unit, _ = mkunit(db), mkbin(db)
    order(employee_client, unit)
    line = db.query(ShopOrderLine).one()
    r = employee_client.post(f"/shop/lines/{line.id}/receive", data={"token": token_for(employee_client, line), "usable": "1",
                                                                       "location_id": ""}, follow_redirects=False)
    assert r.status_code == 400 and "inside the intended vehicle" in r.text
    assert db.query(ShopReceipt).count() == 0


def test_a_made_up_choice_is_refused(employee_client, db):
    unit = mkunit(db)
    order(employee_client, unit)
    line = db.query(ShopOrderLine).one()
    r = employee_client.post(f"/shop/lines/{line.id}/receive", data={"token": token_for(employee_client, line), "usable": "1",
                                                                       "location_id": "garage"}, follow_redirects=False)
    assert r.status_code == 400 and db.query(ShopReceipt).count() == 0


def test_the_option_needs_a_linked_vehicle(db, monkeypatch):
    """A line always has a vehicle in the database (unit_id is NOT NULL); the service still refuses if it is ever missing."""
    assert ShopOrderLine.__table__.c.unit_id.nullable is False
    user = mkuser(db, "recv", "employee")
    orphan = ShopOrderLine(order_id=1, unit_id=None, description="Wiper", quantity_ordered=1, quantity_cancelled=0,
                          created_by_user_id=user.id)
    monkeypatch.setattr(svc, "_lock_line", lambda _db, _id: orphan)
    with pytest.raises(svc.ShopError, match="no linked vehicle"):
        svc.receive(db, user, orphan, secrets.token_urlsafe(16), 1, 0, svc.INSIDE_VEHICLE)
    assert db.query(ShopReceipt).count() == 0


def test_a_repeat_of_the_same_form_counts_once(employee_client, db):
    unit = mkunit(db)
    order(employee_client, unit, quantity="2")
    line = db.query(ShopOrderLine).one()
    token = token_for(employee_client, line)
    assert inside(employee_client, line, 1, token=token).status_code == 303
    again = inside(employee_client, line, 1, token=token)
    assert again.status_code == 303 and "already" in again.headers["location"]
    assert db.query(ShopReceipt).count() == 1


def test_choosing_the_vehicle_for_unusable_parts_only_records_no_place(employee_client, db):
    unit = mkunit(db)
    order(employee_client, unit, quantity="2")
    line = db.query(ShopOrderLine).one()
    assert inside(employee_client, line, 0, unusable="1", note="cracked").status_code == 303
    receipt = db.query(ShopReceipt).one()
    assert (receipt.stored_inside_vehicle, receipt.location_id, receipt.quantity_usable, receipt.quantity_unusable) == (False, None, 0, 1)
    assert "2 still outstanding" in summary(employee_client, unit)[0]


def test_voiding_a_vehicle_receipt_puts_the_part_back_to_outstanding(admin_client, db):
    unit = mkunit(db)
    order(admin_client, unit, quantity="2")
    line = db.query(ShopOrderLine).one()
    inside(admin_client, line, 2)
    receipt = db.query(ShopReceipt).one()
    assert admin_client.post(f"/shop/receipts/{receipt.id}/void", data={"reason": "wrong car"}, follow_redirects=False).status_code == 303
    text, page = summary(admin_client, unit)
    assert "2 still outstanding" in text and "the vehicle" not in text
    assert "Voided receipt" in page


# --- The database refuses an impossible receipt --------------------------------------------------------------------

def _receipt(db, line, **kw):
    base = dict(line_id=line.id, quantity_usable=1, quantity_unusable=0, submission_token=secrets.token_urlsafe(16),
                received_by_user_id=line.created_by_user_id)
    base.update(kw)
    db.add(ShopReceipt(**base))
    db.flush()


def test_the_database_allows_one_place_and_refuses_the_rest(admin_client, db):
    unit, b3 = mkunit(db), mkbin(db)
    order(admin_client, unit, quantity="9")
    line = db.query(ShopOrderLine).one()
    _receipt(db, line, stored_inside_vehicle=True)                                   # inside the vehicle: fine
    _receipt(db, line, location_id=b3.id)                                            # a bin: fine
    for bad in (dict(stored_inside_vehicle=True, location_id=b3.id),                 # both places
                dict(stored_inside_vehicle=True, quantity_usable=0, quantity_unusable=1),   # vehicle with nothing usable
                dict()):                                                             # usable parts with no place at all
        with pytest.raises(IntegrityError):
            with db.begin_nested():
                _receipt(db, line, **bad)
    db.rollback()


def test_the_in_hand_button_says_location_not_bin(employee_client, db):
    """A part already in hand gets a confirm button on both pages; it now covers a bin or the vehicle."""
    unit = mkunit(db)
    buy(employee_client, unit, parts_track="1", parts_status="in_hand", part_quantity="2")
    line = db.query(ShopOrderLine).one()
    assert "Confirm quantity and location" in employee_client.get(f"/shop/vehicles/{unit.id}").text
    assert "Confirm quantity and location" in employee_client.get(f"/purchases/{line.source_purchase_id}/edit").text
    assert "quantity and bin" not in employee_client.get(f"/shop/vehicles/{unit.id}").text


def test_in_hand_wording_covers_the_vehicle_as_well_as_bins(employee_client, db):
    """The wording around a part already in hand no longer says it only goes to a bin."""
    unit = mkunit(db)
    buy(employee_client, unit, parts_track="1", parts_status="in_hand", part_quantity="2")
    assert mark(employee_client, unit).status_code == 303
    flat = lambda html: re.sub(r"\s+", " ", html)
    vehicle = flat(employee_client.get(f"/shop/vehicles/{unit.id}").text)
    assert "where they went (a shelf, a bin or inside the vehicle)" in vehicle and "and which bin" not in vehicle
    assert "in hand, not yet put away" in employee_client.get(HOME).text
    assert "not yet counted into a bin" not in employee_client.get(HOME).text
    form = flat(employee_client.get("/purchases/new").text)
    assert "where they went: a shelf, a bin or inside the vehicle" in form and "which shelf or bin" not in form
