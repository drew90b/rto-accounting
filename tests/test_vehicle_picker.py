"""
Choose vehicle picker on the purchase form (REQ-SO-20..23), ported 2026-12-06 from the uncommitted picker on
feature/shop-operations onto the exact-matching rules of D-APP-05. The picker only fills Stock #; the server decides.
Employees see vehicle identity only (REQ-SO-10 as approved; DEC-SO-14, showing them status, is still open).
Synthetic data only.
"""
from decimal import Decimal

from app.models.enums import BusinessLine, UnitStatus, UnitType
from app.models.purchase import Purchase
from app.models.shop import ShopOrderLine
from app.models.unit import Unit
from tests.test_purchase_workflow import post_purchase

PARTS = 'PARTS - "RTO" car parts (Repair)'


def mkunit(db, n, status=UnitStatus.acquired, cost="4000.00"):
    u = Unit(unit_type=UnitType.car, business_line=BusinessLine.car, vin_serial=f"1PICKER0000000{n:03d}", year=2014 + n,
             make="TESTMAKE", model=f"MODEL{n}", status=status, acquisition_cost=Decimal(cost))
    db.add(u)
    db.flush()
    u.unit_id = f"U-{u.id:04d}"
    db.commit()
    return u


def picker(client, **params):
    r = client.get("/shop/units/picker", params=params)
    assert r.status_code == 200
    return r.json()


def test_the_picker_lists_vehicles_in_progress_with_identity_only_for_employees(employee_client, admin_client, db):
    wip, waiting = mkunit(db, 1), mkunit(db, 2, UnitStatus.waiting_parts)
    sold, leased = mkunit(db, 3, UnitStatus.sold), mkunit(db, 4, UnitStatus.leased_rto_active)
    data = picker(employee_client)
    assert [u["unit_number"] for u in data["units"]] == [waiting.unit_id, wip.unit_id]           # outside WIP: not listed
    first = dict(data["units"][0])
    for k in ("source", "last6", "frazer_stock", "label"):        # rc.9 identity fields (D-APP-108)
        first.pop(k, None)
    assert first == {"id": waiting.id, "stock": waiting.unit_id, "unit_number": waiting.unit_id,
                     "vehicle": "2016 TESTMAKE MODEL2", "vin": waiting.vin_serial, "status": "", "in_progress": True}
    assert data["units"][0]["source"] == "app" and data["units"][0]["label"]
    assert "4000" not in employee_client.get("/shop/units/picker", params={"scope": "all"}).text   # never cost
    # an administrator also sees the status label
    assert picker(admin_client)["units"][0]["status"] == "Waiting parts"
    # search by unit number or VIN
    assert [u["id"] for u in picker(employee_client, q=wip.unit_id.lower())["units"]] == [wip.id]
    assert [u["id"] for u in picker(employee_client, q=waiting.vin_serial[-4:])["units"]] == [waiting.id]
    assert picker(employee_client, q=sold.unit_id)["units"] == []
    # Search all vehicles: everything on file, in progress first
    assert [u["id"] for u in picker(employee_client, scope="all")["units"]] == [waiting.id, wip.id, leased.id, sold.id]
    found = picker(employee_client, scope="all", q=sold.unit_id)["units"]
    assert [(u["id"], u["in_progress"]) for u in found] == [(sold.id, False)]
    assert picker(employee_client, scope="all", q="ZZZ-NOT-THERE") == {"units": [], "more": 0}


def test_the_picker_needs_a_sign_in(anon_client, db):
    r = anon_client.get("/shop/units/picker", follow_redirects=False)
    assert r.status_code in (303, 401) and "units" not in r.text


def test_a_picked_vehicle_outside_wip_takes_the_part_and_its_status_is_unchanged(employee_client, db):
    sold = mkunit(db, 1, UnitStatus.sold)
    stock = picker(employee_client, scope="all", q=sold.unit_id)["units"][0]["stock"]
    r = post_purchase(employee_client, stock_number=stock, category=PARTS, parts_track="1", part_description="Mirror")
    assert r.status_code == 303
    db.expire_all()
    line = db.query(ShopOrderLine).one()
    assert line.unit_id == sold.id and db.get(Unit, sold.id).status == UnitStatus.sold and db.query(Unit).count() == 1
    assert db.query(Purchase).one().unit_id == sold.id


def test_the_form_has_a_tappable_picker_and_no_browser_suggestion_list(employee_client, db):
    mkunit(db, 1)
    page = employee_client.get("/purchases/new").text
    assert 'id="vp-open"' in page and "Choose vehicle" in page and "Search all vehicles" in page
    assert 'list="unit-options"' not in page and '<datalist id="unit-options"' not in page
    assert "4000" not in page                                            # no cost on the form


def test_a_reviewed_purchase_shows_no_picker_action(admin_client, db):
    unit = mkunit(db, 1)
    post_purchase(admin_client, stock_number=unit.unit_id, category=PARTS)
    p = db.query(Purchase).one()
    admin_client.post(f"/purchases/{p.id}/reviewed", follow_redirects=False)
    page = admin_client.get(f"/purchases/{p.id}/edit").text
    assert "<fieldset disabled" in page          # the script hides Choose vehicle inside a disabled form
