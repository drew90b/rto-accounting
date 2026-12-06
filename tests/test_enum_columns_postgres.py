"""
Opt-in PostgreSQL regression (known defect since v0.3.0): every enum column was built by the Alembic chain as varchar, but
27 model columns declared native Postgres enums. Single-row inserts worked; a flush of two or more rows of the same model
used a multi-row INSERT that cast values to a native enum type, which fails on a migrated database ("type ... does not
exist"). Stored values (the enum NAME) are unchanged by the fix.

Set ENUM_PG_URL to a DISPOSABLE database migrated to head. Skipped otherwise. Never point it at the live database.
"""
import os
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import Enum, create_engine, text
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: registers all models with Base
from app.database import Base
from app.models.enums import BusinessLine, PurchaseCategory, ReviewStatus, TransactionType, UnitStatus, UnitType
from app.models.purchase import Purchase
from app.models.transaction import Transaction
from app.models.unit import Unit
from app.models.vendor import Vendor

URL = os.environ.get("ENUM_PG_URL")
pytestmark = pytest.mark.skipif(not URL, reason="ENUM_PG_URL (a disposable migrated PostgreSQL database) is not set")


@pytest.fixture
def pg():
    assert "rto_accounting_dev" not in URL, "refusing the live database"
    db = sessionmaker(bind=create_engine(URL))()
    try:
        yield db
    finally:
        db.rollback()
        db.close()


def test_every_enum_column_matches_the_migrated_varchar(pg):
    for table in Base.metadata.sorted_tables:
        for col in table.columns:
            if not isinstance(col.type, Enum):
                continue
            kind, length = pg.execute(text("select data_type, character_maximum_length from information_schema.columns "
                                           "where table_name=:t and column_name=:c"), {"t": table.name, "c": col.name}).one()
            assert kind == "character varying", (table.name, col.name, kind)
            assert col.type.native_enum is False, f"{table.name}.{col.name} declares a native enum"
            assert col.type.length == length, (table.name, col.name, col.type.length, length)


def test_several_rows_of_each_model_flush_together_and_store_the_enum_name(pg):
    v = Vendor(name="ENUM REGRESSION VENDOR")
    pg.add(v)
    pg.flush()
    units = [Unit(unit_type=UnitType.car, business_line=BusinessLine.car, status=UnitStatus.in_repair) for _ in range(3)]
    purchases = [Purchase(purchase_date=date(2026, 11, 8), purchaser="T", vendor_id=v.id, amount=Decimal("5"),
                          category=PurchaseCategory.parts_rto_car_repair) for _ in range(3)]
    txns = [Transaction(transaction_date=date(2026, 11, 8), transaction_type=TransactionType.purchase,
                        business_line=BusinessLine.car, amount=Decimal("5"), vendor_id=v.id) for _ in range(3)]
    pg.add_all(units + purchases + txns)
    pg.flush()                                              # multi-row INSERTs
    assert pg.execute(text("select distinct category, review_status from purchases where vendor_id=:v"), {"v": v.id}).all() \
        == [("parts_rto_car_repair", "pending")]
    assert pg.execute(text("select distinct transaction_type, business_line from transactions where vendor_id=:v"),
                      {"v": v.id}).all() == [("purchase", "car")]
    assert {r[0] for r in pg.execute(text("select status from units where id = any(:ids)"), {"ids": [u.id for u in units]})} == {"in_repair"}
