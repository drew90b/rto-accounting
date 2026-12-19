"""
Refuse to run the test suite against production or the real-data preview (Drew, D-APP-65, permanent).

Tests use an in-memory SQLite database. A few opt-in PostgreSQL tests read a
URL from the environment (RTO_TEST_POSTGRES_URL, VR_PG_URL, *_PG_URL). On
2026-12-18 one full run inherited the preview's settings from the shell that
had loaded them; nothing was written, but only by luck. This module is imported
by conftest.py before the application, so the check runs before any engine,
storage folder or route exists.

Rules (any one stops the run):
- a database URL in DATABASE_URL, RTO_TEST_POSTGRES_URL or any *_PG_URL /
  *POSTGRES_URL variable names a protected database (production
  rto_accounting*, the preview rto_live*, anything named prod or preview);
- such a URL points at the production cluster's port 5432;
- STORAGE_DIR points into the production or preview storage folders;
- a preview-only setting is present (LIVE_PORT, CF_ACCESS_AUD,
  CF_ACCESS_TEAM_DOMAIN, PUBLIC_BASE_URL): the preview's settings leaked
  into this shell.
Throwaway databases (for example rto_scratch on port 55432) stay allowed.
"""

import re
from urllib.parse import urlsplit

PROTECTED_NAME = re.compile(r"rto_accounting|rto_live|prod|preview", re.I)
PROTECTED_PORTS = {"5432"}
PROTECTED_STORAGE = ("/home/drew/projects/rto/storage", "/home/drew/rto-live-preview", "/srv/rto", "/var/lib/rto")
PREVIEW_MARKERS = ("LIVE_PORT", "CF_ACCESS_AUD", "CF_ACCESS_TEAM_DOMAIN", "PUBLIC_BASE_URL")


def _url_vars(env) -> list:
    names = ["DATABASE_URL"] + [k for k in env if k.endswith("_PG_URL") or k.endswith("POSTGRES_URL")]
    return [(k, env[k]) for k in dict.fromkeys(names) if env.get(k)]


def problems(env) -> list:
    """Every reason the environment is unsafe for tests (names only; never a URL or secret)."""
    found = []
    for name, url in _url_vars(env):
        if url.startswith("sqlite"):
            continue
        try:
            parts = urlsplit(url)
            db, port = (parts.path or "").lstrip("/"), str(parts.port or "5432")
        except ValueError:
            found.append(f"{name} is not a readable database URL")
            continue
        if PROTECTED_NAME.search(db):
            found.append(f"{name} names a protected database")
        if port in PROTECTED_PORTS:
            found.append(f"{name} points at the production database server (port {port})")
    storage = env.get("STORAGE_DIR") or ""
    if storage and any(storage.rstrip("/").startswith(p) for p in PROTECTED_STORAGE):
        found.append("STORAGE_DIR points into production or preview storage")
    leaked = [k for k in PREVIEW_MARKERS if env.get(k)]
    if leaked:
        found.append("preview settings are loaded in this shell (" + ", ".join(leaked) + ")")
    return found


def check(env) -> None:
    found = problems(env)
    if found:
        import pytest
        pytest.exit("REFUSING TO RUN TESTS (D-APP-65): " + "; ".join(found)
                    + ". Open a fresh shell that has not loaded live.cfg or production settings.", returncode=4)
