import io
import secrets
from datetime import date
from urllib.parse import quote_plus, urlencode
from decimal import Decimal, InvalidOperation
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Form, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.auth import require_admin, require_user
from app.database import get_db
from app.models.purchase import Purchase
from app.models.vendor import Vendor
from app.models.unit import Unit
from app.models.document import Document
from app.models.user import User
from app.models.enums import PurchaseCategory, PurchaseEventAction, ReviewStatus
from app.services.purchase_service import (
    record_purchase, sync_purchase_transaction, match_unit_by_stock_number, is_vehicle_purchase,
    payment_source_suggestions, is_editable, check_edit_allowed, mark_reviewed, reopen, amount_restricted,
    add_event, purchase_snapshot, changes_between, stock_link_issue, kept_unlinked_event, keep_unlinked,
    match_expense_vehicle, unit_label, pending_link, confirm_link,
)
from app.services.document_service import save_uploaded_file
from app.services import shop_service
from sqlalchemy.exc import IntegrityError

router = APIRouter()
PAGE_SIZE = 50
templates = Jinja2Templates(directory="app/templates")
templates.env.globals["stock_link_issue"] = stock_link_issue
templates.env.globals["amount_restricted"] = amount_restricted


def _d(val: str) -> Optional[Decimal]:
    try:
        return Decimal(val) if val else None
    except InvalidOperation:
        return None


def _parse_int(val: str) -> Optional[int]:
    try:
        return int(val) if val else None
    except ValueError:
        return None


def _form_context(db: Session):
    return {
        "categories": [c.value for c in PurchaseCategory],
        "vehicle_categories": [c.value for c in PurchaseCategory if is_vehicle_purchase(c)],
        "site_locations": ["Eunice"],
        "vendor_names": [v.name for v in db.query(Vendor).order_by(Vendor.name).all()],
        "payment_sources": payment_source_suggestions(db),
        "parts_categories": [c.value for c in shop_service.PARTS_CATEGORIES],
        # Identity only (unit number, year/make/model), so Stock # can be picked instead of guessed (REQ-SO-10).
        "unit_choices": [
            (u.unit_id, " ".join(str(x) for x in (u.year, u.make, u.model) if x))
            for u in db.query(Unit).filter(Unit.unit_id.isnot(None)).order_by(Unit.id.desc()).all()
        ],
    }


_FORM_FIELDS = (
    "purchaser", "purchase_date", "vendor", "amount", "category", "site_location", "stock_number", "mileage",
    "description", "shipping_cost", "other_fees", "vin", "year", "make", "model", "payment_source", "parts_track",
    "parts_status", "part_description", "part_quantity", "part_order_reference",
)


async def _typed(request: Request) -> dict:
    """What the person typed, to show back when a save is refused, so nothing has to be entered twice."""
    form = await request.form()
    return {k: form.get(k) for k in _FORM_FIELDS if isinstance(form.get(k), str)}


async def _refuse(request: Request, db: Session, message: str, purchase: Optional[Purchase] = None) -> HTMLResponse:
    """Re-show the form with the refusal and every typed value kept (nothing was saved)."""
    typed = await _typed(request)
    form = await request.form()
    receipt = form.get("receipt")
    if getattr(receipt, "filename", ""):
        message += " Nothing was saved, so attach the receipt again."
    ctx = {
        "request": request, "purchase": purchase, "receipt": None, "today": date.today().isoformat(),
        "form_token": (form.get("form_token") or "") if purchase is None else "",
        "parts_line": None, "typed": typed, "error": message,
    }
    if purchase is not None:
        ctx.update(editable=is_editable(purchase), link_issue=stock_link_issue(purchase),
                   kept_unlinked=kept_unlinked_event(purchase), link_candidate=pending_link(purchase))
    return templates.TemplateResponse("purchases/form.html", {**ctx, **_form_context(db)}, status_code=400)


def _linked_note(purchase: Purchase) -> str:
    return f" Linked to {unit_label(purchase.unit)}." if purchase.unit and not is_vehicle_purchase(purchase.category) else ""


def _err(url: str, message: str) -> RedirectResponse:
    # Fully encoded: a "#" or "&" in the message must not cut it short in the address bar.
    return RedirectResponse(url=f"{url}?error={quote_plus(message)}", status_code=303)


