"""
Public access through Cloudflare Tunnel and Access (D-APP-52; docs/public_access.md). Acceptance tests run in isolation:
real RSA keys made with openssl, real RS256 tokens, the real app behind the origin check. No network, no Cloudflare.

Covers: authorized access, unauthorized rejection (missing, forged, tampered, expired, wrong audience or issuer, unknown
key, "none" algorithm), bypass of Access, machine endpoints kept off the public listener, employee versus administrator
permissions and vehicle cost confidentiality behind Access, sign-out, deep links through sign-in, and the home-screen
manifest and icons.
"""
import base64
import json
import subprocess
import time

import pytest
from fastapi.testclient import TestClient

from app import cf_access as cfa
from app.main import app as fastapi_app

TEAM = "mudbugs-test.cloudflareaccess.com"
AUD = "aud-tag-for-tests"
PASSWORD = "Correct-Horse-Battery-9"


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


@pytest.fixture(scope="module")
def keypair(tmp_path_factory):
    d = tmp_path_factory.mktemp("keys")
    key = d / "k.pem"
    subprocess.run(["openssl", "genrsa", "-out", str(key), "2048"], check=True, capture_output=True)
    text = subprocess.run(["openssl", "rsa", "-in", str(key), "-noout", "-text"], check=True, capture_output=True,
                          text=True).stdout
    mod = text.split("modulus:")[1].split("publicExponent")[0]
    n = int("".join(mod.split()).replace(":", ""), 16)
    e = int(text.split("publicExponent:")[1].split()[0])
    other = d / "other.pem"
    subprocess.run(["openssl", "genrsa", "-out", str(other), "2048"], check=True, capture_output=True)
    return {"pem": key, "other": other, "n": n, "e": e}


def jwks(kp, kid="k1"):
    nb = kp["n"].to_bytes((kp["n"].bit_length() + 7) // 8, "big")
    eb = kp["e"].to_bytes((kp["e"].bit_length() + 7) // 8, "big")
    return {"keys": [{"kty": "RSA", "kid": kid, "alg": "RS256", "n": _b64(nb), "e": _b64(eb)}]}


def token(kp, *, pem=None, kid="k1", alg="RS256", iss=f"https://{TEAM}", aud=AUD, exp=None, email="tech@mudbugs.test",
          tamper=False, **extra):
    now = int(time.time())
    header = _b64(json.dumps({"alg": alg, "kid": kid, "typ": "JWT"}).encode())
    claims = {"iss": iss, "aud": [aud], "exp": exp if exp is not None else now + 600, "iat": now, "nbf": now,
              "email": email, **extra}
    payload = _b64(json.dumps(claims).encode())
    signing_input = f"{header}.{payload}".encode()
    sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(pem or kp["pem"])], input=signing_input,
                         check=True, capture_output=True).stdout
    if tamper:
        payload = _b64(json.dumps({**claims, "email": "owner@mudbugs.test"}).encode())
    return f"{header}.{payload}.{_b64(sig)}"


def guarded(kp, fetch=None):
    """The real app behind the origin check, as the public listener would run it."""
    keys = cfa.Keys(fetch or (lambda: jwks(kp)))
    return cfa.AccessMiddleware(fastapi_app, TEAM, AUD, deny_prefixes=["/api/"], keys=keys)


def client(kp, tok=None, fetch=None):
    headers = {"Origin": "http://testserver"}
    if tok:
        headers[cfa.HEADER] = tok
    return TestClient(guarded(kp, fetch), headers=headers)


# --- the token check ------------------------------------------------------------------------------------------------------

def test_a_valid_access_token_reaches_the_app(keypair, _override_db):
    r = client(keypair, token(keypair)).get("/login")
    assert r.status_code == 200 and "Sign in" in r.text


@pytest.mark.parametrize("case", ["missing", "other_key", "tampered", "expired", "wrong_aud", "wrong_iss", "unknown_kid",
                                  "alg_none", "garbage"])
def test_requests_without_a_valid_token_are_refused_before_the_app(keypair, _override_db, case):
    now = int(time.time())
    tok = {"missing": None,
           "other_key": token(keypair, pem=keypair["other"]),
           "tampered": token(keypair, tamper=True),
           "expired": token(keypair, exp=now - 3600),
           "wrong_aud": token(keypair, aud="someone-elses-app"),
           "wrong_iss": token(keypair, iss="https://evil.cloudflareaccess.com"),
           "unknown_kid": token(keypair, kid="k9"),
           "alg_none": token(keypair).split(".")[0][:0] + _b64(b'{"alg":"none","kid":"k1"}') + "." +
                       token(keypair).split(".")[1] + ".",
           "garbage": "not-a-jwt"}[case]
    r = client(keypair, tok).get("/login")
    assert r.status_code == 403 and r.text == "Access refused."               # no detail about why


def test_a_key_rotation_is_picked_up_and_an_unreachable_key_service_fails_closed(keypair, _override_db):
    calls = {"n": 0}

    def rotating():
        calls["n"] += 1
        return jwks(keypair, kid="k1" if calls["n"] == 1 else "k2")
    c = client(keypair, fetch=rotating)
    assert c.get("/login", headers={cfa.HEADER: token(keypair, kid="k1")}).status_code == 200
    assert c.get("/login", headers={cfa.HEADER: token(keypair, kid="k2")}).status_code == 200   # unknown kid -> refetch
    assert calls["n"] == 2

    def down():
        raise OSError("network down")
    assert client(keypair, token(keypair), fetch=down).get("/login").status_code == 403


