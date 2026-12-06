"""
Vehicle identity checks for the manual unit form (Priority 1: one car, one unit; salvaged in part from the unmerged
fleet-honesty work, REQ-FH-12 / cdf7957, 2026-12-06).

Rules enforced:
  - A full VIN identifies one vehicle. Before a unit is added or its VIN changed, an existing unit with the same VIN,
    ignoring case and surrounding spaces, is looked for; if there is one, the save is refused, naming that unit. The
    database's own unique constraint is case-sensitive, so "1ftx..." and "1FTX..." would otherwise both be accepted
    as two cars.
  - Nothing is merged, guessed or changed on the existing unit. The VIN is stored without surrounding spaces, otherwise
    as typed.

Caller must db.commit().
"""
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.unit import Unit


def clean_vin(vin: Optional[str]) -> Optional[str]:
    v = (vin or "").strip()
    return v or None


def unit_with_vin(db: Session, vin: Optional[str], exclude_id: Optional[int] = None) -> Optional[Unit]:
    v = clean_vin(vin)
    if v is None:
        return None
    q = db.query(Unit).filter(func.lower(func.trim(Unit.vin_serial)) == v.lower())
    if exclude_id is not None:
        q = q.filter(Unit.id != exclude_id)
    return q.order_by(Unit.id).first()


def duplicate_vin_message(existing: Unit, vin: str) -> str:
    desc = " ".join(str(x) for x in (existing.year, existing.make, existing.model) if x)
    return (f'VIN "{clean_vin(vin)}" is already on {existing.unit_id}{" (" + desc + ")" if desc else ""}. Nothing was saved. '
            f"If this is the same car, open {existing.unit_id} instead of adding another unit; if the VIN was mistyped, correct it.")
