"""
Stage 1 stabilisation (audit 2026-12-05: Carbon F3 / A7, Opus F-07). The dashboard figures keep their calculations; their
labels now say what each one covers and what it leaves out. Nothing is fetched from Frazer or inferred. Synthetic data only.
"""
import re
from decimal import Decimal

from tests.test_dashboard_metrics import make_unit


def text(r):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r.text))


def test_collections_and_delinquency_say_they_are_app_records_only(admin_client):
    t = text(admin_client.get("/"))
    assert "Payments recorded in this app" in t and "Frazer collections are not included" in t
    assert "Delinquent balance in app lease records" in t and "Frazer contracts are not included" in t


def test_inventory_investment_names_units_with_no_cost_and_the_status_source(admin_client, db):
    make_unit(db, status="acquired", acquisition_cost=Decimal("1000.00"))
    make_unit(db, status="acquired", acquisition_cost=None)
    make_unit(db, status="in_repair", acquisition_cost=None)
    make_unit(db, status="sold", acquisition_cost=None)            # not in the figure, not counted
    db.commit()
    t = text(admin_client.get("/"))
    assert "$1,000.00" in t
    assert "2 units have no acquisition cost recorded and are not included" in t
    assert "statuses as recorded in this app" in t


def test_no_missing_cost_note_when_every_unit_has_a_cost(admin_client, db):
    make_unit(db, status="acquired", acquisition_cost=Decimal("1000.00"))
    db.commit()
    assert "no acquisition cost recorded" not in text(admin_client.get("/"))