def test_machine_endpoints_are_not_reachable_on_the_public_listener_even_with_a_token(keypair, _override_db):
    r = client(keypair, token(keypair)).post("/api/frazer-helper/runs", headers={"Authorization": "Bearer x"})
    assert r.status_code == 403 and r.text == "Not available here."


# --- the app behind Access: sign-in, roles, confidentiality, sign-out, deep links -------------------------------------------

def _user(_override_db, username, role):
    from app.models.enums import UserRole
    from app.services import user_service
    s = _override_db()
    user_service.create_user(s, username=username, display_name=username.title(), role=UserRole(role), password=PASSWORD,
                             must_change_password=False)
    s.commit()
    s.close()


def test_employee_and_administrator_permissions_are_unchanged_behind_access(keypair, _override_db):
    _user(_override_db, "tech", "employee")
    _user(_override_db, "boss", "admin")
    emp = client(keypair, token(keypair))
    assert emp.post("/login", data={"username": "tech", "password": PASSWORD}, follow_redirects=False).status_code == 303
    assert emp.get("/", follow_redirects=False).headers["location"] == "/purchases/new"     # employee home (configurable)
    assert emp.get("/units/", follow_redirects=False).status_code == 403                    # admin-only module
    assert emp.get("/purchases/").status_code == 200
    boss = client(keypair, token(keypair, email="owner@mudbugs.test"))
    assert boss.post("/login", data={"username": "boss", "password": PASSWORD}, follow_redirects=False).status_code == 303
    assert boss.get("/units/").status_code == 200


def test_vehicle_acquisition_cost_stays_hidden_from_employees_behind_access(keypair, admin_client, db):
    """V2-01C is the prerequisite (D-APP-52): behind Access an employee still never sees a vehicle purchase's cost."""
    from tests.test_v2_01c_vehicle_cost_visibility import leaks, vehicle
    p = vehicle(admin_client, db)                                              # $6,500 + $200 + $75
    from app.models.enums import UserRole
    from app.services import user_service
    user_service.create_user(db, username="tech", display_name="Tech", role=UserRole.employee, password=PASSWORD,
                             must_change_password=False)
    db.commit()
    emp = client(keypair, token(keypair))
    emp.post("/login", data={"username": "tech", "password": PASSWORD}, follow_redirects=False)
    assert leaks(emp.get("/purchases/").text) == [] and leaks(emp.get(f"/purchases/{p.id}/edit").text) == []
    assert "6500.00" in admin_client.get(f"/purchases/{p.id}/edit").text      # administrators still see it


def test_sign_out_ends_the_app_session_but_access_still_guards_the_site(keypair, _override_db):
    _user(_override_db, "tech", "employee")
    c = client(keypair, token(keypair))
    c.post("/login", data={"username": "tech", "password": PASSWORD}, follow_redirects=False)
    assert c.get("/purchases/").status_code == 200
    out = c.post("/logout", follow_redirects=False)
    assert out.status_code in (302, 303)
    assert c.get("/purchases/", follow_redirects=False).headers["location"].startswith("/login")
    c.headers.pop(cfa.HEADER)
    assert c.get("/login").status_code == 403                                  # without Access, not even the login page


def test_a_deep_link_survives_sign_in(keypair, _override_db):
    _user(_override_db, "tech", "employee")
    c = client(keypair, token(keypair))
    r = c.get("/shop/readiness/?x=1", follow_redirects=False)
    assert r.status_code == 303 and "next=" in r.headers["location"]
    login = c.post("/login?" + r.headers["location"].split("?", 1)[1],
                   data={"username": "tech", "password": PASSWORD,
                         "next": "/shop/readiness/?x=1"}, follow_redirects=False)
    assert login.headers["location"] == "/shop/readiness/?x=1"


def test_the_home_screen_manifest_and_icons_are_served(keypair, _override_db):
    c = client(keypair, token(keypair))
    m = c.get("/static/manifest.webmanifest")
    assert m.status_code == 200 and json.loads(m.text)["display"] == "standalone"
    for p in ("/static/icons/icon-192.png", "/static/icons/icon-512.png", "/static/icons/apple-touch-icon.png"):
        assert c.get(p).status_code == 200
    page = c.get("/login").text
    assert 'rel="manifest"' in page and 'rel="apple-touch-icon"' in page and 'name="viewport"' in page


def test_half_a_configuration_or_insecure_cookies_refuse_to_start():
    with pytest.raises(RuntimeError, match="both"):
        cfa.check_settings(TEAM, "", True)
    with pytest.raises(RuntimeError, match="both"):
        cfa.check_settings("", AUD, True)
    with pytest.raises(RuntimeError, match="SESSION_COOKIE_SECURE"):
        cfa.check_settings(TEAM, AUD, False)
    assert cfa.check_settings(TEAM, AUD, True) is True and cfa.check_settings("", "", False) is False
