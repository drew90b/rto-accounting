"""Transactions list: 50 per page, filters and newest-first order survive paging, export is unchanged."""

import io
import re
from datetime import date, timedelta
from decimal import Decimal

from app.models.enums import BusinessLine, ReviewStatus, TransactionType
from app.models.transaction import Transaction


def make_transactions(db, n, start=date(2026, 1, 1), step_days=1, **overrides):
    """n transactions, one every step_days from start (step_days=0: all on one date)."""
    made = []
    for i in range(n):
        fields = dict(
            transaction_date=start + timedelta(days=i * step_days),
            transaction_type=TransactionType.overhead,
            business_line=BusinessLine.car,
            amount=Decimal("10.00"),
            description=f"paged {i}",
            review_status=ReviewStatus.pending,
        )
        fields.update(overrides)
        t = Transaction(**fields)
        db.add(t)
        made.append(t)
    db.flush()
    return made


def row_ids(html):
    return [int(x) for x in re.findall(r'href="/transactions/(\d+)/edit" class="btn btn-sm', html)]


def test_list_shows_50_per_page_with_links(admin_client, db):
    make_transactions(db, 120)
    p1 = admin_client.get("/transactions/").text
    assert len(row_ids(p1)) == 50
    assert "Page 1 of 3" in p1 and "120 transactions" in p1
    assert "Next" in p1 and "Previous" not in p1
    p2 = admin_client.get("/transactions/?page=2").text
    assert len(row_ids(p2)) == 50 and "Previous" in p2 and "Next" in p2
    p3 = admin_client.get("/transactions/?page=3").text
    assert len(row_ids(p3)) == 20 and "Previous" in p3 and "Next" not in p3


def test_newest_first_order_runs_across_pages(admin_client, db):
    made = make_transactions(db, 120)
    expected = [t.id for t in sorted(made, key=lambda t: t.transaction_date, reverse=True)]
    seen = []
    for page in (1, 2, 3):
        seen += row_ids(admin_client.get(f"/transactions/?page={page}").text)
    assert seen == expected


def test_same_date_rows_do_not_overlap_or_skip(admin_client, db):
    made = make_transactions(db, 60, step_days=0)
    seen = []
    for page in (1, 2):
        seen += row_ids(admin_client.get(f"/transactions/?page={page}").text)
    assert len(seen) == 60 and set(seen) == {t.id for t in made}
    assert seen == sorted(seen, reverse=True)


def test_filters_are_kept_on_page_links(admin_client, db):
    keep = make_transactions(
        db, 55, start=date(2026, 3, 1), step_days=0,
        transaction_type=TransactionType.collection, business_line=BusinessLine.golf_cart,
        review_status=ReviewStatus.reviewed,
    )
    make_transactions(db, 7, start=date(2026, 3, 1), step_days=0)                # other type and line
    make_transactions(db, 4, start=date(2025, 12, 1), step_days=0,               # outside the dates
                      transaction_type=TransactionType.collection, business_line=BusinessLine.golf_cart,
                      review_status=ReviewStatus.reviewed)
    url = ("/transactions/?transaction_type=collection&business_line=golf_cart"
           "&review_status=reviewed&date_from=2026-02-01&date_to=2026-03-31")
    html = admin_client.get(url).text
    assert "55 transactions" in html and "Page 1 of 2" in html
    link = re.search(r'href="(/transactions/\?[^"]*page=2)"', html).group(1).replace("&amp;", "&")
    for part in ("transaction_type=collection", "business_line=golf_cart", "review_status=reviewed",
                 "date_from=2026-02-01", "date_to=2026-03-31"):
        assert part in link
    page2 = admin_client.get(link).text
    ids = row_ids(page2)
    assert len(ids) == 5 and set(ids) <= {t.id for t in keep}
    # The filter boxes still show what was chosen, and Previous keeps the filters too.
    assert 'value="collection" selected' in page2 and 'value="2026-02-01"' in page2
    back = re.search(r'href="(/transactions/\?[^"]*page=1)"', page2).group(1)
    assert "transaction_type=collection" in back and "date_to=2026-03-31" in back


def test_revenue_stream_filter_is_kept(admin_client, db):
    from app.models.enums import RevenueStream
    make_transactions(db, 51, transaction_type=TransactionType.sale, revenue_stream=RevenueStream.car_sale)
    make_transactions(db, 3)
    html = admin_client.get("/transactions/?revenue_stream=car_sale").text
    assert "51 transactions" in html
    link = re.search(r'href="(/transactions/\?[^"]*page=2)"', html).group(1)
    assert "revenue_stream=car_sale" in link
    assert len(row_ids(admin_client.get(link.replace("&amp;", "&")).text)) == 1


