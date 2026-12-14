"""
Cloudflare Access origin validation (D-APP-52; docs/public_access.md).

When the app is reached through Cloudflare Tunnel, Cloudflare Access signs every request it lets through with a JWT in
the `Cf-Access-Jwt-Assertion` header. This middleware verifies that token at the origin, so a request that did not pass
through Cloudflare Access (a bypass of the tunnel, a misconfigured route, a local process) is refused before the app
sees it. The app's own sign-in and roles still apply after this check; Access decides who may reach the site, the app
decides what each person may do.

Rules enforced (only when CF_ACCESS_TEAM_DOMAIN and CF_ACCESS_AUD are set; otherwise this module does nothing, which is
how the Tailscale listener runs):
  - The header must be present and hold a JWT signed RS256 by one of the team's current Access keys (fetched from
    https://<team>.cloudflareaccess.com/cdn-cgi/access/certs, cached, refreshed when an unknown key id appears).
  - iss must be the team domain; aud must contain the application's AUD tag; exp must be in the future and nbf/iat
    not in the future (60 s clock allowance).
  - Paths under PUBLIC_DENY_PREFIXES (default: the Frazer helper API) are refused on this listener whatever the token:
    machine endpoints stay on the tailnet.
  - The verified identity (email) is placed in scope["cf_access_email"] for audit; it does not sign anyone in.
  - Failures answer 403 with a short text and no detail about why.

RS256 verification is implemented here with Python integers (RSASSA-PKCS1-v1_5 with SHA-256, RFC 8017 §8.2.2), so the
app needs no new cryptography dependency. Only verification is done; the app never signs tokens.
"""
import base64
import hashlib
import hmac
import json
import threading
import time
from typing import Callable, Optional

from starlette.responses import PlainTextResponse

HEADER = "cf-access-jwt-assertion"
LEEWAY = 60
CACHE_SECONDS = 3600
# DER prefix of DigestInfo for SHA-256 (RFC 8017 §9.2, note 1)
_SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")


class InvalidToken(Exception):
    pass


def _b64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _int(s: str) -> int:
    return int.from_bytes(_b64(s), "big")


def rs256_verify(signing_input: bytes, signature: bytes, n: int, e: int) -> bool:
    k = (n.bit_length() + 7) // 8
    if len(signature) != k:
        return False
    s = int.from_bytes(signature, "big")
    if s >= n:
        return False
    em = pow(s, e, n).to_bytes(k, "big")
    digest_info = _SHA256_PREFIX + hashlib.sha256(signing_input).digest()
    expected = b"\x00\x01" + b"\xff" * (k - len(digest_info) - 3) + b"\x00" + digest_info
    return k >= len(digest_info) + 11 and hmac.compare_digest(em, expected)


class Keys:
    """The team's Access signing keys: kid -> (n, e). `fetch` returns the JWKS document (dict)."""

    def __init__(self, fetch: Callable[[], dict], cache_seconds: int = CACHE_SECONDS):
        self._fetch, self._ttl = fetch, cache_seconds
        self._keys: dict = {}
        self._at = 0.0
        self._lock = threading.Lock()

    def _load(self) -> None:
        doc = self._fetch()
        keys = {}
        for k in doc.get("keys", []):
            if k.get("kty") == "RSA" and k.get("kid") and k.get("n") and k.get("e"):
                keys[k["kid"]] = (_int(k["n"]), _int(k["e"]))
        if not keys:
            raise InvalidToken("no signing keys")
        self._keys, self._at = keys, time.time()

    def get(self, kid: str):
        with self._lock:
            if not self._keys or time.time() - self._at > self._ttl or kid not in self._keys:
                self._load()
            return self._keys.get(kid)


def verify(token: str, keys: Keys, issuer: str, audience: str, now: Optional[float] = None) -> dict:
    now = time.time() if now is None else now
    try:
        h64, p64, s64 = token.split(".")
        header, claims, sig = json.loads(_b64(h64)), json.loads(_b64(p64)), _b64(s64)
    except Exception:
        raise InvalidToken("malformed")
    if header.get("alg") != "RS256" or not header.get("kid"):
        raise InvalidToken("algorithm")
    key = keys.get(header["kid"])
    if key is None or not rs256_verify(f"{h64}.{p64}".encode(), sig, *key):
        raise InvalidToken("signature")
    if claims.get("iss") != issuer:
        raise InvalidToken("issuer")
    aud = claims.get("aud")
    if audience not in (aud if isinstance(aud, list) else [aud]):
        raise InvalidToken("audience")
    if not isinstance(claims.get("exp"), (int, float)) or claims["exp"] < now - LEEWAY:
        raise InvalidToken("expired")
    for f in ("nbf", "iat"):
        if isinstance(claims.get(f), (int, float)) and claims[f] > now + LEEWAY:
            raise InvalidToken("not yet valid")
    return claims


def https_fetch(team_domain: str, url: str = "") -> Callable[[], dict]:
    def fetch() -> dict:
        import httpx
        r = httpx.get(url or f"https://{team_domain}/cdn-cgi/access/certs", timeout=10)
        r.raise_for_status()
        return r.json()
    return fetch


def check_settings(team_domain: str, audience: str, cookie_secure: bool) -> bool:
    """Start-up check for the public listener. True when Access is configured; refuses half a configuration, and Access
    without HTTPS-only cookies, rather than running unprotected."""
    if bool(team_domain) != bool(audience):
        raise RuntimeError("Set both CF_ACCESS_TEAM_DOMAIN and CF_ACCESS_AUD, or neither.")
    if team_domain and not cookie_secure:
        raise RuntimeError("The Cloudflare Access listener must run with SESSION_COOKIE_SECURE=true (HTTPS only).")
    return bool(team_domain)


class AccessMiddleware:
    """Pure ASGI. Refuses any HTTP request without a valid Access token, and any request to a denied prefix."""

    def __init__(self, app, team_domain: str, audience: str, deny_prefixes=(), keys: Optional[Keys] = None,
                 certs_url: str = ""):
        self.app = app
        self.issuer = f"https://{team_domain}"
        self.audience = audience
        self.deny = tuple(p for p in deny_prefixes if p)
        self.keys = keys or Keys(https_fetch(team_domain, certs_url))

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        if self.deny and scope["path"].startswith(self.deny):
            return await PlainTextResponse("Not available here.", status_code=403)(scope, receive, send)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        token = headers.get(HEADER, "")
        try:
            claims = verify(token, self.keys, self.issuer, self.audience)
        except Exception:
            return await PlainTextResponse("Access refused.", status_code=403)(scope, receive, send)
        scope["cf_access_email"] = claims.get("email", "")
        return await self.app(scope, receive, send)
