"""
The independent LSW release (D-APP-62/63): the same code ships from production's version (mp01) and from the development
line. A responsibility whose source module is absent is dormant: not listed, not evaluated, not assignable. The migration
lsw00 creates exactly what sw01 + lsw01 create (the PostgreSQL rehearsal compares the schemas; this checks the files).
Synthetic data only.
"""
import ast
import glob
import importlib.util

from app.services import standard_work_service as svc
from tests.test_standard_work import assign, loc, user

DORMANT_WHEN_MISSING = {
    "collections_followup": "app.services.collections_service",
    "shop_readiness": "app.services.readiness_service",
    "ad_verification": "app.services.listing_service",
}


def _present(module):
    try:
        return importlib.util.find_spec(module) is not None
    except ModuleNotFoundError:
        return False


def test_a_responsibility_is_active_exactly_when_its_module_is_in_this_version():
    for key, module in DORMANT_WHEN_MISSING.items():
        assert (key in svc.RESPONSIBILITIES) == _present(module), key
    for key in ("frazer_exports", "purchase_review", "review_questions", "feedback_response"):   # need only production's modules
        assert key in svc.RESPONSIBILITIES


def test_a_dormant_responsibility_cannot_be_opened_or_assigned(admin_client, db):
    dormant = [k for k, m in DORMANT_WHEN_MISSING.items() if not _present(m)]
    for key in dormant:
        assert admin_client.get(f"/standard-work/{key}", follow_redirects=False).status_code == 303
        r = assign(admin_client, key, user(db, "testadmin"))
        assert r.status_code == 303 and "saved" not in loc(r)
        assert svc.assignment(db, key) is None
    assert all(r.r.key not in dormant for r in svc.board(db, user(db, "testadmin"))["rows"])


def _creates(path):
    src = open(path).read()
    tree = ast.parse(src)
    tables = {n.args[0].value for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "create_table"}
    cols = {n.args[1].args[0].value for n in ast.walk(tree)
            if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "add_column"}
    return tables, cols


def test_lsw00_creates_what_sw01_and_lsw01_create_and_every_object_is_guarded():
    files = {f.split("/")[-1].split("_")[0]: f for f in glob.glob("alembic/versions/*.py")}
    t0, c0 = _creates(files["lsw00"])
    assert len(t0) == 8 and c0 == {"provisional"}
    if "sw01" in files:                                         # development line: the same objects, joined by lswm1
        t1, c1 = _creates(files["sw01"])
        t2, c2 = _creates(files["lsw01"])
        assert t0 == t1 | t2 and c0 == c1 | c2
        merge = open(files["lswm1"]).read()
        assert 'down_revision = ("lsw01", "lsw00")' in merge
    for name in ("lsw00", "sw01", "lsw01"):
        if name in files:
            src = open(files[name]).read()
            assert src.count("op.create_table(") == src.count("if _missing(")          # each table only if missing
            assert "if not _has_column(" in src or "add_column" not in src
