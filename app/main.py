from fastapi import FastAPI, Request, Depends
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from app import config
from app.auth import require_user, require_admin, safe_next
from app.csrf import OriginCheckMiddleware
from app.database import get_db
from app.models.user import User
import app.models  # noqa: registers all models with Base

from app.routes import units, customers, vendors, repair_jobs, sales, lease_accounts, payments, transactions, documents, exceptions, invoices, purchases, review, auth, frazer_intake, opening_snapshot, monthly_review, my_actions, vehicles, vehicle_questions, frazer_helper_api, frazer_helper_admin, shop, shop_readiness, unit_cash_trace, standard_work, my_day, my_responsibilities

if len(config.SESSION_SECRET) < 32:
    raise RuntimeError(
        "SESSION_SECRET must be set (at least 32 characters). "
        "Generate one with: python -c 'import secrets; print(secrets.token_urlsafe(48))'"
    )

if not config.ALLOWED_ORIGINS:
    # Without it every POST (including sign-in) is refused and the app looks healthy.
    raise RuntimeError(
        "ALLOWED_ORIGINS must be set to the address(es) people use to reach the app, "
        "e.g. ALLOWED_ORIGINS=http://100.123.116.111:8000 (scheme and port included, comma-separated)."
    )

# The API docs would show the whole route map to anyone, signed in or not.
app = FastAPI(title="RTO Accounting System", docs_url=None, redoc_url=None, openapi_url=None)

app.add_middleware(OriginCheckMiddleware, allowed_origins=config.ALLOWED_ORIGINS)
app.add_middleware(
    SessionMiddleware,
    secret_key=config.SESSION_SECRET,
    session_cookie="__Host-rto_session" if config.SESSION_COOKIE_SECURE else config.SESSION_COOKIE_NAME,
    max_age=config.SESSION_MAX_HOURS * 3600,
    same_site="lax",
    https_only=config.SESSION_COOKIE_SECURE,
)

# Public listener only (D-APP-52): when Cloudflare Access is configured, it is the outermost check, so nothing reaches the
# app without a valid Access token. Half a configuration is refused at start rather than running unprotected.
from app.cf_access import AccessMiddleware, check_settings  # noqa: E402
if check_settings(config.CF_ACCESS_TEAM_DOMAIN, config.CF_ACCESS_AUD, config.SESSION_COOKIE_SECURE):
    app.add_middleware(AccessMiddleware, team_domain=config.CF_ACCESS_TEAM_DOMAIN, audience=config.CF_ACCESS_AUD,
                       deny_prefixes=config.PUBLIC_DENY_PREFIXES, certs_url=config.CF_ACCESS_CERTS_URL)

app.mount("/static", StaticFiles(directory="app/static"), name="static")

# Default-deny: signing in is required everywhere except /login, and every
# module other than Purchases and Documents is administrator-only. Purchases
# and Documents are open to employees, with admin-only routes inside them.
_USER = [Depends(require_user)]
_ADMIN = [Depends(require_admin)]

app.include_router(auth.router, tags=["auth"])
app.include_router(review.router, prefix="/review", tags=["review"], dependencies=_ADMIN)
app.include_router(purchases.router, prefix="/purchases", tags=["purchases"], dependencies=_USER)
app.include_router(units.router, prefix="/units", tags=["units"], dependencies=_ADMIN)
app.include_router(customers.router, prefix="/customers", tags=["customers"], dependencies=_ADMIN)
app.include_router(vendors.router, prefix="/vendors", tags=["vendors"], dependencies=_ADMIN)
app.include_router(repair_jobs.router, prefix="/repair-jobs", tags=["repair_jobs"], dependencies=_ADMIN)
app.include_router(sales.router, prefix="/sales", tags=["sales"], dependencies=_ADMIN)
app.include_router(lease_accounts.router, prefix="/lease-accounts", tags=["lease_accounts"], dependencies=_ADMIN)
app.include_router(payments.router, prefix="/payments", tags=["payments"], dependencies=_ADMIN)
app.include_router(transactions.router, prefix="/transactions", tags=["transactions"], dependencies=_ADMIN)
app.include_router(documents.router, prefix="/documents", tags=["documents"], dependencies=_USER)
app.include_router(exceptions.router, prefix="/exceptions", tags=["exceptions"], dependencies=_ADMIN)
app.include_router(invoices.router, prefix="/invoices", tags=["invoices"], dependencies=_ADMIN)
app.include_router(frazer_helper_admin.router, prefix="/finance/frazer/helper", tags=["frazer_helper"], dependencies=_ADMIN)
app.include_router(frazer_intake.router, prefix="/finance/frazer", tags=["frazer_intake"], dependencies=_ADMIN)
# Helper token endpoints: no sign-in dependency on purpose; each route requires a bearer token (see the module docstring).
app.include_router(frazer_helper_api.router, prefix="/api/frazer-helper", tags=["frazer_helper_api"])
app.include_router(monthly_review.router, prefix="/finance/review", tags=["monthly_review"], dependencies=_ADMIN)
app.include_router(my_actions.router, prefix="/my-actions", tags=["my_actions"], dependencies=_USER)
app.include_router(opening_snapshot.router, prefix="/finance/opening", tags=["opening_snapshot"], dependencies=_ADMIN)
app.include_router(unit_cash_trace.router, prefix="/finance/unit-trace", tags=["unit_cash_trace"], dependencies=_ADMIN)

