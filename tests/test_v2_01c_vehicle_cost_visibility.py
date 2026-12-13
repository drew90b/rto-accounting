"""
Carbon V2-01C (CRITICAL_UNAUTHORIZED_DISCLOSURE) against REQ-SO-10: an employee sees no cost of a vehicle. A vehicle
purchase's amount and fees are its acquisition cost, so once saved they are shown to administrators only, on every page
an employee can open. Synthetic data only.
"""
from decimal import Decimal

from app.models.purchase import Purchase
from app.models.shop import ShopOrder
from tests.test_purchase_access import edit_data, last_purchase
from tests.test_purchase_workflow import post_purchase, post_vehicle_purchase
from tests.test_shop_parts import mkunit, order

SECRET = ("6500.00", "6,500", "200.00", "75.00", "6775.00")


def vehicle(client, db, **kw):
    assert post_vehicle_purchase(client, **kw).status_code == 303
    return last_purchase(db)


def leaks(text):
    return [s for s in SECRET if s in text]


def test_employee_list_and_edit_page_show_no_vehicle_cost_but_administrators_do(client, employee_client, db):
    p = vehicle(client, db)
    assert post_purchase(client, vendor="Parts Place", amount="125.50").status_code == 303   # an expense stays visible
    lst = employee_client.get("/purchases/").text
    assert leaks(lst) == [] and "Restricted to administrators" in lst and "125.50" in lst
    page = employee_client.get(f"/purchases/{p.id}/edit").text
    assert leaks(page) == [] and 'id="amount-restricted"' in page
    import re
    assert re.findall(r'name="(?:amount|shipping_cost|other_fees)"[^>]*value="([^"]*)"', page) == ["", "", ""]   # blank inputs
    admin_page = client.get(f"/purchases/{p.id}/edit").text
    assert "6500.00" in admin_page and 'name="amount"' in admin_page
    assert "6500.00" in client.get("/purchases/").text


def test_an_employee_save_with_blank_amounts_keeps_them_and_a_typed_figure_corrects_it(client, employee_client, db):
    """Blank keeps the recorded amount and fees (the employee can't see them); a typed figure is a correction, as the approved
    rule lets an employee correct a pending purchase."""
    p = vehicle(client, db)
    unit_cost, txn = p.unit.acquisition_cost, p.transaction.amount
    blank = edit_data(p, description="Keys in the office", amount="", shipping_cost="", other_fees="", vin=p.unit.vin_serial)
    assert employee_client.post(f"/purchases/{p.id}/edit", data=blank, follow_redirects=False).status_code == 303
    db.expire_all()
    q = db.get(Purchase, p.id)
    assert (q.amount, q.shipping_cost, q.other_fees) == (Decimal("6500.00"), Decimal("200.00"), Decimal("75.00"))
    assert q.transaction.amount == txn and q.unit.acquisition_cost == unit_cost and q.description == "Keys in the office"
    fix = edit_data(q, amount="7000.00", shipping_cost="", other_fees="", vin=q.unit.vin_serial)
    assert employee_client.post(f"/purchases/{p.id}/edit", data=fix, follow_redirects=False).status_code == 303
    db.expire_all()
    q = db.get(Purchase, p.id)
    assert (q.amount, q.shipping_cost, q.other_fees) == (Decimal("7000.00"), Decimal("200.00"), Decimal("75.00"))
    assert q.transaction.amount == Decimal("7275.00") and q.unit.acquisition_cost == Decimal("7275.00")
    page = employee_client.get(f"/purchases/{p.id}/edit").text
    assert "7000" not in page and "7275" not in page and leaks(page) == []


def test_history_hides_amount_changes_from_employees(client, employee_client, db):
    p = vehicle(client, db)
    r = client.post(f"/purchases/{p.id}/edit", data=edit_data(p, amount="6600.00", shipping_cost="200.00", other_fees="75.00",
                                                              vin=p.unit.vin_serial), follow_redirects=False)
    assert r.status_code == 303
    emp = employee_client.get(f"/purchases/{p.id}/edit").text
    assert "6600" not in emp and leaks(emp) == [] and "changed (restricted to administrators)" in emp
    assert "6600.00" in client.get(f"/purchases/{p.id}/edit").text


def test_administrator_edit_still_requires_an_amount(client, db):
    p = vehicle(client, db)
    data = edit_data(p, vin=p.unit.vin_serial)
    data.pop("amount")
    r = client.post(f"/purchases/{p.id}/edit", data=data, follow_redirects=False)
    assert r.status_code == 400 and "Amount is required" in r.text
    db.expire_all()
    assert db.get(Purchase, p.id).amount == Decimal("6500.00")


def test_shop_order_purchase_choices_omit_vehicle_cost_for_employees(client, employee_client, db):
    u = mkunit(db, 77)
    vehicle(client, db, vendor="TESTPARTS", stock_number="LOT-77", vin="1SYNTHV2O1C000077")
    order(employee_client, u)
    o = db.query(ShopOrder).order_by(ShopOrder.id.desc()).first()
    emp = employee_client.get(f"/shop/orders/{o.id}").text
    assert leaks(emp) == [] and "PO-" in emp
    assert "6775.00" in client.get(f"/shop/orders/{o.id}").text or "6500.00" in client.get(f"/shop/orders/{o.id}").text


def test_an_employee_can_still_enter_a_vehicle_purchase(employee_client, db):
    assert post_vehicle_purchase(employee_client, stock_number="LOT-88", vin="1SYNTHV2O1C000088").status_code == 303
    p = last_purchase(db)
    assert p.amount == Decimal("6500.00") and leaks(employee_client.get("/purchases/").text) == []
