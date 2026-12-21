"""
Shop operations, slice 1 (docs/specs/shop-operations-spec.md): parts order lines, shipments and receiving.

Writes only shop_* rows, plus a Vendor when a new vendor name is typed (the Purchases form's own find-or-create).
Never creates or changes a purchase, transaction or unit (REQ-SO-01, REQ-SO-07). The caller commits.
"""
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional

from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.enums import PurchaseCategory, UnitStatus
from app.models.purchase import Purchase
from app.models.shop import ShopLocation, ShopOrder, ShopOrderLine, ShopReceipt, ShopShipment, ShopShipmentLine
from app.models.unit import Unit
from app.models.user import User
from app.services.purchase_service import find_or_create_vendor

MAX_QUANTITY = 999


class ShopError(Exception):
    """A request that cannot be recorded; the message is shown to the person."""


class NotAllowed(ShopError):
    """Administrator-only action attempted by someone else."""


def _require_admin(user: User) -> None:
    if not user.is_admin:
        raise NotAllowed("Only an administrator can do that.")


def _whole(value, label: str, minimum: int) -> int:
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        raise ShopError(f"{label} must be a whole number.")
    if n < minimum or n > MAX_QUANTITY:
        raise ShopError(f"{label} must be between {minimum} and {MAX_QUANTITY}.")
    return n


def _reason(text: str) -> str:
    text = (text or "").strip()
    if not text:
        raise ShopError("A reason is required.")
    return text


# --- Reading -----------------------------------------------------------------------------------------------------

@dataclass
class LineView:
    line: ShopOrderLine
    usable: int = 0
    unusable: int = 0
    outstanding: int = 0
    stored: list = field(default_factory=list)        # [(place, usable units)], largest first; place is a bin or "the vehicle (…)"
    shipments: list = field(default_factory=list)     # [(ShopShipment, units of this line)], not voided
    open_shipments: list = field(default_factory=list)  # the same, minus shipments that have arrived (benchmark C-02B)
    shipped: int = 0
    receipts: list = field(default_factory=list)      # every receipt, including voided


def view_line(line: ShopOrderLine) -> LineView:
    v = LineView(line=line, receipts=list(line.receipts))
    by_place = {}
    for r in line.receipts:
        if r.voided_at is not None:
            continue
        v.usable += r.quantity_usable
        v.unusable += r.quantity_unusable
        if r.quantity_usable:
            by_place[r.place_label] = by_place.get(r.place_label, 0) + r.quantity_usable
    v.stored = sorted(by_place.items(), key=lambda kv: (-kv[1], kv[0]))
    v.outstanding = max(0, line.quantity_ordered - line.quantity_cancelled - v.usable)
    v.shipments = [(sl.shipment, sl.quantity) for sl in line.shipment_lines if sl.shipment.voided_at is None]
    v.shipped = sum(q for _, q in v.shipments)
    # A shipment has arrived once receipts recorded against it cover its quantity (usable or not: it arrived). Receipts
    # recorded without naming a shipment can't be assigned to one, so they close shipments only when everything shipped
    # has arrived. An arrived shipment's date must never make the part look late (C-02B, 2026-12-06).
    arrived = {}
    total_arrived = 0
    for r in line.receipts:
        if r.voided_at is None:
            n = r.quantity_usable + r.quantity_unusable
            total_arrived += n
            if r.shipment_id is not None:
                arrived[r.shipment_id] = arrived.get(r.shipment_id, 0) + n
    if total_arrived < v.shipped:
        v.open_shipments = [(s, q - arrived.get(s.id, 0)) for s, q in v.shipments if arrived.get(s.id, 0) < q]
    return v


def unit_lines(db: Session, unit: Unit) -> list:
    lines = db.query(ShopOrderLine).filter(ShopOrderLine.unit_id == unit.id).order_by(ShopOrderLine.id.desc()).all()
    views = [view_line(l) for l in lines]
    return sorted(views, key=lambda v: (v.outstanding == 0, -v.line.id))     # still missing first