def _part_label(line, created: bool) -> str:
    state = "already in hand, to be put away" if line.fulfilment == "in_hand" else "awaiting delivery"
    return f"{line.description} x{line.quantity_ordered} ({state})" + ("" if created else " [existing Parts line linked]")


@router.get("/", response_class=HTMLResponse)
def list_purchases(
    request: Request,
    db: Session = Depends(get_db),
    vendor: Optional[str] = None,
    purchaser: Optional[str] = None,
    category: Optional[str] = None,
    stock_number: Optional[str] = None,
    review_status: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    page: int = 1,
):
    query = db.query(Purchase)
    if vendor:
        query = query.join(Purchase.vendor).filter(Vendor.name.ilike(f"%{vendor}%"))
    if purchaser:
        query = query.filter(Purchase.purchaser.ilike(f"%{purchaser}%"))
    if category:
        query = query.filter(Purchase.category == category)
    if stock_number:
        query = query.filter(Purchase.stock_number.ilike(f"%{stock_number}%"))
    if review_status:
        query = query.filter(Purchase.review_status == review_status)
    if date_from:
        query = query.filter(Purchase.purchase_date >= date.fromisoformat(date_from))
    if date_to:
        query = query.filter(Purchase.purchase_date <= date.fromisoformat(date_to))
    total = query.count()
    pages = max(1, -(-total // PAGE_SIZE))
    page = min(max(page, 1), pages)
    purchases = (
        query.order_by(Purchase.purchase_date.desc(), Purchase.id.desc())
        .offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE).all()
    )
    # Filters carried on the Previous/Next links.
    filters = {
        "vendor": vendor, "purchaser": purchaser, "category": category,
        "stock_number": stock_number, "review_status": review_status,
        "date_from": date_from, "date_to": date_to,
    }
    filter_query = urlencode({k: v for k, v in filters.items() if v})

    return templates.TemplateResponse("purchases/list.html", {
        "request": request,
        "purchases": purchases,
        "page": page,
        "pages": pages,
        "total": total,
        "page_size": PAGE_SIZE,
        "filter_query": filter_query,
        "vendor_filter": vendor or "",
        "purchaser_filter": purchaser or "",
        "category_filter": category or "",
        "stock_number_filter": stock_number or "",
        "review_status_filter": review_status or "",
        "date_from": date_from or "",
        "date_to": date_to or "",
        "categories": [c.value for c in PurchaseCategory],
        "review_statuses": [r.value for r in ReviewStatus],
    })


@router.get("/export", dependencies=[Depends(require_admin)])
def export_purchases(db: Session = Depends(get_db)):
    import openpyxl
    from openpyxl.styles import Font
    purchases = db.query(Purchase).order_by(Purchase.purchase_date).all()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Purchases"
    headers = [
        "Purchase ID", "Date", "Purchaser", "Vendor", "Amount", "Shipping", "Other Fees",
        "Category", "Site Location", "Stock #", "Unit", "Acquisition Cost", "Mileage", "Notes",
        "Receipt", "Review Status", "Payment Source",
    ]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for p in purchases:
        ws.append([
            p.purchase_id,
            str(p.purchase_date) if p.purchase_date else "",
            p.purchaser,
            p.vendor.name if p.vendor else "",
            float(p.amount) if p.amount else 0,
            float(p.shipping_cost) if p.shipping_cost is not None else "",
            float(p.other_fees) if p.other_fees is not None else "",
            p.category.value if p.category else "",
            p.site_location or "",
            p.stock_number or "",
            p.unit.unit_id if p.unit else "",
            float(p.unit.acquisition_cost) if p.unit and p.unit.acquisition_cost else "",
            p.mileage or "",
            p.description or "",
            "Yes" if p.receipt_attached else "No",
            p.review_status.value if p.review_status else "",
            p.transaction.payment_source if p.transaction and p.transaction.payment_source else "",
        ])
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = 18
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=purchases.xlsx"},
    )


