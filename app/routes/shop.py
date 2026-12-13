"""
Shop operations, slice 1: parts ordering, shipments and receiving (docs/specs/shop-operations-spec.md).

The whole router is open to any signed-in user (app.main). Administrator-only actions (void, cancel, unlink, storage
places) are enforced here with require_admin and again in shop_service. An employee sees a vehicle's identity only:
unit number, year/make/model, VIN (REQ-SO-10).
"""
import secrets
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.auth import require_admin, require_user
from app.database import get_db
from app.models.shop import ShopLocation, ShopOrder, ShopOrderLine, ShopReceipt, ShopShipment
from app.models.unit import Unit
from app.models.user import User
from app.models.vendor import Vendor
from app.services import shop_service as svc

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")
from app.services.purchase_service import amount_restricted as _amount_restricted  # noqa: E402 (V2-01C)
templates.env.globals["amount_restricted"] = _amount_restricted


def _get(db: Session, model, pk: int, what: str):
    row = db.query(model).filter(model.id == pk).first()
    if row is None:
        raise HTTPException(404, f"No such {what}.")
    return row


def _back(unit_id: int, msg: str = "") -> RedirectResponse:
    return RedirectResponse(f"/shop/vehicles/{unit_id}" + (f"?msg={quote(msg)}" if msg else ""), status_code=303)


def _vehicle_page(request: Request, db: Session, unit: Unit, error: str = "", form: dict = None, status_code: int = 200):
    views = svc.unit_lines(db, unit)
    return templates.TemplateResponse("shop/vehicle.html", {
        "request": request, "unit": unit, "views": views, "summary": svc.unit_summary(views), "error": error,
        "form": form or {}, "vendor_names": [v.name for v in db.query(Vendor).order_by(Vendor.name).all()],
    }, status_code=status_code)


@router.get("/", response_class=HTMLResponse)
def shop_home(request: Request, db: Session = Depends(get_db), q: str = ""):
    return templates.TemplateResponse("shop/index.html", {
        "request": request, "q": q, "results": svc.search_units(db, q), "waiting": svc.units_waiting(db),
    })


@router.get("/units/picker")
def unit_picker(request: Request, db: Session = Depends(get_db), q: str = "", scope: str = "wip"):
    """Vehicles for the purchase form's Choose vehicle picker, as JSON (REQ-SO-20, 21). Identity only for employees."""
    user = getattr(request.state, "user", None)
    return svc.picker_units(db, q, "all" if scope == "all" else "wip", show_status=bool(user and user.is_admin))


@router.get("/vehicles/{unit_id}", response_class=HTMLResponse)
def vehicle_parts(unit_id: int, request: Request, db: Session = Depends(get_db)):
    return _vehicle_page(request, db, _get(db, Unit, unit_id, "vehicle"))


@router.post("/vehicles/{unit_id}/lines")
def add_line(unit_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_user),
             vendor: str = Form(""), description: str = Form(""), quantity: str = Form(""), order_reference: str = Form("")):
    unit = _get(db, Unit, unit_id, "vehicle")
    try:
        svc.add_line(db, user, unit, vendor, description, quantity, order_reference)
        db.commit()
    except svc.ShopError as e:
        db.rollback()
        return _vehicle_page(request, db, unit, error=str(e), status_code=400, form={
            "vendor": vendor, "description": description, "quantity": quantity, "order_reference": order_reference})
    return _back(unit.id, "Order line added.")


@router.post("/lines/{line_id}/shipments")
def add_shipment(line_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_user),
                 tracking: str = Form(""), expected_date: str = Form(""), quantity: str = Form("")):
    line = _get(db, ShopOrderLine, line_id, "order line")
    try:
        svc.add_shipment(db, user, line, tracking, expected_date, quantity)
        db.commit()
    except svc.ShopError as e:
        db.rollback()
        return _vehicle_page(request, db, line.unit, error=str(e), status_code=400)
    return _back(line.unit_id, "Shipment recorded.")


def _receive_page(request, db, line, token, error="", form=None, status_code=200):
    return templates.TemplateResponse("shop/receive.html", {
        "request": request, "line": line, "v": svc.view_line(line), "locations": svc.active_locations(db),
        "token": token, "error": error, "form": form or {},
    }, status_code=status_code)


@router.get("/lines/{line_id}/receive", response_class=HTMLResponse)
def receive_form(line_id: int, request: Request, db: Session = Depends(get_db)):
    # A fresh token per page load: pressing the button twice, or re-sending the form, counts once (REQ-SO-05).
    return _receive_page(request, db, _get(db, ShopOrderLine, line_id, "order line"), secrets.token_urlsafe(24))