def test_bad_page_numbers_are_clamped(admin_client, db):
    make_transactions(db, 3)
    assert len(row_ids(admin_client.get("/transactions/?page=0").text)) == 3
    assert len(row_ids(admin_client.get("/transactions/?page=-4").text)) == 3
    assert len(row_ids(admin_client.get("/transactions/?page=99").text)) == 3
    for junk in ("abc", "2.5", "", "%20", "1e3", "99999999999999999999999"):      # not whole numbers, or absurd: never an error page
        r = admin_client.get(f"/transactions/?page={junk}")
        assert r.status_code == 200 and len(row_ids(r.text)) == 3, junk
    make_transactions(db, 60)
    assert "Page 1 of 2" in admin_client.get("/transactions/?page=abc").text        # junk means page 1


def test_one_page_or_empty_list_has_no_pager(admin_client, db):
    html = admin_client.get("/transactions/").text
    assert "No transactions found" in html and "Page 1" not in html
    make_transactions(db, 50)
    html = admin_client.get("/transactions/").text
    assert len(row_ids(html)) == 50 and "Page 1" not in html


def test_export_still_includes_everything(admin_client, db):
    import openpyxl
    make_transactions(db, 52)
    wb = openpyxl.load_workbook(io.BytesIO(admin_client.get("/transactions/export").content))
    assert wb.active.max_row == 1 + 52


def test_employee_still_cannot_open_the_list(employee_client):
    assert employee_client.get("/transactions/?page=2", follow_redirects=False).status_code == 403


def test_all_six_filters_survive_paging_together(admin_client, db):
    from app.models.enums import RevenueStream
    keep = make_transactions(
        db, 52, start=date(2026, 3, 1), step_days=0, transaction_type=TransactionType.sale,
        business_line=BusinessLine.car, revenue_stream=RevenueStream.car_sale, review_status=ReviewStatus.reviewed)
    make_transactions(db, 6, start=date(2026, 3, 1), step_days=0, transaction_type=TransactionType.sale,
                      business_line=BusinessLine.car, revenue_stream=RevenueStream.car_sale)       # pending: filtered out
    make_transactions(db, 6, start=date(2026, 3, 1), step_days=0)                                  # other type and stream
    url = ("/transactions/?transaction_type=sale&business_line=car&revenue_stream=car_sale"
           "&review_status=reviewed&date_from=2026-03-01&date_to=2026-03-31")
    html = admin_client.get(url).text
    assert "52 transactions" in html and "Page 1 of 2" in html
    link = re.search(r'href="(/transactions/\?[^"]*page=2)"', html).group(1).replace("&amp;", "&")
    for part in ("transaction_type=sale", "business_line=car", "revenue_stream=car_sale", "review_status=reviewed",
                 "date_from=2026-03-01", "date_to=2026-03-31"):
        assert part in link, part
    ids = row_ids(admin_client.get(link).text)
    assert len(ids) == 2 and set(ids) <= {t.id for t in keep}


def test_the_table_scrolls_sideways_on_a_phone_instead_of_being_cut_off(admin_client, db):
    make_transactions(db, 3)
    assert 'class="table-container mr-scroll"' in admin_client.get("/transactions/").text


def test_the_export_link_says_it_ignores_the_other_filters(admin_client, db):
    make_transactions(db, 3)
    plain = admin_client.get("/transactions/").text
    assert "Export Excel: all transactions" in plain and 'id="export-note"' not in plain
    dated = admin_client.get("/transactions/?date_from=2026-01-01&date_to=2026-01-31").text
    assert "Export Excel: all in date range" in dated and "date_from=2026-01-01&date_to=2026-01-31" in dated
    assert 'id="export-note"' not in dated                           # dates alone are what the export honours
    filtered = admin_client.get("/transactions/?business_line=car&date_from=2026-01-01").text
    note = re.search(r'id="export-note">(.*?)</p>', filtered, re.S).group(1)
    assert "every transaction in the date range" in note and "do not apply" in note


def test_export_ignores_type_line_stream_and_review_filters(admin_client, db):
    """The behaviour the link now describes (unchanged): only the dates narrow the export."""
    import openpyxl
    make_transactions(db, 5, transaction_type=TransactionType.overhead)
    make_transactions(db, 3, transaction_type=TransactionType.collection, business_line=BusinessLine.golf_cart)
    url = "/transactions/export?date_from=2026-01-01&date_to=2026-12-31&business_line=golf_cart&transaction_type=collection"
    wb = openpyxl.load_workbook(io.BytesIO(admin_client.get(url).content))
    assert wb.active.max_row == 1 + 8