@router.get("/match-stock")
def match_stock(q: str = "", category: str = "", db: Session = Depends(get_db)):
    """
    What a typed stock number would link to, for the form to show before saving. Vehicle identity only (unit number,
    year, make, model), never cost: the same facts the Stock # suggestions already show every signed-in user.
    """
    from fastapi.responses import JSONResponse
    try:
        vehicle = is_vehicle_purchase(PurchaseCategory(category)) if category else False
    except ValueError:
        vehicle = False
    m = match_expense_vehicle(shop_service.clean_identifier(q), db)
    if vehicle or not m.typed:
        return JSONResponse({"status": "none", "text": ""})
    if m.ambiguous:
        return JSONResponse({"status": "ambiguous", "text": f'Matches more than one vehicle ({"; ".join(unit_label(u) for u in m.candidates)}). '
                                                             "It will be saved as Unlinked — needs vehicle match. Tap Choose vehicle to pick the right one."})
    if m.unit is not None:
        return JSONResponse({"status": "match", "text": f"Will link to {unit_label(m.unit)} (by its {m.how(m.unit)})."})
    return JSONResponse({"status": "unmatched", "text": "Not in the app's vehicles yet. It will be saved as Unlinked — needs vehicle match (a part is listed in Parts once matched)."})


@router.get("/new", response_class=HTMLResponse)
def new_purchase_form(request: Request, db: Session = Depends(get_db)):
    return templates.TemplateResponse("purchases/form.html", {
        "request": request,
        "purchase": None,
        "receipt": None,
        "today": date.today().isoformat(),
        # One-time token: the same form sent twice records one purchase (REQ-SO-15).
        "form_token": secrets.token_urlsafe(24),
        "parts_line": None,
        **_form_context(db),
    })


@router.post("/new")
async def create_purchase(
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
    purchaser: str = Form(...),
    purchase_date: str = Form(...),
    vendor: str = Form(...),
    amount: str = Form(...),
    category: str = Form(...),
    site_location: str = Form(""),
    stock_number: str = Form(""),
    mileage: str = Form(""),
    description: str = Form(""),
    shipping_cost: str = Form(""),
    other_fees: str = Form(""),
    vin: str = Form(""),
    year: str = Form(""),
    make: str = Form(""),
    model: str = Form(""),
    payment_source: str = Form(""),
    form_token: str = Form(""),
    parts_track: str = Form(""),
    parts_status: str = Form(""),
    part_description: str = Form(""),
    part_quantity: str = Form(""),
    part_order_reference: str = Form(""),
    receipt: Optional[UploadFile] = File(None),
):
    form_token = form_token.strip()[:64]
    if form_token:
        already = db.query(Purchase).filter(Purchase.submission_token == form_token).first()
        if already is not None:
            return RedirectResponse(
                url=f"/purchases/{already.id}/edit?msg=This+purchase+was+already+recorded.+Nothing+was+saved+twice.", status_code=303)
    if not payment_source.strip():
        return await _refuse(request, db, 'Payment source is required. Type "Unknown - needs review" if you don\'t know.')
    stock_number = shop_service.clean_identifier(stock_number)      # ": 021434" -> "021434" (rc.9, D-APP-108)
    track_part = bool(parts_track)
    part_pending = False
    part_description = part_description.strip() or description.strip()
    part_quantity = part_quantity.strip() or "1"
    if track_part:
        # Refuse only what the person can fix on this screen (category, description, quantity). A vehicle that isn't
        # on file, or several that match, no longer blocks the save (rc.9, D-APP-108): the purchase is saved as
        # "Unlinked — needs vehicle match" and the part is listed in Parts once the vehicle is matched.
        try:
            m = match_expense_vehicle(stock_number, db)
            if m.unit is None:
                shop_service.check_purchase_part_details(PurchaseCategory(category), part_description, part_quantity)
                track_part, part_pending = False, True
            else:
                shop_service.check_purchase_part(PurchaseCategory(category), m.unit, part_description, part_quantity, stock_number)
        except (shop_service.ShopError, ValueError) as e:
            return await _refuse(request, db, str(e))
    try:
        purchase = record_purchase(
            purchase_date=date.fromisoformat(purchase_date),
            purchaser=purchaser,
            vendor_name=vendor,
            amount=_d(amount) or Decimal("0"),
            category=PurchaseCategory(category),
            site_location=site_location,
            stock_number=stock_number,
            mileage=_parse_int(mileage),
            description=description,
            # Who entered it is the signed-in user, never a form field.
            entered_by=user.display_name,
            entered_by_user_id=user.id,
            # Blank is unknown and stays unknown; an explicit 0.00 is a real zero (audit Carbon F2). Never inferred.
            shipping_cost=_d(shipping_cost),
            other_fees=_d(other_fees),
            vin=vin,
            year=_parse_int(year),
            make=make,
            model=model,
            payment_source=payment_source,
            db=db,
        )
    except ValueError as e:
        return await _refuse(request, db, str(e))

    if form_token:
        purchase.submission_token = form_token
        try:
            db.flush()
        except IntegrityError:       # the same form arrived twice at the same moment: the other one won
            db.rollback()
            already = db.query(Purchase).filter(Purchase.submission_token == form_token).first()
            if already is None:
                raise
            return RedirectResponse(
                url=f"/purchases/{already.id}/edit?msg=This+purchase+was+already+recorded.+Nothing+was+saved+twice.", status_code=303)

    part_line = part_created = None
    if track_part:
        try:
            part_line, part_created = shop_service.track_purchase_part(
                db, user, purchase, part_description, part_quantity,
                "in_hand" if parts_status == "in_hand" else "delivery", part_order_reference)
        except shop_service.ShopError as e:
            db.rollback()
            return await _refuse(request, db, str(e))

    saved = None
    if receipt and receipt.filename:
        saved = save_uploaded_file(
            linked_record_type="purchase",
            record_id=purchase.id,
            file=receipt,
            uploaded_by=user.display_name,
            db=db,
        )
        purchase.receipt_attached = True
        purchase.transaction.receipt_attached = True

    db.flush()
    db.expire(purchase, ["vendor", "unit", "transaction"])
    snapshot = purchase_snapshot(purchase)
    created_changes = {k: [None, v] for k, v in snapshot.items() if v is not None}
    if part_line is not None:
        created_changes["parts_tracking"] = [None, _part_label(part_line, part_created)]
    add_event(db, purchase, user, PurchaseEventAction.created, changes=created_changes)
    if saved:
        add_event(db, purchase, user, PurchaseEventAction.receipt_added,
                  changes={"receipt": [None, saved.original_filename]})

    db.commit()
    if part_line is not None and part_line.fulfilment == "in_hand" and shop_service.view_line(part_line).outstanding:
        # Already in hand: go straight to the receiving step to confirm quantity and location.
        return RedirectResponse(
            url=f"/shop/lines/{part_line.id}/receive?msg=Purchase+recorded.+Now+confirm+how+many+you+have+and+where+you+put+them.",
            status_code=303)
    if part_line is not None:
        return RedirectResponse(url=f"/purchases/{purchase.id}/edit?msg=Purchase+recorded.+The+part+is+listed+in+Parts.", status_code=303)
    if stock_link_issue(purchase) or part_pending:
        # Saved as typed, but never reported as a plain success: the page leads with the unlinked warning (C-01D).
        return RedirectResponse(url=f"/purchases/{purchase.id}/edit?saved=1" + ("&part=pending" if part_pending else ""), status_code=303)
    return RedirectResponse(url=f"/purchases/{purchase.id}/edit?" + urlencode({"msg": "Purchase recorded." + _linked_note(purchase)}), status_code=303)


