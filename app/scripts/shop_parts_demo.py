"""
Seed a DISPOSABLE database with a synthetic demo for shop parts (docs/specs/shop-operations-spec.md). Everything is invented.
Refuses to run unless the database name contains "demo" or "test". Safe to run twice: the second run adds nothing.

  DATABASE_URL=... python -m app.scripts.shop_parts_demo CREDENTIALS_FILE

Creates an administrator (shopadmin) and an employee (shoptech) with random passwords written to CREDENTIALS_FILE, one test
vehicle, one existing parts purchase to link to, and three storage places including "Bin B3". It orders nothing: the demo
is to do that by hand.
"""
import secrets
import sys
from datetime import date
from decimal import Decimal
from urllib.parse import urlparse

from app.config import DATABASE_URL
from app.database import SessionLocal
from app.models.enums import BusinessLine, PurchaseCategory, UnitStatus, UnitType, UserRole
from app.models.purchase import Purchase
from app.models.shop import ShopLocation
from app.models.unit import Unit
from app.models.user import User
from app.services import shop_service, user_service
from app.services.purchase_service import find_or_create_vendor

DEMO_VIN = "DEMOVIN0000000042"


def main(credentials_file: str) -> None:
    name = (urlparse(DATABASE_URL).path or "").lstrip("/")
    if "demo" not in name and "test" not in name:
        raise SystemExit(f"Refusing: database '{name}' is not marked demo/test.")
    db = SessionLocal()
    lines = []
    for username, display, role in (("shopadmin", "Shop Admin (demo)", UserRole.admin), ("shoptech", "Shop Tech (demo)", UserRole.employee)):
        if db.query(User).filter(User.username == username).first() is None:
            password = secrets.token_urlsafe(12)
            user_service.create_user(db, username=username, display_name=display, role=role, password=password,
                                     must_change_password=False)
            lines.append(f"{username} {password}")
    db.commit()
    admin = db.query(User).filter(User.username == "shopadmin").one()

    unit = db.query(Unit).filter(Unit.vin_serial == DEMO_VIN).first()
    if unit is None:
        unit = Unit(unit_type=UnitType.car, business_line=BusinessLine.car, vin_serial=DEMO_VIN, year=2014, make="DEMOMAKE",
                    model="SEDAN", status=UnitStatus.in_repair, acquisition_cost=Decimal("3900.00"))
        db.add(unit)
        db.flush()
        unit.unit_id = f"U-{unit.id:04d}"
        vendor = find_or_create_vendor("DEMO PARTS CO", db)
        db.add(Purchase(purchase_id="PO-DEMO1", purchase_date=date(2026, 11, 12), purchaser="Demo", vendor_id=vendor.id,
                        amount=Decimal("86.40"), category=PurchaseCategory.parts_rto_car_repair, unit_id=unit.id))
    for place in ("Bin B3", "Bin B4", "Shelf A1"):
        if db.query(ShopLocation).filter(ShopLocation.name_key == place.lower()).first() is None:
            shop_service.add_location(db, admin, place)
    db.commit()
    if lines:
        with open(credentials_file, "w") as fh:
            fh.write("\n".join(lines) + "\n")
    print(f"Demo vehicle: {unit.unit_id} (/shop/vehicles/{unit.id}). Credentials: {credentials_file if lines else 'unchanged'}")
    db.close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
