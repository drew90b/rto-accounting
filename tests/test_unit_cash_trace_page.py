"""
Unit Cash Trace page: admin only, read-only, sections kept apart, conflicts and gaps visible.
Synthetic data only (the Terrain builders from test_unit_cash_trace; every name and VIN invented).
"""
import re
from datetime import date

from app.models.enums import PurchaseCategory
from app.models.frazer_intake import FrazerSourceRow, FrazerUpload
from app.models.purchase import Purchase
from app.models.transaction import Transaction
from app.models.unit import Unit
from tests.test_unit_cash_trace import (STOCK, buy, corolla, ctx, make_unit, pay, row, terrain, upload)  # noqa: F401

URL = "/finance/unit-trace/{}?as_of=2026-11-16"


def section(html, sid):
    """The HTML of one card, from its id to the next card."""
    m = re.search(rf'<div class="card" id="{sid}">(.*?)(?=<div class="card"|{{% endblock|\Z)', html, re.S)
    assert m, f"section {sid} missing"
    return m.group(1)


def text(fragment):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", fragment)).strip()


def test_terrain_sections_are_separate_and_correct(admin_client, ctx):
    u = terrain(ctx)
    r = admin_client.get(URL.format(u.id))
    assert r.status_code == 200
    html = r.text

    costs = text(section(html, "costs"))
    assert "$2,657.10" in costs and "$1,984.00" in costs and "$673.10" in costs
    assert "$85.00" not in costs and "$1,877.00" not in costs

    receipts = section(html, "receipts")
    assert "Not confirmed" in receipts
    assert re.search(r'id="receipts-total">\$85\.00<', receipts)
    assert "2026-11-02" in text(receipts) and "2026-11-16" in text(receipts)      # coverage dates
    assert "1189" in receipts and "1216" in receipts and "1300" not in receipts  # other customer left out
    assert "counted once" in receipts                                             # 1216 is in two uploads
    assert "$1,877.00" not in receipts and "1170" not in receipts                 # cumulative and the late fee stay out

    fees = section(html, "fees")
    assert re.search(r'id="fees-total">\$50\.00<', fees) and "1170" in fees

    reported = text(section(html, "reported"))
    assert "$1,877.00" in reported and "$1,500.00" in reported and "$10,540.33" in reported
    assert "$3,880.00" in reported and "DEC-37" in reported and "FU-0005" in reported


def test_confirmed_receipts_blank_and_payback_unknown(admin_client, ctx):
    html = admin_client.get(URL.format(terrain(ctx).id)).text
    summary = section(html, "summary")
    confirmed = re.search(r'id="confirmed-receipts">(.*?)</tr>', summary, re.S).group(1)
    assert "Not established" in confirmed and "$" not in confirmed
    payback = re.search(r'id="lifetime-payback">(.*?)</tr>', summary, re.S).group(1)
    assert "Unknown" in payback and "$" not in payback
    assert "No exact full-VIN match" in text(summary) and "DEC-37" in text(summary)


def test_missing_history_and_blanks_are_visible(admin_client, ctx):
    html = admin_client.get(URL.format(terrain(ctx).id)).text
    gaps = section(html, "gaps")
    assert 'id="history-gap"' in gaps and "2026-11-02" in gaps
    for code in ("no_labour", "no_receipts", "costs_blank", "frazer_cost_differs"):
        assert f'data-flag="{code}"' in gaps
    assert 'id="no-conflicts"' in gaps
    # Blank shipping and fees show as Unknown, never $0.00 (the only $0.00 is the real "Other" total).
    costs = section(html, "costs")
    lines = costs.split("<tfoot>")[0]
    assert lines.count("Unknown") == 20 and "$0.00" not in lines


def test_conflicting_versions_are_shown_and_left_out(admin_client, ctx):
    u = terrain(ctx)
    fu9 = upload(ctx, "FU-0009", "payments", "2026-11-16T13:00:00", date(2026, 11, 9), date(2026, 11, 16))
    row(ctx, fu9, "payment_entry", "1216", pay("1216", "2026-11-13", "400.00", contract="395.00", fees="5.00"),
        "payment_entry", content="a-different-version")
    html = admin_client.get(URL.format(u.id)).text
    conflicts = text(section(html, "gaps"))
    assert "1 conflicting Frazer entry" in conflicts and "1216" in conflicts and "FU-0009" in conflicts
    assert "DEC-42" in conflicts
    receipts = section(html, "receipts")
    assert re.search(r'id="receipts-total">\$45\.00<', receipts)       # only 1189 is left
    assert "$400.00" not in receipts