@router.post("/lines/{line_id}/receive")
def receive(line_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_user),
            token: str = Form(""), usable: str = Form(""), unusable: str = Form(""), location_id: str = Form(""),
            shipment_id: str = Form(""), note: str = Form("")):
    line = _get(db, ShopOrderLine, line_id, "order line")
    try:
        receipt, created = svc.receive(db, user, line, token, usable, unusable, location_id, shipment_id, note)
        db.commit()
    except svc.ShopError as e:
        db.rollback()
        return _receive_page(request, db, line, token, error=str(e), status_code=400, form={
            "usable": usable, "unusable": unusable, "location_id": location_id, "shipment_id": shipment_id, "note": note})
    if receipt.line_id != line.id:
        raise HTTPException(400, "This form belongs to a different order line.")
    return _back(line.unit_id, "Received." if created else "That receipt was already recorded. Nothing was counted twice.")


def _admin_action(request, db, unit, action):
    try:
        action()
        db.commit()
    except svc.ShopError as e:
        db.rollback()
        return _vehicle_page(request, db, unit, error=str(e), status_code=400)
    return None


@router.post("/receipts/{receipt_id}/void")
def void_receipt(receipt_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin),
                 reason: str = Form("")):
    receipt = _get(db, ShopReceipt, receipt_id, "receipt")
    unit = receipt.line.unit
    return _admin_action(request, db, unit, lambda: svc.void_receipt(db, user, receipt, reason)) or _back(unit.id, "Receipt voided.")


@router.post("/shipments/{shipment_id}/void")
def void_shipment(shipment_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin),
                  reason: str = Form(""), unit_id: int = Form(...)):
    shipment = _get(db, ShopShipment, shipment_id, "shipment")
    unit = _get(db, Unit, unit_id, "vehicle")
    return _admin_action(request, db, unit, lambda: svc.void_shipment(db, user, shipment, reason)) or _back(unit.id, "Shipment voided.")


@router.post("/lines/{line_id}/cancel")
def cancel_line(line_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin),
                reason: str = Form("")):
    line = _get(db, ShopOrderLine, line_id, "order line")
    unit = line.unit
    return (_admin_action(request, db, unit, lambda: svc.cancel_remaining(db, user, line, reason))
            or _back(unit.id, "Remaining quantity cancelled."))


# --- Orders ------------------------------------------------------------------------------------------------------

def _order_page(request, db, order, error="", status_code=200):
    return templates.TemplateResponse("shop/order.html", {
        "request": request, "order": order, "views": [svc.view_line(l) for l in order.lines],
        "candidates": svc.purchase_candidates(db, order), "error": error,
    }, status_code=status_code)


@router.get("/orders/{order_id}", response_class=HTMLResponse)
def order_page(order_id: int, request: Request, db: Session = Depends(get_db)):
    return _order_page(request, db, _get(db, ShopOrder, order_id, "order"))


@router.post("/orders/{order_id}/purchase")
def link_purchase(order_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_user),
                  purchase_ref: str = Form(""), purchase_pick: str = Form("")):
    order = _get(db, ShopOrder, order_id, "order")
    try:
        svc.link_purchase(db, user, order, purchase_ref.strip() or purchase_pick)
        db.commit()
    except svc.NotAllowed as e:
        db.rollback()
        raise HTTPException(403, str(e))
    except svc.ShopError as e:
        db.rollback()
        return _order_page(request, db, order, error=str(e), status_code=400)
    return RedirectResponse(f"/shop/orders/{order.id}?msg={quote('Purchase linked.')}", status_code=303)


@router.post("/orders/{order_id}/purchase/remove")
def unlink_purchase(order_id: int, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    order = _get(db, ShopOrder, order_id, "order")
    svc.unlink_purchase(db, user, order)
    db.commit()
    return RedirectResponse(f"/shop/orders/{order.id}?msg={quote('Purchase link removed.')}", status_code=303)


# --- Storage places (administrator) ------------------------------------------------------------------------------

def _locations_page(request, db, error="", status_code=200):
    return templates.TemplateResponse("shop/locations.html", {
        "request": request, "locations": db.query(ShopLocation).order_by(ShopLocation.name).all(), "error": error,
    }, status_code=status_code)


@router.get("/locations", response_class=HTMLResponse)
def locations(request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    return _locations_page(request, db)


@router.post("/locations")
def add_location(request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin), name: str = Form("")):
    try:
        svc.add_location(db, user, name)
        db.commit()
    except svc.ShopError as e:
        db.rollback()
        return _locations_page(request, db, error=str(e), status_code=400)
    return RedirectResponse("/shop/locations", status_code=303)


@router.post("/locations/{location_id}/active")
def location_active(location_id: int, db: Session = Depends(get_db), user: User = Depends(require_admin), active: str = Form("")):
    svc.set_location_active(db, user, _get(db, ShopLocation, location_id, "storage place"), active == "1")
    db.commit()
    return RedirectResponse("/shop/locations", status_code=303)
