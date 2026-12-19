"""D-APP-65 (permanent): the suite refuses production and the real-data preview."""

from tests import db_guard as g

SAFE = "postgresql+psycopg2://u:p@127.0.0.1:55432/rto_scratch"


def test_clean_and_throwaway_environments_pass():
    assert g.problems({}) == []
    assert g.problems({"RTO_TEST_POSTGRES_URL": SAFE, "VR_PG_URL": SAFE, "DATABASE_URL": "sqlite:///x.db"}) == []
    assert g.problems({"STORAGE_DIR": "/tmp/test-storage"}) == []


def test_preview_database_refused():
    p = g.problems({"DATABASE_URL": "postgresql+psycopg2://u:p@127.0.0.1:54351/rto_live_preview"})
    assert p == ["DATABASE_URL names a protected database"]


def test_production_database_and_port_refused():
    p = g.problems({"SHOP_PG_URL": "postgresql://u:p@localhost:5432/rto_accounting_dev"})
    assert "SHOP_PG_URL names a protected database" in p
    assert any("port 5432" in x for x in p)
    assert g.problems({"VR_PG_URL": "postgresql://u:p@localhost/anything"})  # default port is production's


def test_leaked_preview_settings_and_storage_refused():
    assert g.problems({"LIVE_PORT": "8098"})
    assert g.problems({"STORAGE_DIR": "/home/drew/rto-live-preview/files"})
    assert g.problems({"STORAGE_DIR": "/home/drew/projects/rto/storage/receipts"})


def test_messages_never_contain_the_url_or_password():
    p = g.problems({"DATABASE_URL": "postgresql://user:s3cret@h:5432/rto_live_preview"})
    assert p and not any("s3cret" in x or "user" in x for x in p)