def unit_summary(views: list) -> dict:
    stored = {}
    for v in views:
        for name, n in v.stored:
            stored[name] = stored.get(name, 0) + n
    return {
        "ordered": sum(v.line.quantity_ordered for v in views),
        "usable": sum(v.usable for v in views),
        "outstanding": sum(v.outstanding for v in views),
        "stored": sorted(stored.items()),
    }


def units_waiting(db: Session) -> list:
    """[(Unit, outstanding units)] for every vehicle with something still missing."""
    out = {}
    for line in db.query(ShopOrderLine).all():
        v = view_line(line)
        if v.outstanding:
            unit, n = out.get(line.unit_id, (line.unit, 0))
            out[line.unit_id] = (unit, n + v.outstanding)
    return sorted(out.values(), key=lambda t: (t[0].unit_id or "", t[0].id))


def search_units(db: Session, text: str, limit: int = 25) -> list:
    text = (text or "").strip()
    if not text:
        return []
    like = f"%{text.lower()}%"
    return (db.query(Unit)
            .filter(or_(func.lower(Unit.unit_id).like(like), func.lower(Unit.vin_serial).like(like),
                        func.lower(Unit.make).like(like), func.lower(Unit.model).like(like)))
            .order_by(Unit.id.desc()).limit(limit).all())


# Vehicles still being worked on (acquired, in inspection, in repair, waiting parts). Only these can be put on the
# Shop Readiness list.
IN_PROGRESS_STATUSES = (UnitStatus.acquired, UnitStatus.in_inspection, UnitStatus.in_repair, UnitStatus.waiting_parts)
STATUS_LABELS = {
    UnitStatus.acquired: "Acquired", UnitStatus.in_inspection: "In inspection", UnitStatus.in_repair: "In repair",
    UnitStatus.waiting_parts: "Waiting parts", UnitStatus.frontline_ready: "Frontline ready", UnitStatus.sold: "Sold",
    UnitStatus.leased_rto_active: "Leased / RTO active", UnitStatus.closed: "Closed",
    UnitStatus.returned_special_review: "Returned / special review",
}
PICKER_LIMIT = 50
VEHICLE_CATEGORIES_FOR_PICKER = (PurchaseCategory.auction_car_rto, PurchaseCategory.auction_car_flip, PurchaseCategory.auction_golf_cart_flip)


def picker_choice(unit: Unit, show_status: bool) -> dict:
    """
    What the purchase form's Choose vehicle picker shows of a unit: identity only, plus the status label for an
    administrator. Employees see identity only (REQ-SO-10, as approved; DEC-SO-14 is open). Never cost, customer or contract.
    """
    return {
        "id": unit.id,
        # What goes into Stock #: the unit number, or the full VIN for a unit that has none. Each matches exactly one unit.
        "stock": unit.unit_id or unit.vin_serial or "",
        "unit_number": unit.unit_id or "",
        "vehicle": " ".join(str(x) for x in (unit.year, unit.make, unit.model) if x),
        "vin": unit.vin_serial or "",
        "status": STATUS_LABELS.get(unit.status, "") if show_status else "",
        "in_progress": unit.status in IN_PROGRESS_STATUSES,
    }


IDENT_EDGE = " \t\r\n:;,.#-_/\\'\"()[]"


def clean_identifier(text: str) -> str:
    """A typed stock number or VIN with surrounding spaces and punctuation removed (": 021434" -> "021434"; rc.9, D-APP-108)."""
    return (text or "").strip().strip(IDENT_EDGE).strip()


def _last6(text) -> str:
    t = "".join(ch for ch in str(text or "") if ch.isalnum()).upper()
    return t[-6:] if len(t) >= 6 else ""