@router.get("/{purchase_id}/edit", response_class=HTMLResponse)
def edit_purchase_form(
    purchase_id: int, request: Request, db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    purchase = db.query(Purchase).filter(Purchase.id == purchase_id).first()
    if not purchase:
        return RedirectResponse(url="/purchases/")
    receipt = (
        db.query(Document)
        .filter(Document.linked_record_type == "purchase", Document.linked_record_id == purchase.id)
        .order_by(Document.upload_timestamp.desc())
        .first()
    )
    return templates.TemplateResponse("purchases/form.html", {
        "request": request, "part_pending": request.query_params.get("part") == "pending",
        "purchase": purchase,
        "receipt": receipt,
        "editable": is_editable(purchase),
        "form_token": "",
        "parts_line": shop_service.view_line(line) if (line := shop_service.purchase_line(db, purchase)) else None,
        "link_issue": stock_link_issue(purchase),
        "kept_unlinked": kept_unlinked_event(purchase),
        "link_candidate": pending_link(purchase),
        **_form_context(db),
    })


@router.post("/{purchase_id}/edit")
async def update_purchase(
    purchase_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
    purchaser: str = Form(...),
    purchase_date: str = Form(...),
    vendor: str = Form(...),
    amount: str = Form(""),               # absent when an employee edits a vehicle purchase (V2-01C)
    category: str = Form(...),
    site_location: str = Form(""),
    stock_number: str = Form(""),
    mileage: str = Form(""),
    description: str = Form(""),
    shipping_cost: str = Form(""),
    other_fees: str = Form(""),
    payment_source: str = Form(""),
    parts_track: str = Form(""),
    parts_status: str = Form(""),
    part_description: str = Form(""),
    part_quantity: str = Form(""),
    part_order_reference: str = Form(""),
    receipt: Optional[UploadFile] = File(None),
):
    from app.services.purchase_service import find_or_create_vendor

    purchase = db.query(Purchase).filter(Purchase.id == purchase_id).first()
    if not purchase:
        return RedirectResponse(url="/purchases/", status_code=303)

    # A reviewed purchase is locked for everyone; an admin reopens it first.
    if not is_editable(purchase):
        raise HTTPException(status_code=403, detail="This purchase has been reviewed and can't be changed. An administrator can reopen it.")

    new_category = PurchaseCategory(category)
    if is_vehicle_purchase(new_category):
        matched_unit = match_unit_by_stock_number(stock_number, db) if stock_number else None
    else:
        matched_unit = match_expense_vehicle(stock_number, db).unit    # exact and unambiguous only (D-APP-05)
    typed = stock_number.strip()
    try:
        check_edit_allowed(purchase, new_category, matched_unit)
        if (purchase.unit_id is not None and not is_vehicle_purchase(new_category) and typed and matched_unit is None
                and typed != (purchase.stock_number or "").strip()):
            # Keeping the old link under a new, unmatched number would show a link that was never made (C-01D).
            raise ValueError(
                f'Nothing was saved. Stock number "{typed}" does not match any vehicle on file, and this purchase is '
                f"linked to {purchase.unit.unit_id}. Type that vehicle's unit number or full VIN, or ask an administrator.")
    except ValueError as e:
        return await _refuse(request, db, str(e), purchase)

    if not amount_restricted(purchase, user) and _d(amount) is None:
        return await _refuse(request, db, "Amount is required.", purchase)

    before = purchase_snapshot(purchase)
    v = find_or_create_vendor(vendor, db)
    # A non-vehicle purchase links to a newly-matched unit; it never silently
    # unlinks one just because the free-text stock number stopped matching
    # (e.g. it was never expected to equal an auto-created unit's unit_id).
    # A vehicle purchase keeps its unit: check_edit_allowed rejected any other match.
    if matched_unit and not is_vehicle_purchase(purchase.category):
        purchase.unit_id = matched_unit.id

    purchase.purchaser = purchaser
    purchase.purchase_date = date.fromisoformat(purchase_date)
    purchase.vendor_id = v.id
    if not amount_restricted(purchase, user):
        purchase.amount = _d(amount) or Decimal("0")
        purchase.shipping_cost = _d(shipping_cost)
        purchase.other_fees = _d(other_fees)
    else:
        # V2-01C: an employee doesn't see a vehicle purchase's recorded amount and fees. They may still correct a pending
        # purchase (business_rules: employees correct pending purchases): a typed figure replaces the recorded one; a
        # blank keeps it.
        for field, typed_value in (("amount", amount), ("shipping_cost", shipping_cost), ("other_fees", other_fees)):
            if _d(typed_value) is not None:
                setattr(purchase, field, _d(typed_value))
    purchase.category = PurchaseCategory(category)
    purchase.site_location = site_location or None
    stock_number = shop_service.clean_identifier(stock_number)
    purchase.stock_number = stock_number or None
    purchase.mileage = _parse_int(mileage)
    purchase.description = description or None

    sync_purchase_transaction(purchase, db)

    # A blank value never erases an existing one (historical purchases have none).
    if payment_source.strip() and purchase.transaction:
        purchase.transaction.payment_source = payment_source.strip()

    db.flush()
    db.expire(purchase, ["vendor", "unit"])
    changes = changes_between(before, purchase_snapshot(purchase))
    # Tracking can be turned on after the fact. A purchase that already tracks a part keeps that one line: saving again
    # never adds another (REQ-SO-14).
    part_pending = False
    if parts_track and shop_service.purchase_line(db, purchase) is None and purchase.unit_id is None:
        part_pending = True        # rc.9: listed in Parts once the vehicle is matched; the edit itself is kept
    elif parts_track and shop_service.purchase_line(db, purchase) is None:
        try:
            part_line, part_created = shop_service.track_purchase_part(
                db, user, purchase, part_description.strip() or (description or "").strip(), part_quantity.strip() or "1",
                "in_hand" if parts_status == "in_hand" else "delivery", part_order_reference, stock_number)
        except shop_service.ShopError as e:
            db.rollback()
            purchase = db.query(Purchase).filter(Purchase.id == purchase_id).first()
            return await _refuse(request, db, f"Nothing was saved. {e}", purchase)
        changes["parts_tracking"] = [None, _part_label(part_line, part_created)]
    if changes:
        add_event(db, purchase, user, PurchaseEventAction.edited, changes=changes)

    if receipt and receipt.filename:
        saved = save_uploaded_file(
            linked_record_type="purchase",
            record_id=purchase.id,
            file=receipt,
            uploaded_by=user.display_name,
            db=db,
        )
        purchase.receipt_attached = True
        if purchase.transaction:
            purchase.transaction.receipt_attached = True
        add_event(db, purchase, user, PurchaseEventAction.receipt_added,
                  changes={"receipt": [None, saved.original_filename]})

    db.commit()
    if stock_link_issue(purchase) or part_pending:
        return RedirectResponse(url=f"/purchases/{purchase_id}/edit?saved=1" + ("&part=pending" if part_pending else ""), status_code=303)
    return RedirectResponse(url=f"/purchases/{purchase_id}/edit?" + urlencode({"msg": "Purchase updated." + _linked_note(purchase)}), status_code=303)


@router.post("/{purchase_id}/reviewed")
def mark_purchase_reviewed(
    purchase_id: int, db: Session = Depends(get_db), user: User = Depends(require_admin),
):
    purchase = db.query(Purchase).filter(Purchase.id == purchase_id).first()
    try:
        if purchase and mark_reviewed(purchase, user, db):
            db.commit()
    except ValueError as e:
        return RedirectResponse(url=f"/purchases/{purchase_id}/edit?" + urlencode({"error": str(e)}), status_code=303)
    return RedirectResponse(url="/purchases/?msg=Marked+reviewed", status_code=303)


@router.post("/{purchase_id}/confirm-link")
def confirm_purchase_link(
    purchase_id: int, db: Session = Depends(get_db), user: User = Depends(require_user),
    unit_pk: int = Form(...),
):
    """Anyone who may edit the purchase confirms the one exact match the page showed them (D-APP-05)."""
    purchase = db.query(Purchase).filter(Purchase.id == purchase_id).first()
    if not purchase:
        return RedirectResponse(url="/purchases/", status_code=303)
    try:
        unit = confirm_link(purchase, unit_pk, user, db)
    except ValueError as e:
        return RedirectResponse(url=f"/purchases/{purchase_id}/edit?" + urlencode({"error": str(e)}), status_code=303)
    db.commit()
    return RedirectResponse(url=f"/purchases/{purchase_id}/edit?" + urlencode({"msg": f"Linked to {unit_label(unit)}."}), status_code=303)


@router.post("/{purchase_id}/keep-unlinked")
def keep_purchase_unlinked(
    purchase_id: int, db: Session = Depends(get_db), user: User = Depends(require_admin),
    reason: str = Form(""),
):
    purchase = db.query(Purchase).filter(Purchase.id == purchase_id).first()
    if not purchase:
        return RedirectResponse(url="/purchases/", status_code=303)
    try:
        keep_unlinked(purchase, user, reason, db)
    except ValueError as e:
        return RedirectResponse(url=f"/purchases/{purchase_id}/edit?" + urlencode({"error": str(e)}), status_code=303)
    db.commit()
    return RedirectResponse(url=f"/purchases/{purchase_id}/edit?msg=Recorded+as+not+linked+to+a+vehicle", status_code=303)


@router.post("/{purchase_id}/reopen")
def reopen_purchase(
    purchase_id: int, db: Session = Depends(get_db), user: User = Depends(require_admin),
    reason: str = Form(""),
):
    purchase = db.query(Purchase).filter(Purchase.id == purchase_id).first()
    if not purchase:
        return RedirectResponse(url="/purchases/", status_code=303)
    try:
        reopen(purchase, user, reason, db)
    except ValueError as e:
        return RedirectResponse(url=f"/purchases/{purchase_id}/edit?error={str(e).replace(' ', '+')}", status_code=303)
    db.commit()
    return RedirectResponse(url=f"/purchases/{purchase_id}/edit?msg=Reopened+for+editing", status_code=303)
