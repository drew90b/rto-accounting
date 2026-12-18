"""
Codex QA CQ-005 (P1), completing V2-01C / REQ-SO-10: the receipt of a vehicle (auction) purchase shows that vehicle's
cost, so only administrators may open it: no link on the employee's page, and 403 on a direct download, for every
auction category, pending or reviewed, including receipts attached before the rule. Employees still submit those
receipts, and ordinary receipts stay available to them. Synthetic data only.
"""
import io

import pytest

from app.models.document import Document
from app.models.enums import PurchaseCategory
from app.models.purchase import Purchase
from tests.test_purchase_access import edit_data, last_purchase
from tests.test_purchase_workflow import post_purchase

INVOICE = b"%PDF-1.4 synthetic auction invoice: vehicle $7,312.43 shipping $245.11 fees $31.12 total $7,588.66"
AUCTION = [c.value for c in (PurchaseCategory.auction_car_rto, PurchaseCategory.auction_car_flip,
                             PurchaseCategory.auction_golf_cart_flip)]


def vehicle_with_receipt(client, category, n, content=INVOICE, name="invoice.pdf", mime="application/pdf"):
    data = {"purchaser": "Jane Doe", "purchase_date": "2026-09-10", "vendor": "Lakeland Auto Auction", "amount": "7312.43",
            "category": category, "site_location": "Eunice", "stock_number": f"LOT-{n}", "mileage": "82000",
            "description": "", "entered_by": "", "payment_source": "Cash", "shipping_cost": "245.11", "other_fees": "31.12",
            "vin": f"1SYNTHCQ005{n:06d}", "year": "2019", "make": "Ford", "model": "Fusion"}
    r = client.post("/purchases/new", data=data, files={"receipt": (name, io.BytesIO(content), mime)}, follow_redirects=False)
    assert r.status_code == 303, r.text[:300]


def receipt_of(db, purchase):
    db.expire_all()
    return (db.query(Document).filter(Document.linked_record_type == "purchase", Document.linked_record_id == purchase.id)
            .order_by(Document.id.desc()).first())


def dl(client, doc):
    return client.get(f"/documents/{doc.id}/download")


@pytest.mark.parametrize("category", AUCTION)
def test_an_auction_receipt_is_for_administrators_only_on_the_page_and_by_direct_link(client, employee_client, db, category):
    vehicle_with_receipt(client, category, AUCTION.index(category) + 1)
    p = last_purchase(db)
    doc = receipt_of(db, p)
    page = employee_client.get(f"/purchases/{p.id}/edit").text
    assert f"/documents/{doc.id}/download" not in page and "only administrators can open it" in page
    r = dl(employee_client, doc)
    assert r.status_code == 403 and b"7,312" not in r.content and b"PDF" not in r.content
    a = dl(client, doc)
    assert a.status_code == 200 and a.content == INVOICE and "no-store" in a.headers["cache-control"]
    assert f"/documents/{doc.id}/download" in client.get(f"/purchases/{p.id}/edit").text


def test_still_restricted_after_review(client, employee_client, db):
    vehicle_with_receipt(client, AUCTION[0], 11)
    p = last_purchase(db)
    assert client.post(f"/purchases/{p.id}/reviewed", follow_redirects=False).status_code == 303
    doc = receipt_of(db, p)
    assert dl(employee_client, doc).status_code == 403 and dl(client, doc).status_code == 200
    assert f"/documents/{doc.id}/download" not in employee_client.get(f"/purchases/{p.id}/edit").text


def test_a_receipt_attached_before_the_rule_is_covered(client, employee_client, db, tmp_path):
    vehicle_with_receipt(client, AUCTION[1], 12)
    p = last_purchase(db)
    old_file = tmp_path / "older.pdf"
    old_file.write_bytes(INVOICE)
    old = Document(linked_record_type="purchase", linked_record_id=p.id, file_path=str(old_file),
                   original_filename="older.pdf", uploaded_by="earlier")
    db.add(old)
    db.commit()
    assert dl(employee_client, old).status_code == 403 and dl(client, old).status_code == 200


def test_employees_still_submit_auction_receipts_new_and_on_a_pending_edit(client, employee_client, db):
    vehicle_with_receipt(employee_client, AUCTION[0], 21)
    p = last_purchase(db)
    first = receipt_of(db, p)
    assert first is not None and p.receipt_attached
    assert dl(employee_client, first).status_code == 403 and dl(client, first).content == INVOICE
    r = employee_client.post(f"/purchases/{p.id}/edit", data=edit_data(p, amount="", shipping_cost="", other_fees="",
                                                                       vin=p.unit.vin_serial),
                             files={"receipt": ("second.jpg", io.BytesIO(b"second page"), "image/jpeg")}, follow_redirects=False)
    assert r.status_code == 303
    second = receipt_of(db, p)
    assert second.id != first.id and second.original_filename == "second.jpg"
    assert dl(employee_client, second).status_code == 403 and dl(client, second).content == b"second page"
    assert "Receipt attached" in employee_client.get(f"/purchases/{p.id}/edit").text