def frazer_vehicles(db: Session) -> list:
    """
    Identity of each vehicle in the newest parsed Frazer vehicles export (rc.9): stock, last 6 of the VIN, full VIN,
    year, make, model. Read-only. Frazer's cost and floor-plan fields are never returned.
    """
    from app.models.frazer_intake import FrazerSourceRow, FrazerUpload
    up = (db.query(FrazerUpload).filter(FrazerUpload.export_type == "vehicles", FrazerUpload.status == "parsed")
          .order_by(FrazerUpload.uploaded_at.desc(), FrazerUpload.id.desc()).first())
    if up is None:
        return []
    out = []
    for r in db.query(FrazerSourceRow).filter(FrazerSourceRow.upload_id == up.id).order_by(FrazerSourceRow.row_number):
        f = r.fields_json or {}
        vin = str(f.get("vin") or "").strip().upper()
        out.append({"frazer_stock": str(f.get("stock") or "").strip(), "last6": _last6(f.get("last6_vin") or vin),
                    "vin": vin if len(vin) == 17 else "", "year": str(f.get("year") or "").strip(),
                    "make": str(f.get("make") or "").strip(), "model": str(f.get("model") or "").strip(),
                    "purchase_date": str(f.get("purchase_date") or "")[:10]})
    return out


def unit_last6(db: Session, unit: Unit) -> str:
    """The last 6 of a unit's VIN: from its VIN, else from its acquisition purchase's stock number when that is 6 characters."""
    if _last6(unit.vin_serial):
        return _last6(unit.vin_serial)
    from app.models.purchase import Purchase
    p = (db.query(Purchase).filter(Purchase.unit_id == unit.id, Purchase.category.in_(VEHICLE_CATEGORIES_FOR_PICKER))
         .order_by(Purchase.id).first())
    sn = "".join(ch for ch in (p.stock_number or "") if ch.isalnum()).upper() if p else ""
    return sn if len(sn) == 6 else ""


def picker_label(last6: str, year, make, model, stock: str) -> str:
    """'021434 — 2017 Acura RDX (#10155)': last 6 first, then year, make and model, then the stock number (Drew, D-APP-108)."""
    vehicle = " ".join(x for x in (str(year or "").strip(), str(make or "").strip().title(), str(model or "").strip()) if x)
    head = last6 or "(no VIN)"
    return f"{head} — {vehicle or 'vehicle'}" + (f" (#{stock})" if stock else "")


def _matches(text: str, fields) -> bool:
    if not text:
        return True
    hay = " ".join(str(f or "") for f in fields).lower()
    return all(part in hay for part in text.lower().split())


def picker_units(db: Session, text: str = "", scope: str = "wip", show_status: bool = False) -> dict:
    """
    Vehicles for the purchase form's picker (rc.9, D-APP-108): the app's vehicles plus every vehicle in Frazer's newest
    vehicles export that the app does not have yet. Forgiving search: spaces and punctuation around the text are
    ignored, and each word matches the last 6 of the VIN, the full VIN, year, make, model, Frazer stock # or unit
    number. scope "wip": app vehicles in progress first; "all": every app vehicle. Frazer-only vehicles are always
    offered; choosing one puts its last 6 into Stock #, so the purchase is saved as "Unlinked — needs vehicle match"
    (no vehicle record is created). Identity only: never cost, customer or contract.
    """
    text = clean_identifier(text)
    q = db.query(Unit).filter(or_(Unit.unit_id.isnot(None), Unit.vin_serial.isnot(None)))
    if scope != "all":
        q = q.filter(Unit.status.in_(IN_PROGRESS_STATUSES))
    units = q.order_by(Unit.id.desc()).all()
    units.sort(key=lambda u: u.status not in IN_PROGRESS_STATUSES)
    fz = frazer_vehicles(db)
    by_last6 = {}
    for v in fz:
        if v["last6"]:
            by_last6.setdefault(v["last6"], []).append(v)
    choices, app_last6 = [], set()
    for u in units:
        l6 = unit_last6(db, u)
        app_last6.add(l6)
        fzm = by_last6.get(l6, []) if l6 else []
        stock = fzm[0]["frazer_stock"] if len(fzm) == 1 else ""
        c = picker_choice(u, show_status)
        c.update(source="app", last6=l6, frazer_stock=stock, label=picker_label(l6, u.year, u.make, u.model, stock or (u.unit_id or "")))
        if _matches(text, (l6, u.vin_serial, u.year, u.make, u.model, u.unit_id, stock)):
            choices.append(c)
    for v in fz:
        if v["last6"] and v["last6"] in app_last6:
            continue
        if not _matches(text, (v["last6"], v["vin"], v["year"], v["make"], v["model"], v["frazer_stock"])):
            continue
        choices.append({"id": None, "source": "frazer", "stock": v["last6"] or v["frazer_stock"], "unit_number": "",
                        "vehicle": " ".join(x for x in (v["year"], v["make"].title(), v["model"]) if x), "vin": v["vin"],
                        "last6": v["last6"], "frazer_stock": v["frazer_stock"], "status": "Not in the app yet" if show_status else "",
                        "in_progress": False, "unlinked": True,
                        "label": picker_label(v["last6"], v["year"], v["make"], v["model"], v["frazer_stock"])})
    return {"units": choices[:PICKER_LIMIT], "more": max(0, len(choices) - PICKER_LIMIT)}


