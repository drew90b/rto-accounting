"""
Unit Cash Trace page (admin only, READ-ONLY).

Shows what app/services/unit_cash_trace.trace_unit returns for one unit, in separate sections, and
nothing more. There is no form that posts and no write: every route here is a GET. A Frazer vehicle is
identified only by an exact full VIN; a five-character ending is shown as a proposed match.
"""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.unit import Unit
from app.services.unit_cash_trace import trace_unit

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


def _as_of(value: Optional[str]) -> tuple[date, Optional[str]]:
    """The requested as-of date, or today with a note when it is missing or unreadable."""
    if not value:
        return date.today(), None
    try:
        return date.fromisoformat(value), None
    except ValueError:
        return date.today(), f"“{value}” is not a date; showing today instead."


@router.get("/", response_class=HTMLResponse)
def pick_unit(request: Request, db: Session = Depends(get_db)):
    units = db.query(Unit).order_by(Unit.unit_id).all()
    return templates.TemplateResponse("unit_cash_trace/index.html", {"request": request, "units": units})


@router.get("/{unit_pk}", response_class=HTMLResponse)
def show_trace(unit_pk: int, request: Request, as_of: Optional[str] = None, db: Session = Depends(get_db)):
    when, note = _as_of(as_of)
    unit = db.get(Unit, unit_pk)
    if unit is None:
        return templates.TemplateResponse("unit_cash_trace/index.html", {
            "request": request, "units": db.query(Unit).order_by(Unit.unit_id).all(),
            "error": f"No unit with id {unit_pk}."}, status_code=404)
    trace = trace_unit(db, unit_pk, when)
    return templates.TemplateResponse("unit_cash_trace/detail.html", {
        "request": request, "unit": unit, "t": trace, "date_note": note,
        "flag_codes": {f.code for f in trace.flags}})
