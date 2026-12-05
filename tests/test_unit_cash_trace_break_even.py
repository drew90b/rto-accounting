"""
Break-even estimate on the Unit Cash Trace: when cash received should cover the recorded costs, from the contract's own
payment amount and schedule. An estimate, labelled, never mixed into recorded figures; unknown (with reasons) rather than
guessed. Synthetic data only (the invented Corolla from test_unit_cash_trace).
"""
import re
from datetime import date, timedelta
from decimal import Decimal

from app.models.frazer_intake import FrazerSourceRow
from app.services.unit_cash_trace import trace_unit
from tests.test_unit_cash_trace import (AS_OF, STOCK2, ctx, corolla, pay, row, upload)  # noqa: F401

D = Decimal
BASIS = date(2026, 11, 16)          # the last day the payment exports cover


def estimate(ctx, as_of=AS_OF, **contract_fields):
    """Break-even for the invented Corolla, with extra fields on its Frazer contract snapshot (source rows are immutable)."""
    u = corolla(ctx, contract_extra=contract_fields)
    return trace_unit(ctx["db"], u.id, as_of).break_even


# --- the estimate --------------------------------------------------------------------------------------------------

def test_monthly_contract_gives_payments_months_and_a_date(ctx):
    be = estimate(ctx, payment_amount="350.00", pay_schedule="Monthly")
    assert be.status == "estimated" and be.reasons == []
    assert (be.recorded_costs, be.confirmed_receipts, be.remaining) == (D("3370.00"), D("1200.00"), D("2170.00"))
    assert (be.payment_amount, be.schedule, be.payments_needed) == (D("350.00"), "monthly", 7)       # 2170 / 350 = 6.2 -> 7
    assert be.basis_date == BASIS and be.estimated_date == BASIS + timedelta(days=213)
    assert be.months_from_basis == D("7.0") and be.months_remaining == D("7.0")


def test_weekly_schedule_is_counted_in_weeks_not_months(ctx):
    be = estimate(ctx, payment_amount="160.00", pay_schedule="Weekly")
    assert be.payments_needed == 14 and be.estimated_date == BASIS + timedelta(days=98)              # 2170 / 160 = 13.6 -> 14
    assert be.months_from_basis == D("3.2")


def test_months_remaining_run_from_the_as_of_date(ctx):
    be = estimate(ctx, payment_amount="350.00", pay_schedule="Monthly")
    assert be.basis_date == AS_OF and be.months_remaining == be.months_from_basis == D("7.0")


def test_it_states_what_it_still_assumes(ctx):
    be = estimate(ctx, payment_amount="350.00", pay_schedule="Monthly", days_past_due="12")
    joined = " | ".join(be.assumptions)
    assert "before labour" in joined and "12 days past due" in joined
    assert "on time at the contract amount (monthly)" in joined


# --- no estimate while history or costs are incomplete (the same gaps that keep lifetime payback unknown) ---------------

def test_a_stale_export_means_no_estimate_at_all(ctx):
    u = corolla(ctx, contract_extra=dict(payment_amount="350.00", pay_schedule="Monthly"))
    t = trace_unit(ctx["db"], u.id, date(2026, 12, 16))
    assert t.break_even is None and t.lifetime_payback == "unknown" and any("2026-11-16 to 2026-12-16" in r for r in t.payback_reasons)


def test_blank_costs_mean_no_estimate(ctx):
    u = corolla(ctx, blank_fees=True, contract_extra=dict(payment_amount="350.00", pay_schedule="Monthly"))
    t = trace_unit(ctx["db"], u.id, AS_OF)
    assert t.break_even is None and any("left blank" in r for r in t.payback_reasons)


def test_payments_before_the_first_export_mean_no_estimate(ctx):
    u = corolla(ctx, sale_date="2026-06-01", contract_extra=dict(payment_amount="350.00", pay_schedule="Monthly"))
    t = trace_unit(ctx["db"], u.id, AS_OF)
    assert t.break_even is None and any("before 2026-11-02" in r for r in t.payback_reasons)


def test_a_complete_history_is_what_allows_an_estimate(ctx):
    u = corolla(ctx, contract_extra=dict(payment_amount="350.00", pay_schedule="Monthly"))
    t = trace_unit(ctx["db"], u.id, AS_OF)
    assert t.payback_reasons == [] and t.break_even is not None and t.break_even.status == "estimated"


# --- other outcomes ------------------------------------------------------------------------------------------------

def test_receipts_that_already_cover_the_costs_say_reached_and_when(ctx):
    u = corolla(ctx)
    up = upload(ctx, "FU-E09", "payments", "2026-11-16T12:00:00", date(2026, 11, 2), date(2026, 11, 16))
    row(ctx, up, "payment_entry", "5004", pay("5004", "2026-11-12", "2500.00", contract="2500.00", stock=STOCK2), "payment_entry")
    be = trace_unit(ctx["db"], u.id, AS_OF).break_even
    assert be.status == "reached" and be.remaining == D("0.00") and be.months_remaining == D("0.00")
    assert be.confirmed_receipts == D("3700.00") and be.reached_on == date(2026, 11, 12)


