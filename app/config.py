import os
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql://postgres:password@localhost:5432/rto_accounting"
)

STORAGE_DIR = os.environ.get("STORAGE_DIR") or os.path.join(
    os.path.dirname(os.path.dirname(__file__)),
    "storage",
    "receipts"
)

# --- Sign-in -----------------------------------------------------------------
# SESSION_SECRET signs the session cookie. It is required: app.main refuses to
# start without it. Changing it signs everyone out.
SESSION_SECRET = os.environ.get("SESSION_SECRET", "")
# Comma-separated origins the app is served from, e.g. "http://100.123.116.111:8000".
# Every POST must carry an Origin (or Referer) that matches one of these.
ALLOWED_ORIGINS = [
    o.strip().rstrip("/") for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()
]
# Set true only when the app is served over HTTPS (e.g. behind Tailscale Serve).
SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"
# Name of the session cookie when SESSION_COOKIE_SECURE is false. Cookies are shared across ports on one hostname,
# so two copies of the app on the same host (a demo beside the live app) need different names.
SESSION_COOKIE_NAME = os.environ.get("SESSION_COOKIE_NAME", "rto_session")
# Absolute session length, measured from sign-in.
SESSION_MAX_HOURS = int(os.environ.get("SESSION_MAX_HOURS", "12"))
# A session unused for this long ends, even inside the absolute limit.
SESSION_IDLE_MINUTES = int(os.environ.get("SESSION_IDLE_MINUTES", "30"))

# Business calendar for the Monthly Review close schedule (spec section 20). Optional path to a JSON file that replaces
# the built-in PROVISIONAL calendar; see app/services/business_calendar.py for the format.
BUSINESS_CALENDAR_FILE = os.environ.get("BUSINESS_CALENDAR_FILE", "")

# --- Public access through Cloudflare Tunnel and Access (D-APP-52; docs/public_access.md) -------------------------------
# All empty by default: the Tailscale listener runs exactly as before.
# The public address people and printed material use, e.g. "https://app.example.com" (no trailing slash). Used only to
# show stable links (printed procedures, QR codes); redirects stay relative.
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/")
# Cloudflare Access: the team domain (e.g. "mudbugs.cloudflareaccess.com") and the application's AUD tag. When both are set,
# every request must carry a valid Access token (app/cf_access.py).
CF_ACCESS_TEAM_DOMAIN = os.environ.get("CF_ACCESS_TEAM_DOMAIN", "").strip()
CF_ACCESS_AUD = os.environ.get("CF_ACCESS_AUD", "").strip()
# Where the Access signing keys are read. Leave empty in production (https://<team domain>/cdn-cgi/access/certs);
# set only for the isolated rehearsal, which serves test keys locally.
CF_ACCESS_CERTS_URL = os.environ.get("CF_ACCESS_CERTS_URL", "").strip()
# Paths refused on the public listener whatever the token (machine endpoints stay on the tailnet).
PUBLIC_DENY_PREFIXES = [p.strip() for p in os.environ.get("PUBLIC_DENY_PREFIXES", "/api/").split(",") if p.strip()]
# Where a signed-in employee (not an administrator) lands on "/". Default unchanged; "/my-actions/" once standard work ships.
EMPLOYEE_HOME = os.environ.get("EMPLOYEE_HOME", "/purchases/new").strip() or "/purchases/new"