def test_ambiguous_match_shows_no_frazer_figures(admin_client, ctx):
    u = terrain(ctx)
    other = make_unit(ctx)
    buy(ctx, other, "2026-02-01", "500.00", PurchaseCategory.auction_car_rto)   # same tag on another unit
    html = admin_client.get(URL.format(u.id)).text
    assert "Ambiguous" in section(html, "match")
    assert 'id="no-frazer"' in html
    for sid in ("receipts", "fees", "reported"):
        assert f'id="{sid}"' not in html
    assert "$1,877.00" not in html and "$85.00" not in html
    assert "Not established" in html and "$2,657.10" in html


def test_unit_with_no_tag_has_no_lead(admin_client, ctx):
    u = make_unit(ctx)
    buy(ctx, u, "2026-03-01", "900.00", PurchaseCategory.auction_car_rto, tag="1234")
    html = admin_client.get(URL.format(u.id)).text
    assert "No lead" in section(html, "match") and 'id="no-frazer"' in html
    assert 'data-flag="no_tag"' in html


def test_as_of_date_is_applied_and_bad_dates_fall_back(admin_client, ctx):
    u = terrain(ctx)
    early = admin_client.get(f"/finance/unit-trace/{u.id}?as_of=2026-11-10").text
    assert re.search(r'id="receipts-total">\$0\.00<', early)       # FU-0006/FU-0008 were not uploaded yet
    assert "$1,792.00" in text(section(early, "reported"))
    bad = admin_client.get(f"/finance/unit-trace/{u.id}?as_of=not-a-date")
    assert bad.status_code == 200 and "is not a date" in bad.text


def test_picker_lists_units_and_unknown_unit_is_404(admin_client, ctx):
    u = terrain(ctx)
    html = admin_client.get("/finance/unit-trace/").text
    assert f'href="/finance/unit-trace/{u.id}"' in html and u.unit_id in html
    assert admin_client.get("/finance/unit-trace/999999").status_code == 404


def test_admin_only(employee_client, anon_client, ctx):
    u = terrain(ctx)
    assert employee_client.get(URL.format(u.id), follow_redirects=False).status_code == 403
    assert employee_client.get("/finance/unit-trace/", follow_redirects=False).status_code == 403
    assert anon_client.get(URL.format(u.id), follow_redirects=False).status_code in (302, 303, 401)


def test_page_writes_nothing_and_accepts_no_posts(admin_client, ctx):
    db = ctx["db"]
    u = terrain(ctx)
    db.flush()
    counts = lambda: tuple(db.query(m).count() for m in (Unit, Purchase, Transaction, FrazerUpload, FrazerSourceRow))
    before = counts()
    admin_client.get("/finance/unit-trace/")
    admin_client.get(URL.format(u.id))
    assert counts() == before
    assert admin_client.post(f"/finance/unit-trace/{u.id}").status_code == 405
    html = admin_client.get(URL.format(u.id)).text.split('<div class="page-header">', 1)[1]   # page body only
    assert 'method="post"' not in html.lower()


def test_exact_vin_match_page_shows_confirmed_receipts_and_payback(admin_client, ctx):
    u = corolla(ctx)
    html = admin_client.get(URL.format(u.id)).text
    assert "Exact full VIN" in section(html, "match")
    summary = section(html, "summary")
    confirmed = re.search(r'id="confirmed-receipts">(.*?)</tr>', summary, re.S).group(1)
    assert "$1,200.00" in confirmed and "2026-11-02" in confirmed and "Not established" not in confirmed
    payback = text(re.search(r'id="lifetime-payback">(.*?)</tr>', summary, re.S).group(1))
    assert "-$2,170.00" in payback
    assert "before labour" in payback and "Why payback is unknown" not in summary
    receipts = section(html, "receipts")
    assert "Exact VIN match" in receipts and "Not confirmed" not in receipts
    assert re.search(r'id="receipts-total">\$1,200\.00<', receipts)
    assert re.search(r'id="fees-total">\$25\.00<', section(html, "fees"))
    assert "$6,000.00" in text(section(html, "reported"))          # Frazer balance shown apart
    assert "$6,000.00" not in receipts and "$6,000.00" not in section(html, "costs")


def test_exact_vin_match_with_old_sale_shows_payback_unknown(admin_client, ctx):
    u = corolla(ctx, sale_date="2026-06-01")
    html = admin_client.get(URL.format(u.id)).text
    summary = section(html, "summary")
    assert "$1,200.00" in summary and "Why payback is unknown" in summary
    assert "Unknown" in re.search(r'id="lifetime-payback">(.*?)</tr>', summary, re.S).group(1)
    assert 'id="history-gap"' in section(html, "gaps")
