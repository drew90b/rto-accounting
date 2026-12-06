"""
C-01D (benchmark, 2026-12-06): a mistyped stock number must never pass as a vehicle link.

A parts purchase typed against "U-002" when the vehicle is U-0002 used to save unlinked under a plain "Purchase recorded",
could be marked reviewed, and left the vehicle's Unit Cash Trace short by its cost. Now the purchase and the typed stock
number are kept exactly as entered, the page says plainly that it is not linked, Reviewed is refused on every path until
the stock number is corrected or an administrator records that it stays unlinked, and nothing is guessed. Correcting
the stock number links the purchase and its cost counts once. Synthetic data only.
"""
from datetime import date
from decimal import Decimal

from app.models.enums import PurchaseEventAction, ReviewStatus
from app.models.purchase import Purchase
from app.models.purchase_event import PurchaseEvent
from app.models.transaction import Transaction
from app.models.unit import Unit
from app.services.unit_cash_trace import trace_unit
from tests.test_purchase_workflow import post_purchase, post_vehicle_purchase

AS_OF = date(2026, 12, 31)
PARTS = 'PARTS - "RTO" car parts (Repair)'


def vehicle(client, db):
    assert post_vehicle_purchase(client, stock_number="", vin="1FAFP42X1YF654321").status_code == 303
    db.expire_all()
    return db.query(Unit).order_by(Unit.id.desc()).first()


def typo_of(unit_id):
    """'U-0002' -> 'U-002': the benchmark's dropped zero."""
    return unit_id.replace("-0", "-", 1)


def last_purchase(db):
    db.expire_all()
    return db.query(Purchase).order_by(Purchase.id.desc()).first()


def parts_cost_on(db, unit):
    t = trace_unit(db, unit.id, AS_OF)
    return [ln for ln in t.recorded_costs.lines if ln.kind == "parts"], t.recorded_costs.parts


def edit(client, p, **changes):
    data = {"purchaser": p.purchaser, "purchase_date": p.purchase_date.isoformat(), "vendor": p.vendor.name,
            "amount": f"{p.amount:.2f}", "category": p.category.value, "site_location": p.site_location or "",
            "stock_number": p.stock_number or "", "mileage": "", "description": p.description or "",
            "shipping_cost": "", "other_fees": "", "payment_source": ""}
    data.update(changes)
    return client.post(f"/purchases/{p.id}/edit", data=data, follow_redirects=False)


def test_an_unmatched_stock_number_is_saved_as_typed_unlinked_and_never_reported_as_a_plain_success(admin_client, employee_client, db):
    unit = vehicle(admin_client, db)
    typo = typo_of(unit.unit_id)
    r = post_purchase(employee_client, stock_number=typo, amount="48.50", description="Brake rotor")
    assert r.status_code == 303 and "saved=1" in r.headers["location"] and "Purchase+recorded" not in r.headers["location"]
    p = last_purchase(db)
    assert p.stock_number == typo and p.unit_id is None and p.transaction.unit_id is None    # kept as typed; no guess
    assert p.amount == Decimal("48.50")

    page = employee_client.get(r.headers["location"]).text
    assert "Saved, but not linked to a vehicle" in page
    assert f"Stock number &#34;{typo}&#34; does not match any vehicle on file" in page or f'Stock number "{typo}" does not match' in page
    assert "Nothing was guessed" in page and "correct the Stock #" in page
    assert f"Linked to {unit.unit_id}" not in page
    assert "/keep-unlinked" not in page and "an administrator can record that it stays unlinked" in page   # employee
    assert "/keep-unlinked" in admin_client.get(f"/purchases/{p.id}/edit").text                         # administrator

    lines, parts = parts_cost_on(db, unit)
    assert lines == [] and parts == Decimal("0")     # not counted on any vehicle while unlinked


