"""
C-09C (benchmark, 2026-12-05): an undated Frazer snapshot must not appear as any month's evidence in the CPA workbook.

The upload is kept as it is. Until someone supplies a supported export date it belongs to no month: it is not counted toward
a month's snapshot record, and the workbook lists it only in a separate "not assigned to any month" table. Once a date is
supplied, it is attributed to that month only. Synthetic data only.
"""
import io
from datetime import date

import openpyxl

import tests.test_guided_preparation as T
from app.models.frazer_intake import FrazerUpload
from tests.frazer_fixtures import customer_nov8, customers_nov8_csv, vehicle, vehicles_csv

UNDATED = "vehicles_dec_undated.csv"


def tab6(client, month):
    r = client.get(f"/finance/review/cpa-pack.xlsx?month={month}")
    assert r.status_code == 200
    rows = [[c for c in r_ if c not in (None, "")] for r_ in openpyxl.load_workbook(io.BytesIO(r.content))["6_Snapshots_And_Evidence"].iter_rows(values_only=True)]
    """-> (rows of the month's snapshot table, rows of the unassigned table, the unassigned heading or None)"""
    month_rows, unassigned, heading, part = [], [], None, None
    for row in rows:
        if not row:
            continue
        first = str(row[0])
        if first == "Snapshot" and part is None:
            part = "month"
            continue
        if first.startswith("Uploads with no supported export date"):
            heading, part = first, "unassigned_head"
            continue
        if part == "unassigned_head" and first == "Snapshot":
            part = "unassigned"
            continue
        if first == "Record":
            break
        if part == "month":
            month_rows.append(row)
        elif part == "unassigned":
            unassigned.append(row)
    return month_rows, unassigned, heading


def files(rows):
    return [r[1] for r in rows if len(r) > 1]


def vehicle_record(db, month):
    data = T.svc.build_review(db, month, date(2026, 12, 3), sync=False)
    return next(r for r in data["records"] if r["key"] == "frazer_vehicles")


def setup(client):
    T.upload(client, customers_nov8_csv([customer_nov8()]), "frazer-customer-balances-as-of-2026-11-30.CSV")
    T.upload(client, vehicles_csv([vehicle(**{"Stock #": "10002"})]), "frazer-vehicles-2026-11-30.csv")
    T.upload(client, vehicles_csv([vehicle(**{"Stock #": str(20000 + i)}) for i in range(5)]), UNDATED)   # no date anywhere


def test_an_undated_upload_is_not_presented_or_counted_as_november_or_december_evidence(client, db):
    setup(client)
    u = db.query(FrazerUpload).filter(FrazerUpload.original_filename == UNDATED).one()
    assert u.declared_export_date is None
    for month in ("2026-11", "2026-12"):
        month_rows, unassigned, heading = tab6(client, month)
        assert UNDATED not in files(month_rows), (month, month_rows)
        assert files(unassigned) == [UNDATED]
        assert heading and "not assigned to any month" in heading and "not counted" in heading
        assert any("no export date" in str(c) for c in unassigned[0])
    # November keeps its own dated snapshots in its table; December has none
    nov_rows, _, _ = tab6(client, "2026-11")
    assert files(nov_rows) == ["frazer-customer-balances-as-of-2026-11-30.CSV", "frazer-vehicles-2026-11-30.csv"]
    dec_rows, _, _ = tab6(client, "2026-12")
    assert files(dec_rows) == [] and any("No snapshot dated in" in str(r[0]) for r in dec_rows)
    # not counted toward either month's record
    assert vehicle_record(db, T.NOV)["status"] == "received" and "frazer-vehicles-2026-11-30" not in vehicle_record(db, T.NOV)["coverage"]
    assert "not placed in any month" in vehicle_record(db, T.NOV)["detail"]
    dec = vehicle_record(db, date(2026, 12, 1))
    assert dec["status"] == "missing" and "not placed in any month" in dec["detail"]
    # the upload itself is untouched by producing workbooks
    db.expire_all()
    assert db.get(FrazerUpload, u.id).declared_export_date is None


def test_an_upload_stated_as_unknown_stays_unassigned(client, db):
    setup(client)
    u = db.query(FrazerUpload).filter(FrazerUpload.original_filename == UNDATED).one()
    assert T.post(client, "/export-date", month="2026-12", upload_pk=str(u.id), unknown="1",
                  basis="Nobody remembers when this was exported").status_code == 303
    for month in ("2026-11", "2026-12"):
        month_rows, unassigned, _ = tab6(client, month)
        assert UNDATED not in files(month_rows) and files(unassigned) == [UNDATED]
        assert any("Unknown" in str(c) for c in unassigned[0])


def test_a_supplied_date_attributes_the_upload_to_that_month_only(client, db):
    setup(client)
    u = db.query(FrazerUpload).filter(FrazerUpload.original_filename == UNDATED).one()
    before = (u.declared_export_date, u.sha256, u.row_count, u.summary_json)
    assert T.post(client, "/export-date", month="2026-12", upload_pk=str(u.id), export_date="2026-12-02",
                  basis="Belinda's Dec 2 email says she exported it that morning").status_code == 303
    dec_rows, dec_unassigned, dec_heading = tab6(client, "2026-12")
    assert files(dec_rows) == [UNDATED] and dec_unassigned == [] and dec_heading is None
    assert "date supplied by" in dec_rows[0][2] and "Belinda" in dec_rows[0][2] and dec_rows[0][-1] == "No"   # not the month end
    nov_rows, nov_unassigned, nov_heading = tab6(client, "2026-11")
    assert UNDATED not in files(nov_rows) and nov_unassigned == [] and nov_heading is None
    dec = vehicle_record(db, date(2026, 12, 1))
    assert dec["status"] == "partial" and "Dec 2" in dec["coverage"]                       # in December, not month end
    nov = vehicle_record(db, T.NOV)
    assert nov["status"] == "received" and "Dec" not in nov["coverage"]
    db.expire_all()
    u = db.get(FrazerUpload, u.id)
    assert (u.declared_export_date, u.sha256, u.row_count, u.summary_json) == before        # the upload is untouched
