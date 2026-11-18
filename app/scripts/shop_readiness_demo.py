"""
Add made-up Shop Readiness examples to a DISPOSABLE database. Everything is invented.
Refuses to run unless the database name contains "demo" or "test". Safe to run twice: the second run adds nothing.
Run after app.scripts.shop_parts_demo (it uses that script's shopadmin user and bins).

  DATABASE_URL=... python -m app.scripts.shop_readiness_demo

Adds five more vehicles (four in progress, one Frontline ready), a few parts lines with and without an arrival date, marks
three cars on the top-five list and gives two of them a next action. The rest is left to do by hand.
"""
import secrets
from datetime import date, timedelta
from urllib.parse import urlparse

from app.config import DATABASE_URL
from app.database import SessionLocal
from app.models.enums import BusinessLine, UnitStatus, UnitType
from app.models.shop import ShopLocation
from app.models.shop_readiness import ShopPriority
from app.models.unit import Unit
from app.models.user import User
from app.services import shop_readiness_service as ready
from app.services import shop_service as shop

UNITS = (
    ("DEMOVIN0000000101", 2013, "HATCHBACK", UnitStatus.in_repair),
    ("DEMOVIN0000000102", 2015, "WAGON", UnitStatus.waiting_parts),
    ("DEMOVIN0000000103", 2010, "MINIVAN", UnitStatus.in_inspection),
    ("DEMOVIN0000000104", 2016, "CROSSOVER", UnitStatus.acquired),
    ("DEMOVIN0000000105", 2014, "SUV", UnitStatus.frontline_ready),
)


def main() -> None:
    name = (urlparse(DATABASE_URL).path or "").lstrip("/")
    if "demo" not in name and "test" not in name:
        raise SystemExit(f"Refusing: database '{name}' is not marked demo/test.")
    db = SessionLocal()
    if db.query(Unit).filter(Unit.vin_serial == UNITS[0][0]).first() is not None:
        print("Shop Readiness demo data is already there; nothing added.")
        return
    admin = db.query(User).filter(User.username == "shopadmin").one()
    made = []
    for vin, year, model, status in UNITS:
        u = Unit(unit_type=UnitType.car, business_line=BusinessLine.car, vin_serial=vin, year=year, make="DEMOMAKE",
                 model=model, status=status)
        db.add(u)
        db.flush()
        u.unit_id = f"U-{u.id:04d}"
        made.append(u)
    hatch, wagon, minivan, _crossover, _suv = made
    today = date.today()
    b3 = db.query(ShopLocation).filter(ShopLocation.name_key == "bin b3").one()

    # Wagon: two pads ordered, one arrived into Bin B3, the other due in two days; a sensor with no arrival date.
    pads = shop.add_line(db, admin, wagon, "DEMO PARTS CO", "Rear brake pad set", 2, "DEMO-2001")
    shop.add_shipment(db, admin, pads, "DEMOTRACK2001", (today + timedelta(days=2)).isoformat(), 2)
    shop.receive(db, admin, pads, secrets.token_urlsafe(24), 1, 0, b3.id)
    shop.add_line(db, admin, wagon, "DEMO PARTS CO", "Oxygen sensor", 1, "DEMO-2002")
    # Hatchback: a mirror that is late.
    mirror = shop.add_line(db, admin, hatch, "DEMO PARTS CO", "Driver side mirror", 1, "DEMO-2003")
    shop.add_shipment(db, admin, mirror, "DEMOTRACK2003", (today - timedelta(days=1)).isoformat(), 1)

    if db.query(ShopPriority).count() == 0:
        for u in (wagon, hatch, minivan):
            ready.mark(db, admin, u)
        ready.set_action(db, admin, wagon, "Fit rear brake pads when the second set arrives", "Trevor",
                         (today + timedelta(days=3)).isoformat())
        ready.set_action(db, admin, hatch, "Chase the vendor about the mirror", "Steve", (today - timedelta(days=1)).isoformat())
    db.commit()
    print(f"Added {len(made)} demo vehicles; top-five list has {db.query(ShopPriority).count()} cars.")


if __name__ == "__main__":
    main()
