"""
Stage 1 stabilisation (audit 2026-12-05). Synthetic data only.
- Explicit $0.00 shipping / other fees is kept as zero; a blank stays unknown (Carbon F2 / A4).
- A purchase's own Transaction cannot be changed around the purchase (Carbon F2 / A5).
- Employees do not see a unit's acquisition cost on purchase pages (Carbon F2 / A6, Opus F-16); unknown is not $0.00 (Opus F-07).
"""
import re
from decimal import Decimal

from app.models.purchase import Purchase
from app.models.transaction import Transaction
from tests.test_purchase_workflow import make_unit, post_purchase, post_vehicle_purchase


def latest(db):
    db.expire_all()
    return db.query(Purchase).order_by(Purchase.id.desc()).first()


# --- explicit zero versus blank ------------------------------------------------------------------------------------

def test_explicit_zero_fees_are_stored_as_zero(admin_client, db):
    assert post_vehicle_purchase(admin_client, shipping_cost="0.00", other_fees="0").status_code == 303
    p = latest(db)
    assert p.shipping_cost == Decimal("0.00") and p.other_fees == Decimal("0.00")
    assert p.unit.acquisition_cost == Decimal("6500.00")


def test_blank_fees_stay_unknown(admin_client, db):
    assert post_vehicle_purchase(admin_client, shipping_cost="", other_fees="").status_code == 303
    p = latest(db)
    assert p.shipping_cost is None and p.other_fees is None
    assert p.unit.acquisition_cost == Decimal("6500.00")


def test_a_blank_parts_purchase_is_not_turned_into_zero(admin_client, db):
    assert post_purchase(admin_client).status_code == 303
    p = latest(db)
    assert p.shipping_cost is None and p.other_fees is None        # unknown, never inferred


def test_edit_form_shows_a_stored_zero_and_saving_keeps_it(admin_client, db):
    post_vehicle_purchase(admin_client, shipping_cost="0.00", other_fees="0.00")
    p = latest(db)
    page = admin_client.get(f"/purchases/{p.id}/edit").text
    assert re.search(r'name="shipping_cost"\s+value="0.00"', page) and re.search(r'name="other_fees"\s+value="0.00"', page)
    form = {"purchaser": p.purchaser, "purchase_date": p.purchase_date.isoformat(), "vendor": p.vendor.name, "amount": "6500.00",
            "category": p.category.value, "site_location": "Eunice", "stock_number": p.stock_number or "", "mileage": "",
            "description": "", "payment_source": "", "shipping_cost": "0.00", "other_fees": "0.00"}
    assert admin_client.post(f"/purchases/{p.id}/edit", data=form, follow_redirects=False).status_code == 303
    p = latest(db)
    assert p.shipping_cost == Decimal("0.00") and p.other_fees == Decimal("0.00")


# --- a purchase owns its transaction ---------------------------------------------------------------------------------

def _txn_form(t, **over):
    d = {"transaction_date": t.transaction_date.isoformat(), "transaction_type": t.transaction_type.value,
         "business_line": t.business_line.value, "amount": f"{t.amount:.2f}", "description": t.description or "",
         "revenue_stream": "", "category": t.category or "", "payment_method": t.payment_method or "",
         "payment_source": t.payment_source or "", "unit_id": str(t.unit_id or ""), "vendor_id": str(t.vendor_id or ""),
         "review_status": t.review_status.value if t.review_status else "pending"}
    d.update(over)
    return d


def test_a_purchase_transaction_amount_cannot_be_changed_on_the_transaction(admin_client, db):
    post_purchase(admin_client, amount="125.50")
    p = latest(db)
    admin_client.post(f"/purchases/{p.id}/reviewed", follow_redirects=False)
    t = db.get(Transaction, p.transaction_id)
    r = admin_client.post(f"/transactions/{t.id}/edit", data=_txn_form(t, amount="999.00"), follow_redirects=False)
    db.expire_all()
    assert db.get(Transaction, t.id).amount == Decimal("125.50")
    assert r.status_code == 400 and f"/purchases/{p.id}/edit" in r.text


def test_the_transaction_form_says_where_to_change_a_purchase(admin_client, db):
    post_purchase(admin_client)
    p = latest(db)
    page = admin_client.get(f"/transactions/{p.transaction_id}/edit").text
    assert f"/purchases/{p.id}/edit" in page and "purchase" in page.lower()


def test_fields_the_purchase_does_not_own_can_still_be_coded(admin_client, db):
    post_purchase(admin_client)
    p = latest(db)
    t = db.get(Transaction, p.transaction_id)
    r = admin_client.post(f"/transactions/{t.id}/edit", data=_txn_form(t, payment_method="card", coding_complete="1"),
                          follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    assert db.get(Transaction, t.id).coding_complete is True


def test_a_manual_transaction_is_still_fully_editable(admin_client, db):
    from datetime import date
    from app.models.enums import BusinessLine, TransactionType
    t = Transaction(transaction_date=date(2026, 9, 1), transaction_type=TransactionType.collection, business_line=BusinessLine.car,
                    amount=Decimal("10.00"))
    db.add(t); db.commit()
    r = admin_client.post(f"/transactions/{t.id}/edit", data=_txn_form(t, amount="12.00"), follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    assert db.get(Transaction, t.id).amount == Decimal("12.00")


# --- what an employee sees ---------------------------------------------------------------------------------------------

def test_employee_purchase_pages_do_not_show_the_units_acquisition_cost(admin_client, employee_client, db):
    post_vehicle_purchase(admin_client, shipping_cost="200.00", other_fees="75.00")
    p = latest(db)
    assert p.unit.acquisition_cost == Decimal("6775.00")
    page = employee_client.get(f"/purchases/{p.id}/edit").text
    assert "6775" not in page and "Acquisition Cost" not in page and f"/units/{p.unit.id}/edit" not in page
    assert "6775" not in employee_client.get("/purchases/").text
    admin = admin_client.get(f"/purchases/{p.id}/edit").text
    assert "6775.00" in admin and f"/units/{p.unit.id}/edit" in admin


def test_an_unknown_unit_cost_is_shown_as_unknown_not_zero(admin_client, db):
    u = make_unit(db, unit_id="U-0777")
    db.commit()
    post_purchase(admin_client, stock_number="U-0777")
    p = latest(db)
    assert p.unit_id == u.id and u.acquisition_cost is None
    page = admin_client.get(f"/purchases/{p.id}/edit").text
    assert "Acquisition Cost: Unknown" in page and "Acquisition Cost: $0.00" not in page