def test_ordinary_receipts_stay_available_to_employees(employee_client, db):
    import io as _io
    r = employee_client.post("/purchases/new", data={"purchaser": "Jane Doe", "purchase_date": "2026-09-10", "vendor": "AutoZone",
                                                     "amount": "125.50", "category": 'PARTS - "RTO" car parts (Repair)',
                                                     "site_location": "Eunice", "stock_number": "", "mileage": "",
                                                     "description": "Brake pads", "entered_by": "", "payment_source": "Cash"},
                             files={"receipt": ("parts.jpg", _io.BytesIO(b"jpeg bytes"), "image/jpeg")}, follow_redirects=False)
    assert r.status_code == 303
    p = last_purchase(db)
    doc = receipt_of(db, p)
    assert dl(employee_client, doc).status_code == 200 and dl(employee_client, doc).content == b"jpeg bytes"
    assert f"/documents/{doc.id}/download" in employee_client.get(f"/purchases/{p.id}/edit").text


def test_the_rule_follows_the_purchase_category_at_download_time(client, employee_client, db):
    vehicle_with_receipt(client, AUCTION[0], 31)
    p = last_purchase(db)
    doc = receipt_of(db, p)
    assert dl(employee_client, doc).status_code == 403
    p.category = PurchaseCategory(PurchaseCategory('PARTS - "RTO" car parts (Repair)'))      # recategorized by an administrator
    db.commit()
    assert dl(employee_client, doc).status_code == 200
    p.category = PurchaseCategory.auction_car_flip
    db.commit()
    assert dl(employee_client, doc).status_code == 403


def test_a_receipt_whose_purchase_is_gone_is_refused_to_employees(client, employee_client, db, tmp_path):
    f = tmp_path / "orphan.pdf"
    f.write_bytes(INVOICE)
    orphan = Document(linked_record_type="purchase", linked_record_id=999999, file_path=str(f), original_filename="orphan.pdf",
                      uploaded_by="earlier")
    db.add(orphan)
    db.commit()
    assert dl(employee_client, orphan).status_code == 403 and dl(client, orphan).status_code == 200


def test_signed_out_visitors_get_nothing(anon_client, client, db):
    vehicle_with_receipt(client, AUCTION[0], 41)
    doc = receipt_of(db, last_purchase(db))
    r = anon_client.get(f"/documents/{doc.id}/download", follow_redirects=False)
    assert r.status_code in (303, 401) and INVOICE not in r.content


PRICED = "auction-invoice-total-7312.43.pdf"


@pytest.mark.parametrize("category", AUCTION)
def test_history_hides_a_price_bearing_receipt_name_from_employees_cq006(client, employee_client, db, category):
    """Codex CQ-006: the receipt's file name can carry the price; employees see only that a receipt was attached, before
    and after a replacement and after review, including events recorded before this rule. Administrators see the name."""
    n = 50 + AUCTION.index(category)
    vehicle_with_receipt(client, category, n, name="first.pdf")
    p = last_purchase(db)
    vin = p.unit.vin_serial

    def attach(name):
        r = client.post(f"/purchases/{p.id}/edit", data=edit_data(p, vin=vin, shipping_cost="245.11", other_fees="31.12"),
                        files={"receipt": (name, io.BytesIO(INVOICE), "application/pdf")}, follow_redirects=False)
        assert r.status_code == 303, r.text[:300]

    attach(PRICED)
    attach("plain.pdf")
    assert client.post(f"/purchases/{p.id}/reviewed", follow_redirects=False).status_code == 303
    emp = employee_client.get(f"/purchases/{p.id}/edit").text
    assert "7312" not in emp and PRICED not in emp and "plain.pdf" not in emp and "first.pdf" not in emp
    assert emp.count("receipt: attached (file name restricted to administrators)") == 3      # on create, then two replacements
    adm = client.get(f"/purchases/{p.id}/edit").text
    assert PRICED in adm and "plain.pdf" in adm


def test_an_ordinary_receipt_name_stays_visible_in_history(employee_client, db):
    r = employee_client.post("/purchases/new", data={"purchaser": "Jane Doe", "purchase_date": "2026-09-10", "vendor": "AutoZone",
                                                     "amount": "125.50", "category": 'PARTS - "RTO" car parts (Repair)',
                                                     "site_location": "Eunice", "stock_number": "", "mileage": "",
                                                     "description": "Brake pads", "entered_by": "", "payment_source": "Cash"},
                             follow_redirects=False)
    assert r.status_code == 303
    p = last_purchase(db)
    data = edit_data(p)
    assert employee_client.post(f"/purchases/{p.id}/edit", data=data, files={"receipt": ("brake-pads.jpg", io.BytesIO(b"j"), "image/jpeg")},
                                follow_redirects=False).status_code == 303
    assert "brake-pads.jpg" in employee_client.get(f"/purchases/{p.id}/edit").text