def test_an_unpaid_balance_smaller_than_what_remains_is_not_reached(ctx):
    be = estimate(ctx, payment_amount="350.00", pay_schedule="Monthly", balance="1000.00")
    assert be.status == "not_reached" and be.shortfall == D("1170.00") and be.unpaid_balance == D("1000.00")
    assert be.estimated_date is None and be.months_remaining is None


# --- unknown, with reasons, never a guess --------------------------------------------------------------------------

def test_no_payment_amount_or_schedule_is_unknown_not_zero(ctx):
    be = estimate(ctx)
    assert be.status == "unknown" and be.remaining == D("2170.00") and be.months_remaining is None
    assert any("no payment amount" in r for r in be.reasons) and any("no pay schedule" in r for r in be.reasons)


def test_an_unrecognised_schedule_is_named_not_guessed(ctx):
    be = estimate(ctx, payment_amount="350.00", pay_schedule="Whenever")
    assert be.status == "unknown" and any('"Whenever"' in r for r in be.reasons) and be.estimated_date is None


def test_a_zero_payment_amount_is_unknown(ctx):
    assert estimate(ctx, payment_amount="0.00", pay_schedule="Monthly").status == "unknown"


def test_a_conflicting_entry_or_no_acquisition_purchase_means_no_estimate(ctx):
    from app.models.purchase import Purchase
    u = corolla(ctx, contract_extra=dict(payment_amount="350.00", pay_schedule="Monthly"))
    up = upload(ctx, "FU-E04", "payments", "2026-11-16T12:00:00", date(2026, 11, 9), date(2026, 11, 16))
    row(ctx, up, "payment_entry", "5002", pay("5002", "2026-11-09", "900.00", contract="900.00", stock=STOCK2), "payment_entry")
    assert trace_unit(ctx["db"], u.id, AS_OF).break_even is None
    for p in ctx["db"].query(Purchase).filter(Purchase.unit_id == u.id, Purchase.amount == D("3000.00")):
        p.unit_id = None
    ctx["db"].flush()
    assert trace_unit(ctx["db"], u.id, AS_OF).break_even is None


def test_estimating_writes_nothing(ctx):
    from app.models.frazer_intake import FrazerUpload
    from app.models.purchase import Purchase
    db = ctx["db"]
    u = corolla(ctx, contract_extra=dict(payment_amount="350.00", pay_schedule="Monthly"))
    before = (db.query(Purchase).count(), db.query(FrazerSourceRow).count(), db.query(FrazerUpload).count())
    trace_unit(db, u.id, AS_OF)
    assert (db.query(Purchase).count(), db.query(FrazerSourceRow).count(), db.query(FrazerUpload).count()) == before


# --- the page ------------------------------------------------------------------------------------------------------

def page_text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def test_the_page_shows_months_date_and_assumptions_labelled_as_an_estimate(admin_client, ctx):
    u = corolla(ctx, contract_extra=dict(payment_amount="350.00", pay_schedule="Monthly"))
    html = admin_client.get(f"/finance/unit-trace/{u.id}?as_of=2026-11-16").text
    card = html[html.index('id="break-even"'):html.index('id="gaps"')]
    assert "Estimate" in card and re.search(r'id="be-months">7\.0<', card) and re.search(r'id="be-date">2027-06-17<', card)
    assert "$2,170.00" in card and "7 payments" in page_text(card) and "before labour" in card


def test_the_page_says_unknown_with_reasons_when_it_cannot_estimate(admin_client, ctx):
    u = corolla(ctx)
    html = admin_client.get(f"/finance/unit-trace/{u.id}?as_of=2026-11-16").text
    card = html[html.index('id="break-even"'):html.index('id="gaps"')]
    assert "Unknown" in card and 'id="be-reasons"' in card and 'id="be-months"' not in card


def test_wide_tables_stack_into_labelled_rows_on_a_phone(admin_client, ctx):
    """Reported from an iPhone: the right-hand columns (amounts) were cut off. Each cell now carries its label."""
    u = corolla(ctx)
    html = admin_client.get(f"/finance/unit-trace/{u.id}?as_of=2026-11-16").text
    assert html.count('class="ut-stack"') == 2 and "max-width: 700px" in html
    assert 'data-label="Amount"' in html and 'data-label="Sequential ID"' in html and 'data-label="Contract"' in html


def test_the_page_omits_the_card_while_history_is_incomplete_and_says_why_payback_is_unknown(admin_client, ctx):
    u = corolla(ctx, contract_extra=dict(payment_amount="350.00", pay_schedule="Monthly"))
    html = admin_client.get(f"/finance/unit-trace/{u.id}?as_of=2026-12-16").text
    assert 'id="break-even"' not in html and "Break-even" not in html
    assert "Why payback is unknown" in html and "No payment export covers 2026-11-16 to 2026-12-16" in html