# Vehicle reconciliation (docs/specs/vehicle-reconciliation-spec.md): the list, detail and full queue are administrator-only;
# /vehicle-questions is open to any signed-in user but shows only the questions assigned to them, with restricted evidence.
app.include_router(vehicles.router, prefix="/vehicles", tags=["vehicles"], dependencies=_ADMIN)
app.include_router(vehicle_questions.router, prefix="/vehicle-questions", tags=["vehicle_questions"], dependencies=_USER)

# Shop operations (docs/specs/shop-operations-spec.md): parts ordering and receiving are open to any signed-in user;
# voids, cancellations and storage places are administrator-only inside the router (PROVISIONAL, DEC-SO-01).
app.include_router(shop_readiness.router, prefix="/shop/readiness", tags=["shop_readiness"], dependencies=_USER)
app.include_router(shop.router, prefix="/shop", tags=["shop"], dependencies=_USER)
# Leader Standard Work (D-APP-61/62/63; docs/standard_work.md): the independent LSW release from production's version.
app.include_router(standard_work.router, prefix="/standard-work", tags=["standard_work"], dependencies=_USER)
app.include_router(my_day.router, prefix="/my-day", tags=["my_day"], dependencies=_USER)
app.include_router(my_responsibilities.router, prefix="/my-responsibilities", tags=["my_responsibilities"], dependencies=_USER)

templates = Jinja2Templates(directory="app/templates")


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 403 and "text/html" in request.headers.get("accept", ""):
        return templates.TemplateResponse("forbidden.html", {"request": request}, status_code=403)
    from fastapi.exception_handlers import http_exception_handler
    return await http_exception_handler(request, exc)


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    if not user.is_admin:
        return RedirectResponse(url=safe_next(config.EMPLOYEE_HOME), status_code=303)
    from app.models.exception_record import ExceptionRecord
    from app.models.lease_account import LeaseAccount
    from app.models.enums import ExceptionStatus
    from app.services.lease_service import build_balance_map
    from app.services.dashboard_service import (
        cash_collected_this_month,
        delinquent_balance_total,
        inventory_investment,
        units_without_cost,
    )

    # Active exceptions = open + in_review (both require attention)
    active_exception_count = (
        db.query(ExceptionRecord)
        .filter(ExceptionRecord.status.in_([ExceptionStatus.open, ExceptionStatus.in_review]))
        .count()
    )

    metrics = {
        "cash_this_month": cash_collected_this_month(db),
        "delinquent_total": delinquent_balance_total(db),
        "inventory_investment": inventory_investment(db),
        "units_without_cost": units_without_cost(db),
        "active_exceptions": active_exception_count,
    }

    open_exceptions = (
        db.query(ExceptionRecord)
        .filter(ExceptionRecord.status.in_([ExceptionStatus.open, ExceptionStatus.in_review]))
        .order_by(ExceptionRecord.opened_date.desc())
        .limit(10)
        .all()
    )

    delinquent_leases = (
        db.query(LeaseAccount)
        .filter(LeaseAccount.delinquency_status.in_(["late", "delinquent", "default"]))
        .order_by(LeaseAccount.delinquency_status.desc())
        .limit(10)
        .all()
    )

    return templates.TemplateResponse("index.html", {
        "request": request,
        "metrics": metrics,
        "open_exceptions": open_exceptions,
        "delinquent_leases": delinquent_leases,
        "delinquent_balances": build_balance_map(delinquent_leases, db),
    })