def active_locations(db: Session) -> list:
    return db.query(ShopLocation).filter(ShopLocation.active.is_(True)).order_by(ShopLocation.name).all()


# --- Ordering ----------------------------------------------------------------------------------------------------

def add_line(db: Session, user: User, unit: Unit, vendor_name: str, description: str, quantity, order_reference: str) -> ShopOrderLine:
    vendor_name = (vendor_name or "").strip()
    description = (description or "").strip()
    order_reference = (order_reference or "").strip()
    if not vendor_name:
        raise ShopError("Vendor is required.")
    if not description:
        raise ShopError("Part description is required.")
    if len(vendor_name) > 100 or len(description) > 200 or len(order_reference) > 100:
        raise ShopError("That text is too long.")
    qty = _whole(quantity, "Quantity", 1)

    vendor = find_or_create_vendor(vendor_name, db)
    order = None
    if order_reference:      # a blank reference never joins another order (REQ-SO-02)
        order = (db.query(ShopOrder)
                 .filter(ShopOrder.vendor_id == vendor.id, ShopOrder.order_reference == order_reference)
                 .order_by(ShopOrder.id).first())
    if order is None:
        order = ShopOrder(vendor_id=vendor.id, order_reference=order_reference, created_by_user_id=user.id)
        db.add(order)
        db.flush()
    line = ShopOrderLine(order_id=order.id, unit_id=unit.id, description=description, quantity_ordered=qty,
                         quantity_cancelled=0, created_by_user_id=user.id)
    db.add(line)
    db.flush()
    return line


PARTS_CATEGORIES = frozenset(c for c in PurchaseCategory if c.name.startswith("parts_"))
FULFILMENTS = ("delivery", "in_hand")


def purchase_line(db: Session, purchase: Purchase) -> Optional[ShopOrderLine]:
    """The parts line this purchase tracks, if any."""
    return db.query(ShopOrderLine).filter(ShopOrderLine.source_purchase_id == purchase.id).first()


def check_purchase_part_details(category: PurchaseCategory, description: str, quantity) -> None:
    """The checks for tracking a purchased part that don't need a vehicle (rc.9: no vehicle on file is not a refusal)."""
    if category not in PARTS_CATEGORIES:
        raise ShopError("Only a parts purchase can be tracked in Parts. Choose a PARTS category, or leave tracking off.")
    if not (description or "").strip():
        raise ShopError("Enter the part description to track it in Parts.")
    if len(description.strip()) > 200:
        raise ShopError("That part description is too long.")
    _whole(quantity, "Part quantity", 1)


