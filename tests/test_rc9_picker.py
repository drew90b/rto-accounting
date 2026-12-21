"""
rc.9 (Drew, D-APP-108): the purchase vehicle picker includes Frazer's latest vehicle list; forgiving search; a
vehicle that isn't on file saves as "Unlinked — needs vehicle match" (also with "list it in Parts"), never a hard block,
and never creates a vehicle record. Everything goes through the real HTTP routes.
"""
from app.models.frazer_intake import FrazerSourceRow, FrazerUpload
from app.models.purchase import Purchase
from app.models.shop import ShopOrderLine
from app.models.unit import Unit
from tests.test_shop_purchase_parts import PARTS, buy
from tests.test_shop_parts import mkunit

ACURA = {"stock": "10155", "last6_vin": "021434", "vin": "5J8TB3H59HL021434", "year": 2017, "make": "ACURA", "model": "RDX",
         "purchase_date": "2026-12-10", "total_cost": "0.00", "original_cost": "0.00", "floor_plan:Floor Plan Principal Owed": "9999.00"}


def frazer(db, *vehicles, admin_id=None):
    from app.models.user import User
    uid = admin_id or db.query(User).order_by(User.id).first().id
    up = FrazerUpload(export_type="vehicles", parser_version="t", original_filename="v.csv", stored_path="/dev/null",
                      size_bytes=1, sha256="0" * 64, status="parsed", row_count=len(vehicles), uploaded_by_user_id=uid)
    db.add(up); db.flush()
    for n, v in enumerate(vehicles, 2):
        db.add(FrazerSourceRow(upload_id=up.id, row_number=n, record_type="vehicle", identity=v["stock"], content_hash=str(n) * 8,
                               raw_json=v, fields_json=v))
    db.flush()
    return up


def picker(client, q="", scope="wip"):
    r = client.get(f"/shop/units/picker?scope={scope}&q={q}")
    assert r.status_code == 200
    return r.json()["units"]


def test_frazer_only_vehicle_appears_with_drews_label(employee_client, db):
    frazer(db, ACURA)
    rows = picker(employee_client)
    acura = [u for u in rows if u.get("frazer_stock") == "10155"]
    assert len(acura) == 1
    assert acura[0]["label"] == "021434 — 2017 Acura RDX (#10155)"
    assert acura[0]["source"] == "frazer" and acura[0]["stock"] == "021434" and acura[0]["id"] is None


def test_picker_never_exposes_frazer_costs(employee_client, admin_client, db):
    frazer(db, ACURA)
    for c in (employee_client, admin_client):
        body = c.get("/shop/units/picker?scope=all&q=").text
        assert "9999" not in body and "total_cost" not in body and "floor_plan" not in body


def test_forgiving_search_on_every_identity_field(employee_client, db):
    frazer(db, ACURA)
    for q in ("021434", ":%20021434", "%20021434%20", "5J8TB3H59HL021434", "5j8tb3h59hl021434", "2017", "acura", "RDX",
              "10155", "acura%20rdx", ":%2010155"):
        assert any(u.get("frazer_stock") == "10155" for u in picker(employee_client, q)), q
    assert not any(u.get("frazer_stock") == "10155" for u in picker(employee_client, "honda"))


def test_app_vehicle_with_the_same_vin_is_shown_once_as_an_app_vehicle(employee_client, db):
    unit = mkunit(db)
    unit.vin_serial = "5J8TB3H59HL021434"; db.flush()
    frazer(db, ACURA)
    rows = [u for u in picker(employee_client, "021434", scope="all") if u.get("last6") == "021434"]
    assert len(rows) == 1 and rows[0]["source"] == "app" and rows[0]["id"] == unit.id
    assert rows[0]["label"].startswith("021434 — ") and "(#10155)" in rows[0]["label"]


def test_choosing_a_frazer_only_car_saves_unlinked_and_creates_no_vehicle(employee_client, db):
    frazer(db, ACURA)
    before = db.query(Unit).count()
    r = buy(employee_client, None, stock_number="021434")
    assert r.status_code == 303 and "saved=1" in r.headers["location"]
    db.expire_all()
    p = db.query(Purchase).one()
    assert p.unit_id is None and p.stock_number == "021434"
    assert db.query(Unit).count() == before                      # no vehicle record created (D-APP-108)
    page = employee_client.get(r.headers["location"]).text
    assert "not linked to a vehicle" in page.lower()


def test_list_in_parts_with_no_vehicle_on_file_no_longer_blocks(employee_client, db):
    frazer(db, ACURA)
    r = buy(employee_client, None, stock_number=": 021434", parts_track="1", part_quantity="1")
    assert r.status_code == 303, r.text[:300]
    assert "part=pending" in r.headers["location"]
    db.expire_all()
    p = db.query(Purchase).one()
    assert p.stock_number == "021434" and p.unit_id is None       # punctuation trimmed, never linked by last 6 alone
    assert db.query(ShopOrderLine).count() == 0                   # not listed in Parts until the vehicle is matched
    page = employee_client.get(r.headers["location"]).text
    assert 'data-part-pending="1"' in page and "Unlinked — needs vehicle match" in page


def test_list_in_parts_with_a_matching_vehicle_still_lists_the_part(employee_client, db):
    unit = mkunit(db)
    r = buy(employee_client, unit, parts_track="1", part_quantity="2")
    assert r.status_code == 303 and "part=pending" not in r.headers["location"]
    assert db.query(ShopOrderLine).count() == 1


def test_list_in_parts_still_refuses_a_non_parts_category(employee_client, db):
    from app.models.enums import PurchaseCategory as P
    other = next(c.value for c in P if not c.name.startswith("parts_") and not c.name.startswith("auction_"))
    r = buy(employee_client, None, stock_number="021434", parts_track="1", category=other)
    assert r.status_code == 400 and "Only a parts purchase can be tracked" in r.text
    assert db.query(Purchase).count() == 0


def test_match_stock_wording_matches_what_save_does(employee_client, db):
    r = employee_client.get("/purchases/match-stock?q=%3A%20999999&category=")
    d = r.json()
    assert d["status"] == "unmatched" and "Unlinked — needs vehicle match" in d["text"]
