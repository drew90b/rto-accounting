# Public employee access: Cloudflare Tunnel and Cloudflare Access (D-APP-52)

**Status:** prepared and rehearsed in isolation, 2026-12-14. **Nothing is published or deployed.** Every step marked *Drew* needs his explicit approval: DNS, the tunnel, Access policies, production deployment, firewall and Tailscale changes.

**Goal:** employees open the Mudbugs RTO app like a normal website on their phone, with no Tailscale. Tailscale stays for infrastructure management: SSH, administration, the Frazer helper and backups.

## 1. Findings (read-only discovery, 2026-12-14)

No credentials, tokens or secret values were read or displayed.

| Area | Finding |
|---|---|
| Cloudflare | Nothing on the host: no `cloudflared`, no tunnel, no `/etc/cloudflared` or `~/.cloudflared`. No domain is named anywhere in the repository or docs, and whether Mudbugs owns a domain is **unknown**. |
| Production service | systemd `rto-web` runs uvicorn on **100.123.116.111:8000 only** (the Tailscale address), plain HTTP. It waits for `tailscale0` at start. |
| Listening sockets | Tailscale address only: 8000 (production), 8099 (owner preview, synthetic), 8101 (Astra-Lean's prototype). Loopback only: PostgreSQL 5432 (production) and 54351 (development), plus local tooling. **All interfaces:** SSH on port 22 (IPv4 and IPv6). |
| Direct routes | The production app, PostgreSQL, the preview and the QA services are **not reachable from the LAN or the internet** (they are bound to the tailnet or loopback). SSH is reachable from the LAN (`192.168.1.205`); whether the router forwards port 22 from the internet is **unknown** (router not inspected). |
| Firewall | `ufw` installed but **disabled**; `nftables` inactive. The host relies on the router's NAT. Changing this needs Drew. |
| Tailscale | 1.104.6; 5 peers. Serve and Funnel are **off**, so nothing is published from the tailnet. |
| Authentication | App sign-in with username and password (argon2). Lockout after failed attempts. Signed session cookie, 12 h absolute and 30 min idle. SameSite=Lax. With `SESSION_COOKIE_SECURE=true` the cookie becomes `__Host-rto_session`, Secure and HttpOnly. Roles are administrator and employee; default-deny by router, enforced by `tests/test_access.py`. |
| CSRF | Every POST must carry an Origin (or Referer) matching `ALLOWED_ORIGINS` exactly. The public hostname must be added (scheme included). |
| Hard-coded addresses | Application code: none (comments only). Redirects are relative; deep links keep path and query through sign-in. Documentation, the `rto-web` unit and the Frazer helper's Windows script use `100.123.116.111:8000`; these stay valid on the tailnet. |
| Proxy handling | uvicorn currently runs without `--proxy-headers`. The public listener adds it, trusting only `127.0.0.1` (cloudflared on the same host). |
| Uploads and downloads | Receipts up to 10 MB, well under Cloudflare's 100 MB request limit (free plan). Downloads (receipts, CPA workbook) work through the proxy. |
| Machine clients | The Frazer helper (Windows) calls `/api/frazer-helper/` with a bearer token over the tailnet. It stays on Tailscale; the public listener refuses `/api/`. |
| Employee permissions | V2-01C (employees could see vehicle purchase costs) is live in v0.5.0. **The fix rc-0.5.1 is the prerequisite** and awaits independent verification. |
| Mobile | No web app manifest or home-screen icon before this work. Sign-in page is phone-sized. |
| Users | No email column. Cloudflare Access identifies people by email; the app keeps its own usernames. |

## 2. Architecture

```
phone ──HTTPS──> Cloudflare edge ──Access policy (allowed emails, one-time PIN or Google)──>
   Cloudflare Tunnel (outbound from ubuntu-dev; no inbound port) ──> cloudflared (systemd) ──>
   127.0.0.1:8010  rto-web-public (same code, same DB)  ──> app sign-in and roles

Tailscale (unchanged): 100.123.116.111:8000 rto-web (admin, Frazer helper, SSH, backups)
```

- **Two listeners, one app:**
  - **`rto-web`** (tailnet, unchanged).
  - **`rto-web-public`** (`deploy/rto-web-public.service`), on loopback only. It has its own environment file (`deploy/env.public.example`) with HTTPS-only cookies, the public origin, the Access team and AUD, and `/api/` refused. Both use the same database and storage.
- **Origin token validation** (`app/cf_access.py`): every request to the public listener must carry a valid `Cf-Access-Jwt-Assertion`. The token must be signed RS256 by the team's current Access keys, with the right issuer and audience, and must not be expired. Anything else gets 403 before the app sees it. A request that reaches 127.0.0.1:8010 any other way (a local process, a mis-routed tunnel) is refused. The check uses only the Python standard library plus `httpx`, already a dependency. The start-up check refuses a half configuration, or Access without HTTPS-only cookies.
- **Two gates:**
  - **Cloudflare Access** decides who may reach the site: allowed emails, revocable in one place.
  - **The app** decides what each person may do: its own sign-in and roles, unchanged.
- **Tunnel ingress** (`deploy/cloudflared/config.yml.example`): one hostname routes to 127.0.0.1:8010; everything else gets 404. PostgreSQL, SSH, the owner preview, Astra-Lean's prototype, QA and benchmark services are never routed.
- **Recovery:** `cloudflared` runs as a systemd service (`cloudflared service install`) with automatic restart. `rto-web-public` has `Restart=always` and does not depend on Tailscale.
- **Stable links:**
  - **Fixed paths:** the app's paths (`/my-actions/`, `/shop/readiness/`, `/standard-work/<key>`, `/collections/account?...`) are stable, and printed procedures, QR codes and training material can use `PUBLIC_BASE_URL` + path.
  - **Sign-in:** a signed-out deep link returns to the same path and query after sign-in. A `#fragment` is not preserved; link to pages, not anchors.
- **Home screen:** web app manifest, `apple-touch-icon` and a placeholder Mudbugs icon (`app/static/icons/`) for Drew to approve or replace. "Add to Home Screen" on iPhone (Safari Share menu) or "Install app" on Android opens it full-screen.
- **Employee landing:** `EMPLOYEE_HOME` (default unchanged, `/purchases/new`). Set it to `/my-actions/` when standard work ships (rc-0.8.0), so employees open straight to their assigned work.

## 3. Expected recurring costs

| Item | Cost |
|---|---|
| Cloudflare account, DNS, Tunnel | $0 |
| Cloudflare Zero Trust (Access) free plan, up to 50 users | $0 |
| Domain name, if Mudbugs does not already own one | about $10–15 a year at cost (e.g. a `.com` at Cloudflare Registrar) |
| Optional later: Zero Trust pay-as-you-go (over 50 users, longer logs) | about $7 per user per month; not needed now |

**Expected total:** $0 to about $15 a year.

## 4. What Drew must do personally (each needs a browser or sudo; development cannot)

1. **Approve** this design and the deployment of rc-0.5.1 (V2-01C) first.
2. **Domain:** confirm which domain to use, or buy one. Add it to a Cloudflare account and move its nameservers to Cloudflare at the registrar.
3. **Zero Trust:** create the team (free plan), choose the team name, and enable one-time PIN by email (or Google sign-in).
4. **Access application:** a self-hosted app for `app.<domain>`. The policy allows the employees' email addresses (or the business Google Workspace domain). Set the session duration; recommended 30 days on phones. Copy the **AUD tag**.
5. **Tunnel:** create it in the dashboard and install the connector on ubuntu-dev. This step needs sudo: `sudo cloudflared service install <token>`, with the token pasted by Drew and never shared. Add the public hostname `app.<domain>` → `http://127.0.0.1:8010`.
6. **Approve deployment** of the public listener: install `rto-web-public.service` and `.env.public` (sudo).
7. **Employees:** supply each employee's email for the Access policy; create or confirm their app accounts.
8. **Optional hardening:** enable `ufw` (allow SSH from the LAN and the tailnet only) and confirm the router does not forward port 22.

## 5. Remaining risks and blockers

- **Blockers:**
  - V2-01C must be independently verified and deployed first (rc-0.5.1).
  - No domain is known.
  - Cloudflare account, Zero Trust team and tunnel token are Drew's to create.
  - All installs need sudo.
- **Two sign-ins:** Access (email PIN, lasting the Access session) and then the app password.
  - Phones can save the password; the sign-in form supports autofill.
  - The app's 30-minute idle limit will make employees sign in several times a day. **Decision for Drew:** a longer idle limit on the public listener only (proposed 4 hours, with the 12-hour absolute limit unchanged). Later option: trust the Access identity to sign in (needs an email per user and a decision).
- **Untested here:**
  - real iPhone Safari and Android Chrome (rehearsal used Chromium with a phone profile);
  - the real Cloudflare edge, tunnel and Access login;
  - the router's port forwarding;
  - Codex QA must run the device checks.
- **SSH on all interfaces with the firewall off** is the only listener reachable from the LAN. It is not part of this change, but it is the remaining direct route.
- **Single host:** if ubuntu-dev is down, both routes are down. Cloudflare shows an error page; no data is exposed.
- **Cloudflare dependency:** an outage blocks phone access, while Tailscale access continues for administrators.

## 6. Deployment checklist (each step only after Drew's approval)

1. rc-0.5.1 independently verified (Codex QA) and deployed. Confirm an employee cannot see vehicle costs on production.
2. Release containing this change (rc-0.5.2: rc-0.5.1 plus the public-access commits, no migration) independently verified.
3. Backup taken and verified (`rto-backup`).
4. Domain on Cloudflare; Zero Trust team; Access application and policy created; AUD recorded.
5. `.env.public` written (mode 600) from `deploy/env.public.example`; `rto-web-public.service` installed, enabled and started. Check that `ss -ltn` shows 127.0.0.1:8010 only, and that `curl 127.0.0.1:8010/login` gives 403 (no Access token).
6. Tunnel connector installed as a service; hostname mapped to `http://127.0.0.1:8010`. Check from a phone on cellular (not Wi-Fi):
   - the Access login appears;
   - an allowed email gets in and an unlisted email is refused;
   - app sign-in and roles work;
   - a receipt uploads and downloads;
   - sign-out works.
7. Reboot test: after `sudo reboot`, both `rto-web` and `rto-web-public` and the tunnel return without action.
8. Add to Home Screen on one iPhone and one Android phone.
9. Onboard employees: email added to the Access policy, app account created, password set, first sign-in observed.
10. Only then tell employees they no longer need Tailscale. Remove Tailscale from employee phones (Drew; admin machines keep it).

## 7. Rollback

- **Fastest (seconds):** in Cloudflare, disable the Access application's policy or delete the public hostname. The site stops answering, and Tailscale access is unaffected.
- **Host:** `sudo systemctl disable --now cloudflared rto-web-public`. Production on the tailnet (`rto-web`) is never touched by this change.
- **App code:** the public-access code is inert without `CF_ACCESS_*`. If a release must be reverted, switch to the previous tag as in `docs/releases.md`. No migration is involved.
- **Offboarding one person:**
  1. Remove their email from the Access policy (takes effect at their next Access check; revoke their active sessions in Zero Trust → Users).
  2. Disable their app account (`app/scripts/users.py`), which also ends existing app sessions through `session_version`.

## 8. Verification (isolated rehearsal and handoff to Codex QA)

- **Unit and integration tests:** `tests/test_public_access.py`, 18 tests.
  - Valid token admitted.
  - Missing, forged, tampered, expired, wrong-audience, wrong-issuer, unknown-key, `alg: none` and garbage tokens refused before the app.
  - Key rotation picked up, and an unreachable key service fails closed.
  - `/api/` refused even with a token.
  - Roles unchanged; V2-01C confidentiality; sign-out; deep links; manifest and icons.
  - Half configuration refused at start.
- **Isolated rehearsal** (`/home/drew/rto-dev-public-access/run.sh`, outside git): the real app on 127.0.0.1 with a disposable database, behind a local stand-in for Cloudflare's edge that signs requests with test keys. A phone-profile browser runs **20 checks**:
  - bypass refused;
  - unadmitted identity refused;
  - API refused;
  - administrator upload and download;
  - deep link through sign-in;
  - phone-width sign-in with a home-screen icon;
  - `__Host-` Secure, HttpOnly, Lax cookie;
  - employee refused an administrator page;
  - vehicle cost hidden;
  - receipt upload and download;
  - tunnel down (no fallback route) and back up with the session kept;
  - app restart with the session kept;
  - sign-out;
  - idle expiry;
  - manifest.
- **For Codex QA** (through its retest queue): real iPhone Safari and Android Chrome; the real Access login and policy (allowed and refused emails); tunnel kill and recovery on the host; reboot recovery; bypass attempts against the origin.
