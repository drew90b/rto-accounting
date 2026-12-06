"""
Review Queue — a mobile-first inbox for the owner to verify newly entered
data. Reuses Purchase.review_status and Transaction.review_status; no new
schema. See app/services/purchase_service.py for why a Unit created through
the purchase workflow never needs its own review item — its Purchase card
already carries the Unit's data (purchase.unit).

Two record types appear:
  - Purchases with review_status='pending'
  - Transactions with review_status='pending' that are linked to a Unit and
    are NOT a purchase's own acquisition transaction (excluded via
    Purchase.transaction_id, so the same dollar amount never shows twice)
"""
from decimal import Decimal

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.purchase import Purchase
from app.models.transaction import Transaction
from app.models.enums import PurchaseCategory, ReviewStatus, TransactionType
from app.auth import require_admin
from app.models.user import User
from app.services.purchase_service import (
    is_vehicle_purchase, is_original_historical_import, is_payment_source_unknown, mark_reviewed, purchase_total,
    unit_cost_disagrees, stock_link_issue,
)

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")
templates.env.globals["stock_link_issue"] = stock_link_issue

# What counts as an "expense" for review purposes — cost transactions only.
# Excludes sale/charge/collection/repair_revenue/parts_revenue: those are
# revenue events, not purchasing/spend data quality concerns.
_EXPENSE_TYPES = [
    TransactionType.purchase,
    TransactionType.materials_cost,
    TransactionType.labor_cost,
    TransactionType.overhead,
]


def _purchase_txn_ids(db: Session):
    return db.query(Purchase.transaction_id).filter(Purchase.transaction_id.isnot(None))


def _unit_linked_transactions(db: Session, status: ReviewStatus):
    return (
        db.query(Transaction)
        .filter(
            Transaction.review_status == status,
            Transaction.unit_id.isnot(None),
            Transaction.transaction_type.in_(_EXPENSE_TYPES),
            Transaction.id.notin_(_purchase_txn_ids(db)),
        )
        .all()
    )


def _pending_count(db: Session) -> int:
    return (
        db.query(Purchase).filter(Purchase.review_status == ReviewStatus.pending).count()
        + len(_unit_linked_transactions(db, ReviewStatus.pending))
    )


def _purchase_flags(purchase: Purchase) -> list:
    flags = []
    if not purchase.vendor:
        flags.append("Missing vendor")
    if not purchase.amount or purchase.amount <= Decimal("0"):
        flags.append("Zero or negative amount")
    if is_vehicle_purchase(purchase.category):
        if not purchase.unit_id:
            flags.append("Vehicle purchase has no linked unit")
        elif not purchase.unit.vin_serial:
            flags.append("Missing VIN")
        if not purchase.stock_number:
            flags.append("Missing stock number")
    if purchase.source_reference is None and unit_cost_disagrees(purchase):
        cost = purchase.unit.acquisition_cost
        flags.append(
            f"Unit cost not changed: this purchase ({purchase_total(purchase):,.2f}) did not create "
            f"unit {purchase.unit.unit_id}, whose acquisition cost is "
            f"{'not recorded' if cost is None else f'{cost:,.2f}'}. Confirm which is right."
        )
    if stock_link_issue(purchase):
        flags.append(f'Stock number "{purchase.stock_number.strip()}" matches no vehicle: not linked. Correct it before review.')
    if purchase.category == PurchaseCategory.general_expense_unsure:
        flags.append("Classification uncertain: decide car, golf cart, or shared")
    # Shared is a valid classification, not a warning; it is not flagged.
    # The original historical import never had a payment source or receipt recorded;
    # don't flag what can't be known. Catch-up imports and everything else are flagged.
    if not is_original_historical_import(purchase):
        source = purchase.transaction.payment_source if purchase.transaction else None
        if not source:
            flags.append("Missing payment source")
        elif is_payment_source_unknown(source):
            flags.append("Payment source unknown")
        if not purchase.receipt_attached:
            flags.append("Missing receipt")
    return flags


def _transaction_flags(t: Transaction) -> list:
    flags = []
    if not t.vendor:
        flags.append("Missing vendor")
    if not t.amount or t.amount <= Decimal("0"):
        flags.append("Zero or negative amount")
    return flags


def _month_period(raw):
    """'YYYY-MM' -> (first day, last day, label); None when not given. Raises ValueError on anything else."""
    import calendar
    from datetime import date
    if not raw:
        return None
    try:
        y, m = (int(x) for x in raw.split("-"))
        first = date(y, m, 1)
    except (ValueError, TypeError):
        raise ValueError("The month must look like 2026-11.")
    return first, date(y, m, calendar.monthrange(y, m)[1]), first.strftime("%b %Y")


def _back_to_queue(show: str = "", month: str = "") -> str:
    from urllib.parse import urlencode
    q = {k: v for k, v in (("show", show), ("month", month)) if v}
    q["msg"] = "Marked reviewed"
    return "/review/?" + urlencode(q)


@router.get("/", response_class=HTMLResponse)
def review_queue(request: Request, db: Session = Depends(get_db), show: str = "all", month: str = ""):
    status = ReviewStatus.reviewed if show == "reviewed" else ReviewStatus.pending
    try:
        period = _month_period(month)
    except ValueError as e:
        return HTMLResponse(f"<p>{e} <a href='/review/'>Back to the review queue</a></p>", status_code=400)

    def in_month(d):
        return period is None or (d is not None and period[0] <= d <= period[1])

    items = []

    if show in ("all", "purchases", "reviewed"):
        for p in db.query(Purchase).filter(Purchase.review_status == status).all():
            if in_month(p.purchase_date):
                items.append({"kind": "purchase", "record": p, "date": p.purchase_date, "flags": _purchase_flags(p)})

    if show in ("all", "expenses", "reviewed"):
        for t in _unit_linked_transactions(db, status):
            if in_month(t.transaction_date):
                items.append({"kind": "transaction", "record": t, "date": t.transaction_date, "flags": _transaction_flags(t)})

    # Flagged items first, then newest first.
    items.sort(key=lambda i: (0 if i["flags"] else 1, -(i["date"].toordinal() if i["date"] else 0)))

    return templates.TemplateResponse("review/queue.html", {
        "request": request,
        "items": items,
        "show": show,
        "pending_count": _pending_count(db),
        "month": month if period else "",
        "month_label": period[2] if period else "",
    })


@router.get("/count")
def review_count(db: Session = Depends(get_db)):
    return JSONResponse({"count": _pending_count(db)})


@router.post("/purchases/{purchase_id}/reviewed")
def mark_purchase_reviewed(
    purchase_id: int, db: Session = Depends(get_db), user: User = Depends(require_admin),
    show: str = Form(""), month: str = Form(""),
):
    purchase = db.query(Purchase).filter(Purchase.id == purchase_id).first()
    try:
        if purchase and mark_reviewed(purchase, user, db):
            db.commit()
    except ValueError as e:
        from urllib.parse import urlencode
        return RedirectResponse(url=f"/purchases/{purchase_id}/edit?" + urlencode({"error": str(e)}), status_code=303)
    return RedirectResponse(url=_back_to_queue(show, month), status_code=303)


@router.post("/transactions/{transaction_id}/reviewed")
def mark_transaction_reviewed(transaction_id: int, db: Session = Depends(get_db), show: str = Form(""), month: str = Form("")):
    t = db.query(Transaction).filter(Transaction.id == transaction_id).first()
    if t:
        t.review_status = ReviewStatus.reviewed
        db.commit()
    return RedirectResponse(url=_back_to_queue(show, month), status_code=303)
