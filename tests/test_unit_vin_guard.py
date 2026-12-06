"""
One car, one unit (Priority 1; salvaged in part from the unmerged fleet-honesty work, 2026-12-06): the manual unit form
refuses a VIN already on another unit, whatever the capitals or spaces, names that unit, saves nothing and keeps what was
typed. Before, an exact repeat crashed the save and a repeat in other capitals created a second unit for the same car.
Synthetic data only.
"""
from decimal import Decimal

from app.models.unit import Unit

VIN = "1FTFW1ET5DFC10312"


def unit_form(**o):
    data = {"unit_type": "car", "business_line": "car", "vin_serial": VIN, "year": "2013", "make": "Ford", "model": "F-150",
            "purchase_date": "2026-11-02", "purchase_source": "Synthetic auction", "acquisition_cost": "5200.00",
            "status": "acquired", "notes": "first"}
    data.update(o)
    return data


def test_a_repeated_vin_in_any_case_or_spacing_is_refused_naming_the_unit_and_keeping_the_input(client, db):
    assert client.post("/units/new", data=unit_form(), follow_redirects=False).status_code == 303
    first = db.query(Unit).one()
    for vin in (VIN, VIN.lower(), f"  {VIN}  ", VIN[:8] + VIN[8:].lower()):
        r = client.post("/units/new", data=unit_form(vin_serial=vin, make="Typed Make", notes="second try"), follow_redirects=False)
        assert r.status_code == 400, vin
        assert f"is already on {first.unit_id}" in r.text and "Nothing was saved" in r.text
        assert f'href="/units/{first.id}/edit"' in r.text
        assert 'value="Typed Make"' in r.text and "second try" in r.text          # what was typed is kept
    db.expire_all()
    assert db.query(Unit).count() == 1


def test_changing_a_vin_to_another_units_vin_is_refused_and_changes_nothing(client, db):
    client.post("/units/new", data=unit_form(), follow_redirects=False)
    client.post("/units/new", data=unit_form(vin_serial="2HGFC2F59JH512345", make="Honda", model="Civic"), follow_redirects=False)
    a, b = db.query(Unit).order_by(Unit.id).all()
    r = client.post(f"/units/{b.id}/edit", data=unit_form(vin_serial=VIN.lower(), make="Honda", model="Civic", notes="edited"),
                    follow_redirects=False)
    assert r.status_code == 400 and f"is already on {a.unit_id}" in r.text and "edited" in r.text
    db.expire_all()
    b = db.get(Unit, b.id)
    assert b.vin_serial == "2HGFC2F59JH512345" and (b.notes or "") != "edited"
    # keeping its own VIN (any case) is not a conflict with itself
    r = client.post(f"/units/{b.id}/edit", data=unit_form(vin_serial=" 2hgfc2f59jh512345 ", make="Honda", model="Civic"),
                    follow_redirects=False)
    assert r.status_code == 303


def test_a_unit_without_a_vin_and_a_new_vin_save_as_before_with_spaces_trimmed(client, db):
    assert client.post("/units/new", data=unit_form(vin_serial=""), follow_redirects=False).status_code == 303
    assert client.post("/units/new", data=unit_form(vin_serial=""), follow_redirects=False).status_code == 303   # two without VIN
    assert client.post("/units/new", data=unit_form(vin_serial=f" {VIN} "), follow_redirects=False).status_code == 303
    db.expire_all()
    assert db.query(Unit).count() == 3 and db.query(Unit).filter(Unit.vin_serial == VIN).count() == 1
    assert db.query(Unit).filter(Unit.vin_serial == VIN).one().acquisition_cost == Decimal("5200.00")
