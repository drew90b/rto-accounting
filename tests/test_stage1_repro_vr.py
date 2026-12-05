"""Stage 1 (audit C-F3 / O-F01): a vehicle list with one stock listed twice, parsed from a real CSV through intake."""
from app.models.vehicle_recon import VrSnapshot
from tests import vr_fixtures as f
from tests.test_vehicle_recon_integration import contracts_v1, upload


def dup_vehicles():
    return f.vehicles_csv([f.vehicle("20001", 11), f.vehicle("20002", 12), f.vehicle("20002", 12)])


def test_duplicate_stock_upload_does_not_discard_the_good_upload_or_crash_refresh(admin_client, db):
    assert upload(admin_client, contracts_v1(), "frazer-customer-balances-2026-11-08.csv").status_code == 303
    assert upload(admin_client, dup_vehicles(), "frazer-vehicles-2026-11-08.csv").status_code == 303
    page = admin_client.get("/vehicles/")
    assert page.status_code == 200
    r = admin_client.post("/vehicles/refresh", follow_redirects=False)
    assert r.status_code == 303
    page = admin_client.get("/vehicles/").text
    assert db.query(VrSnapshot).filter(VrSnapshot.source_type == "frazer_contracts").count() == 1   # the good upload is used
    assert "appears twice" in page                                                                # the bad one says why
