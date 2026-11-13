"""
Real concurrency on PostgreSQL (opt-in): SHOP_PG_URL must point at a DISPOSABLE database already migrated to head.
Two people receive the last outstanding unit at the same moment, and one phone sends the same form twice at once.
Skipped when SHOP_PG_URL is not set.
"""
import os
import threading
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.models.enums import BusinessLine, UnitStatus, UnitType, UserRole
from app.models.shop import ShopOrderLine, ShopReceipt
from app.models.unit import Unit
from app.models.user import User
from app.services import shop_service as svc
from app.services import user_service
from tests.conftest import TEST_PASSWORD

PG = os.environ.get("SHOP_PG_URL")
pytestmark = pytest.mark.skipif(not PG, reason="SHOP_PG_URL (a disposable, migrated PostgreSQL database) is not set")


def _setup(S, engine):
    with engine.begin() as c:
        c.execute(text("TRUNCATE shop_receipts, shop_shipment_lines, shop_shipments, shop_order_lines, shop_orders, shop_locations, "
                       "units, vendors, users RESTART IDENTITY CASCADE"))
    s = S()
    user_service.create_user(s, username="pgshop", display_name="pgshop", role=UserRole.admin, password=TEST_PASSWORD,
                             must_change_password=False)
    s.commit()
    user = s.query(User).one()
    unit = Unit(unit_type=UnitType.car, business_line=BusinessLine.car, vin_serial="PGTESTVIN1", status=UnitStatus.in_repair,
                acquisition_cost=Decimal("1.00"))
    s.add(unit)
    s.flush()
    loc = svc.add_location(s, user, "Bin B3")
    line = svc.add_line(s, user, unit, "PGVENDOR", "Rotor", 2, "PG-1")
    svc.receive(s, user, line, "first-token-0001", 1, 0, loc.id)
    s.commit()
    ids = (line.id, loc.id, user.id)
    s.close()
    return ids


def _race(S, line_id, loc_id, user_id, tokens):
    barrier, results = threading.Barrier(len(tokens)), []

    def worker(token):
        sess = S()
        try:
            user, line = sess.get(User, user_id), sess.get(ShopOrderLine, line_id)
            barrier.wait()
            try:
                _, created = svc.receive(sess, user, line, token, 1, 0, loc_id)
                sess.commit()
                results.append("created" if created else "repeat")
            except svc.ShopError:
                sess.rollback()
                results.append("refused")
        finally:
            sess.close()

    threads = [threading.Thread(target=worker, args=(t,)) for t in tokens]
    [t.start() for t in threads]
    [t.join() for t in threads]
    return sorted(results)


def test_two_people_receiving_the_last_unit_one_wins():
    engine = create_engine(PG)
    S = sessionmaker(bind=engine)
    line_id, loc_id, user_id = _setup(S, engine)
    assert _race(S, line_id, loc_id, user_id, ["phone-a-token-0001", "phone-b-token-0001"]) == ["created", "refused"]
    s = S()
    assert s.query(ShopReceipt).count() == 2
    assert svc.view_line(s.get(ShopOrderLine, line_id)).outstanding == 0
    s.close()


def test_the_same_form_sent_twice_at_once_counts_once():
    engine = create_engine(PG)
    S = sessionmaker(bind=engine)
    line_id, loc_id, user_id = _setup(S, engine)
    assert _race(S, line_id, loc_id, user_id, ["same-token-000001", "same-token-000001"]) == ["created", "repeat"]
    s = S()
    assert s.query(ShopReceipt).count() == 2
    s.close()