def test_reviewed_is_refused_on_every_path_while_the_stock_number_is_unresolved(admin_client, db):
    unit = vehicle(admin_client, db)
    post_purchase(admin_client, stock_number=typo_of(unit.unit_id), amount="48.50")
    p = last_purchase(db)

    for path in (f"/purchases/{p.id}/reviewed", f"/review/purchases/{p.id}/reviewed"):
        r = admin_client.post(path, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith(f"/purchases/{p.id}/edit?error=")
        assert "Not marked reviewed" in admin_client.get(r.headers["location"]).text
    p = last_purchase(db)
    assert p.review_status == ReviewStatus.pending and p.reviewed_by_user_id is None
    assert not db.query(PurchaseEvent).filter(PurchaseEvent.purchase_id == p.id,
                                              PurchaseEvent.action == PurchaseEventAction.reviewed).count()

    listing = admin_client.get("/purchases/").text
    assert "Not linked: matches no vehicle" in listing and f'action="/purchases/{p.id}/reviewed"' not in listing
    queue = admin_client.get("/review/").text
    assert "matches no vehicle: not linked" in queue and f'action="/review/purchases/{p.id}/reviewed"' not in queue
    edit_page = admin_client.get(f"/purchases/{p.id}/edit").text
    assert f'action="/purchases/{p.id}/reviewed"' not in edit_page and "be marked reviewed until the stock number below is resolved" in edit_page


def test_correcting_the_stock_number_links_the_purchase_and_counts_its_cost_exactly_once(admin_client, employee_client, db):
    unit = vehicle(admin_client, db)
    post_purchase(employee_client, stock_number=typo_of(unit.unit_id), amount="48.50", description="Brake rotor")
    p = last_purchase(db)
    txns_before = db.query(Transaction).count()

    r = edit(employee_client, p, stock_number=unit.unit_id)
    assert r.status_code == 303 and "msg=Purchase+updated" in r.headers["location"]
    p = last_purchase(db)
    assert p.unit_id == unit.id and p.transaction.unit_id == unit.id and p.stock_number == unit.unit_id
    lines, parts = parts_cost_on(db, unit)
    assert [ln.purchase_id for ln in lines] == [p.purchase_id] and parts == Decimal("48.50")

    # Saving again changes nothing and still counts it once; no second transaction is ever made.
    edit(employee_client, p, stock_number=unit.unit_id)
    lines, parts = parts_cost_on(db, unit)
    assert len(lines) == 1 and parts == Decimal("48.50")
    assert db.query(Transaction).count() == txns_before
    assert db.query(Purchase).filter(Purchase.unit_id == unit.id, Purchase.id == p.id).count() == 1

    # The correction is in the history, and the purchase can now be reviewed.
    edited = [e for e in p.events if e.action == PurchaseEventAction.edited]
    assert edited and edited[0].changes["stock_number"] == [typo_of(unit.unit_id), unit.unit_id]
    assert admin_client.post(f"/purchases/{p.id}/reviewed", follow_redirects=False).headers["location"] == "/purchases/?msg=Marked+reviewed"
    assert last_purchase(db).review_status == ReviewStatus.reviewed


def test_keeping_it_unlinked_needs_an_administrator_and_a_reason_and_covers_only_that_stock_number(admin_client, employee_client, db):
    post_purchase(employee_client, stock_number="SHOP", amount="12.00", description="Rags")
    p = last_purchase(db)

    assert employee_client.post(f"/purchases/{p.id}/keep-unlinked", data={"reason": "shop supply"}, follow_redirects=False).status_code == 403
    r = admin_client.post(f"/purchases/{p.id}/keep-unlinked", data={"reason": "  "}, follow_redirects=False)
    assert "error=" in r.headers["location"]
    p = last_purchase(db)
    assert not [e for e in p.events if e.action == PurchaseEventAction.kept_unlinked]

    r = admin_client.post(f"/purchases/{p.id}/keep-unlinked", data={"reason": "Shop supply, not for one car"}, follow_redirects=False)
    assert "msg=Recorded+as+not+linked" in r.headers["location"]
    p = last_purchase(db)
    assert p.stock_number == "SHOP" and p.unit_id is None                     # nothing else changed
    page = admin_client.get(f"/purchases/{p.id}/edit").text
    assert "recorded as staying unlinked by" in page and "Shop supply, not for one car" in page
    assert "Saved, but not linked" not in page and f'action="/purchases/{p.id}/reviewed"' in page
    assert admin_client.post(f"/purchases/{p.id}/reviewed", follow_redirects=False).headers["location"] == "/purchases/?msg=Marked+reviewed"

    # The record is for "SHOP" only: reopened and retyped as another unmatched number, the warning is back.
    assert admin_client.post(f"/purchases/{p.id}/reopen", data={"reason": "wrong stock number"}, follow_redirects=False).status_code == 303
    edit(admin_client, last_purchase(db), stock_number="U-003")
    p = last_purchase(db)
    assert p.stock_number == "U-003" and p.unit_id is None
    assert "Not marked reviewed" in admin_client.get(
        admin_client.post(f"/purchases/{p.id}/reviewed", follow_redirects=False).headers["location"]).text


def test_a_linked_purchase_is_never_left_linked_under_an_unmatched_stock_number(admin_client, db):
    unit = vehicle(admin_client, db)
    post_purchase(admin_client, stock_number=unit.unit_id, amount="30.00")
    p = last_purchase(db)
    assert p.unit_id == unit.id

    r = edit(admin_client, p, stock_number="U-9999", amount="31.00")
    assert "error=" in r.headers["location"]
    assert "does not match any vehicle on file" in admin_client.get(r.headers["location"]).text
    p = last_purchase(db)
    assert (p.stock_number, p.unit_id, p.amount) == (unit.unit_id, unit.id, Decimal("30.00"))      # nothing saved


def test_blank_and_matching_stock_numbers_and_vehicle_purchases_behave_as_before(admin_client, db):
    unit = vehicle(admin_client, db)
    vp = last_purchase(db)
    assert vp.unit_id == unit.id and "Not linked to a vehicle" not in admin_client.get(f"/purchases/{vp.id}/edit").text

    r = post_purchase(admin_client, stock_number="")
    assert r.headers["location"].endswith("msg=Purchase+recorded")
    r = post_purchase(admin_client, stock_number=f" {unit.unit_id.lower()} ")      # exact match, ignoring case and spaces
    assert r.headers["location"].endswith("msg=Purchase+recorded") and last_purchase(db).unit_id == unit.id

    # A new vehicle purchase with its own lot number still creates its vehicle; that is not an unmatched link.
    r = post_vehicle_purchase(admin_client, stock_number="LOT-77", vin="1FAFP42X1YF777777")
    assert r.headers["location"].endswith("msg=Purchase+recorded") and last_purchase(db).unit_id is not None


def test_an_already_reviewed_unlinked_purchase_is_shown_as_unresolved_and_viewing_it_writes_nothing(admin_client, db):
    post_purchase(admin_client, stock_number="10002", amount="20.00")
    p = last_purchase(db)
    p.review_status = ReviewStatus.reviewed            # as historical rows were, before this check existed
    db.commit()
    events = db.query(PurchaseEvent).count()
    page = admin_client.get(f"/purchases/{p.id}/edit").text
    assert "Not linked to a vehicle" in page and "It was reviewed while not linked" in page
    assert db.query(PurchaseEvent).count() == events and last_purchase(db).review_status == ReviewStatus.reviewed