def check_purchase_part(category: PurchaseCategory, unit: Optional[Unit], description: str, quantity, stock_number: str = "") -> None:
    """Everything that can be refused about tracking a purchased part, checked before the purchase itself is saved."""
    if category not in PARTS_CATEGORIES:
        raise ShopError("Only a parts purchase can be tracked in Parts. Choose a PARTS category, or leave tracking off.")
    if unit is None:
        typed = (stock_number or "").strip()
        raise ShopError((f"Stock number \"{typed}\" does not match a vehicle on file. " if typed else "No vehicle was chosen. ")
                        + "The part is not listed in Parts. Tap Choose vehicle to pick it, or type its unit number or full VIN. "
                        "If the vehicle is not on file, ask the person who maintains vehicle records to add or correct it.")
    if not (description or "").strip():
        raise ShopError("Enter the part description to track it in Parts.")
    if len(description.strip()) > 200:
        raise ShopError("That part description is too long.")
    _whole(quantity, "Part quantity", 1)


def track_purchase_part(db: Session, user: User, purchase: Purchase, description: str, quantity, fulfilment: str = "delivery",
                        order_reference: str = "", stock_number: str = "") -> tuple:
    """
    Start (or adopt) the outstanding parts line for a purchase, in the same save as the purchase. Returns (line, created).

    Repeat-safe: a purchase that already tracks a line gets that line back and nothing is written (REQ-SO-14). With an
    order reference that matches an order already entered in Parts for the same vendor, an untracked line for the same
    vehicle and part is adopted instead of duplicated; otherwise the new line joins that order. Writes shop_* rows only:
    the purchase, its transaction and the unit are not changed (REQ-SO-07).
    """
    existing = purchase_line(db, purchase)
    if existing is not None:
        return existing, False
    if fulfilment not in FULFILMENTS:
        fulfilment = "delivery"
    check_purchase_part(purchase.category, purchase.unit, description, quantity, stock_number or purchase.stock_number or "")
    description, order_reference = description.strip(), (order_reference or "").strip()[:100]
    qty = _whole(quantity, "Part quantity", 1)

    order = None
    if order_reference:
        order = (db.query(ShopOrder)
                 .filter(ShopOrder.vendor_id == purchase.vendor_id, ShopOrder.order_reference == order_reference)
                 .order_by(ShopOrder.id).first())
    line = None
    if order is not None:
        line = next((l for l in order.lines if l.unit_id == purchase.unit_id and l.source_purchase_id is None
                     and l.description.strip().lower() == description.lower()), None)
    if order is None:
        order = ShopOrder(vendor_id=purchase.vendor_id, order_reference=order_reference, created_by_user_id=user.id)
        db.add(order)
        db.flush()
    if order.purchase_id is None:        # an order already linked to another purchase keeps that link (DEC-SO-08)
        order.purchase_id, order.purchase_linked_by_user_id, order.purchase_linked_at = purchase.id, user.id, datetime.utcnow()
    if line is not None:                 # entered in Parts first: adopt it, keep its quantity and receipts
        line.source_purchase_id = purchase.id
        db.flush()
        return line, False
    line = ShopOrderLine(order_id=order.id, unit_id=purchase.unit_id, description=description, quantity_ordered=qty,
                         quantity_cancelled=0, source_purchase_id=purchase.id, fulfilment=fulfilment, created_by_user_id=user.id)
    db.add(line)
    db.flush()
    return line, True


def cancel_remaining(db: Session, user: User, line: ShopOrderLine, reason: str) -> int:
    """The units still outstanding are not coming. Administrator only; the line and its receipts stay."""
    _require_admin(user)
    reason = _reason(reason)
    line = _lock_line(db, line.id)
    outstanding = view_line(line).outstanding
    if outstanding == 0:
        raise ShopError("Nothing is outstanding on this line.")
    line.quantity_cancelled += outstanding
    line.cancelled_by_user_id, line.cancelled_at = user.id, datetime.utcnow()
    line.cancel_reason = reason if not line.cancel_reason else f"{line.cancel_reason}\n{reason}"
    db.flush()
    return outstanding


# --- Shipments ---------------------------------------------------------------------------------------------------

def parse_date(text: str) -> Optional[date]:
    text = (text or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ShopError("The expected delivery date is not a valid date.")


def add_shipment(db: Session, user: User, line: ShopOrderLine, tracking: str, expected_date: str, quantity) -> ShopShipment:
    tracking = (tracking or "").strip()
    if not tracking:
        raise ShopError("Enter the tracking number or link.")
    if len(tracking) > 300:
        raise ShopError("That tracking number or link is too long.")
    expected = parse_date(expected_date)
    line = _lock_line(db, line.id)
    v = view_line(line)
    qty = _whole(quantity, "Units in this shipment", 1)
    not_yet_shipped = line.quantity_ordered - line.quantity_cancelled - v.shipped
    if qty > not_yet_shipped:
        raise ShopError(f"Only {max(not_yet_shipped, 0)} of this line are not already in a shipment.")

    shipment = (db.query(ShopShipment)
                .filter(ShopShipment.order_id == line.order_id, ShopShipment.tracking == tracking,
                        ShopShipment.voided_at.is_(None)).first())
    if shipment is None:
        shipment = ShopShipment(order_id=line.order_id, tracking=tracking, expected_date=expected, created_by_user_id=user.id)
        db.add(shipment)
        db.flush()
    elif expected is not None and shipment.expected_date is None:
        shipment.expected_date = expected
    elif expected is not None and expected != shipment.expected_date:
        raise ShopError(f"That tracking is already recorded on this order with expected delivery {shipment.expected_date:%b %-d, %Y}. "
                        "Leave the date blank to add this part to that shipment.")
    if any(sl.shipment_id == shipment.id for sl in line.shipment_lines):
        raise ShopError("This part is already listed in that shipment.")
    db.add(ShopShipmentLine(shipment_id=shipment.id, line_id=line.id, quantity=qty))
    db.flush()
    return shipment


def void_shipment(db: Session, user: User, shipment: ShopShipment, reason: str) -> None:
    _require_admin(user)
    reason = _reason(reason)
    if shipment.voided_at is not None:
        raise ShopError("That shipment was already voided.")
    shipment.voided_by_user_id, shipment.voided_at, shipment.void_reason = user.id, datetime.utcnow(), reason
    db.flush()


# --- Receiving ---------------------------------------------------------------------------------------------------

# The receive form's value for "Inside the intended vehicle" (any other value is a storage place id).
INSIDE_VEHICLE = "vehicle"

def _lock_line(db: Session, line_id: int) -> ShopOrderLine:
    """Row lock (PostgreSQL) so two phones receiving the same line are counted one after the other."""
    return (db.query(ShopOrderLine).filter(ShopOrderLine.id == line_id)
            .populate_existing().with_for_update().one())


def receive(db: Session, user: User, line: ShopOrderLine, token: str, usable, unusable, location_id,
            shipment_id=None, note: str = "") -> tuple:
    """
    Record one receiving event. Returns (receipt, created). A token that was already used returns the existing
    receipt with created=False and records nothing (REQ-SO-05).
    """
    token = (token or "").strip()
    if not (8 <= len(token) <= 64):
        raise ShopError("This form has expired. Open the receive page again.")
    line = _lock_line(db, line.id)
    existing = db.query(ShopReceipt).filter(ShopReceipt.submission_token == token).first()
    if existing is not None:
        return existing, False

    n_usable = _whole(usable if str(usable or "").strip() else 0, "Usable units", 0)
    n_unusable = _whole(unusable if str(unusable or "").strip() else 0, "Unusable units", 0)
    if n_usable + n_unusable == 0:
        raise ShopError("Enter how many arrived.")
    v = view_line(line)
    if v.outstanding == 0:
        raise ShopError("Nothing is outstanding on this line.")
    if n_usable > v.outstanding:
        raise ShopError(f"Only {v.outstanding} still outstanding on this line. If more arrived than were ordered, "
                        "add an order line for the extra first.")
    location = None
    inside_vehicle = False
    if n_usable:
        choice = str(location_id or "").strip()
        if choice == INSIDE_VEHICLE:
            # The vehicle is the line's own existing link; there is nothing else to pick (REQ-SO-24).
            if line.unit_id is None or line.unit is None:
                raise ShopError("This part has no linked vehicle, so it cannot be stored inside one. Choose a shelf or bin.")
            inside_vehicle = True
        elif not choice.isdigit():
            raise ShopError("Choose the shelf or bin the usable parts were put in, or inside the intended vehicle.")
        else:
            location = db.query(ShopLocation).filter(ShopLocation.id == int(choice), ShopLocation.active.is_(True)).first()
            if location is None:
                raise ShopError("Choose a shelf or bin from the list.")
    shipment = None
    if str(shipment_id or "").strip().isdigit():
        shipment = next((s for s, _ in v.shipments if s.id == int(shipment_id)), None)
        if shipment is None:
            raise ShopError("That shipment does not carry this part.")

    receipt = ShopReceipt(line_id=line.id, shipment_id=shipment.id if shipment else None, quantity_usable=n_usable,
                          quantity_unusable=n_unusable, location_id=location.id if location else None,
                          stored_inside_vehicle=inside_vehicle,
                          note=(note or "").strip() or None, submission_token=token, received_by_user_id=user.id)
    try:
        with db.begin_nested():
            db.add(receipt)
            db.flush()
    except IntegrityError:       # the same token landed between our check and our insert
        existing = db.query(ShopReceipt).filter(ShopReceipt.submission_token == token).first()
        if existing is None:
            raise
        return existing, False
    return receipt, True


def void_receipt(db: Session, user: User, receipt: ShopReceipt, reason: str) -> None:
    _require_admin(user)
    reason = _reason(reason)
    _lock_line(db, receipt.line_id)
    db.refresh(receipt)
    if receipt.voided_at is not None:
        raise ShopError("That receipt was already voided.")
    receipt.voided_by_user_id, receipt.voided_at, receipt.void_reason = user.id, datetime.utcnow(), reason
    db.flush()


# --- Storage places ----------------------------------------------------------------------------------------------

def add_location(db: Session, user: User, name: str) -> ShopLocation:
    _require_admin(user)
    name = " ".join((name or "").split())
    if not name:
        raise ShopError("Enter a name, for example \"Bin B3\".")
    if len(name) > 60:
        raise ShopError("That name is too long.")
    if db.query(ShopLocation).filter(ShopLocation.name_key == name.lower()).first():
        raise ShopError(f"\"{name}\" already exists.")
    loc = ShopLocation(name=name, name_key=name.lower(), active=True, created_by_user_id=user.id)
    db.add(loc)
    db.flush()
    return loc


def set_location_active(db: Session, user: User, location: ShopLocation, active: bool) -> None:
    """Retiring a place only removes it from the receive list; parts already recorded there still show it."""
    _require_admin(user)
    location.active = active
    db.flush()


# --- Purchase link -----------------------------------------------------------------------------------------------

def purchase_candidates(db: Session, order: ShopOrder, limit: int = 25) -> list:
    return (db.query(Purchase).filter(Purchase.vendor_id == order.vendor_id)
            .order_by(Purchase.purchase_date.desc(), Purchase.id.desc()).limit(limit).all())


def link_purchase(db: Session, user: User, order: ShopOrder, purchase_ref: str) -> None:
    """Stores the link on the order only. Nothing on the purchase or its transaction changes (REQ-SO-07)."""
    ref = (purchase_ref or "").strip()
    if not ref:
        raise ShopError("Choose a purchase or type its number.")
    purchase = db.query(Purchase).filter(func.lower(Purchase.purchase_id) == ref.lower()).first()
    if purchase is None:
        raise ShopError(f"No purchase is numbered \"{ref}\".")
    if order.purchase_id is not None and order.purchase_id != purchase.id:
        _require_admin(user)         # changing an existing link is a correction
    order.purchase_id, order.purchase_linked_by_user_id, order.purchase_linked_at = purchase.id, user.id, datetime.utcnow()
    db.flush()


def unlink_purchase(db: Session, user: User, order: ShopOrder) -> None:
    _require_admin(user)
    order.purchase_id, order.purchase_linked_by_user_id, order.purchase_linked_at = None, user.id, datetime.utcnow()
    db.flush()
