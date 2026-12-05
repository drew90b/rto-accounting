"""
CPA handoff workbook for one month (Guided Monthly Preparation, Slice 1a).

Seven tabs: cover, purchases, non-purchase transactions, Frazer payment entries, Frazer late-fee entries, snapshots and
evidence index, open exceptions. It reads only; it writes nothing (the page's automatic-issue sync is not run).

Rules this module enforces:
  * The cover and every tab say this is preparation only: not reconciled to bank statements or the general ledger, not closed.
  * A purchase appears on the purchases tab only; its own transaction is never repeated on the transactions tab.
  * Frazer entries are shown exactly as Frazer recorded them. Method codes (CA included) are copied verbatim with no meaning inferred.
    Entries Frazer describes as late fees sit on their own tab, labelled as pending CPA confirmation, never as money received.
  * Blank shipping or fees are written "Unknown", never $0.00.
  * A missing record stays visibly missing even when it is disclosed to the CPA.
  * No payroll amount or name appears anywhere: weekly payroll appears only as "recorded / not recorded" per pay date.
  * Open balance accounts are labelled as reported by Frazer, not as performing contracts or confirmed rentals.
"""
import io
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.purchase import Purchase
from app.models.transaction import Transaction
from app.models.user import User
from app.services import business_calendar as bc
from app.services import monthly_review_service as svc
from app.services import preparation_guide as pg

SCOPE = ("Monthly preparation only. Source totals and an evidence index for the CPA. Not reconciled to bank statements or the "
         "general ledger. Not formally closed.")
STATE_TEXT = {"counted": "Counted", "undecided": "Counted; a later export no longer lists it and nothing is decided (unreconciled)",
              "kept": "Counted (kept by a reviewer's decision)", "excluded": "Not counted (excluded by a reviewer's decision)",
              "auto_excluded": "Not counted"}


def _v(x):
    if x is None:
        return ""
    if isinstance(x, Decimal):
        return float(x)
    return getattr(x, "value", x)


def _fee(x):
    return "Unknown" if x is None else float(x)


def _local(dt):
    return dt.replace(tzinfo=timezone.utc).astimezone(bc.TIMEZONE).strftime("%Y-%m-%d %H:%M %Z") if dt else ""


def build(db: Session, month: date, today: date, user: User) -> bytes:
    import openpyxl
    from openpyxl.styles import Alignment, Font

    data = svc.build_review(db, month, today, sync=False)
    g = pg.build_guide(db, data)
    period, tx = data["period"], data["tx"]
    bold = Font(bold=True)
    wb = openpyxl.Workbook()

    def sheet(title, header=None, first=False, note=None):
        ws = wb.active if first else wb.create_sheet()
        ws.title = title
        ws.append([SCOPE])
        ws["A1"].font = Font(italic=True)
        if note:
            ws.append([note])
        ws.append([])
        if header:
            ws.append(header)
            for c in ws[ws.max_row]:
                c.font = bold
        return ws

    # 1 cover
    ws = sheet("1_Cover_And_Scope", first=True)
    so = g["signoff"]
    exc = g["exceptions"]
    items = [it for s in g["steps"] if s["n"] in (1, 2) for it in s["items"]]
    rows = [
        ("Business", "Mudbugs RTO"), ("Reporting month", period.label), ("Reporting period", period.window),
        ("Status", "Monthly preparation. Not reconciled. Not closed."),
        ("Generated", f"{_local(datetime.utcnow())} by {svc.user_name(user)}"),
        ("Preparation sign-off", (f"Signed off by {svc.user_name(so['by'])} on {_local(so['at'])}" if so["signed"] else "Not signed off")),
        ("Sign-off type", so["disclosure"] if so["signed"] else ""),
        ("Sign-off note", (so["note"].replace(so["disclosure"], "").strip() or "None") if so["signed"] else ""),
        ("Records received or not required", sum(1 for i in items if i["state"] == "done")),
        ("Records missing — disclosed to CPA", sum(1 for i in items if i["state"] == "cpa")),
        ("Records missing and not disclosed", sum(1 for i in items if i["state"] in ("action", "waiting"))),
        ("Open exceptions (tab 7)", exc["count"] + sum(1 for i in items if i["state"] != "done")),
        ("Frazer totals", "UNRECONCILED: at least one entry a later export no longer lists is undecided" if tx["unreconciled"] else
         "Source totals as recorded by Frazer; not reconciled"),
        ("Payroll", "Only that each weekly payroll record exists is noted. No amounts or names are held in the app or this workbook."),
    ]
    for p in g["policies"]:
        r = p["row"]
        rows.append((f"Policy: {p['label']}", p["text"] + (f" (set by {svc.user_name(r.user)} on {_local(r.created_at)}: {r.reason})" if r else
                                                             " (default; nothing saved)")))
    for k, v in rows:
        ws.append([k, v])
        ws.cell(ws.max_row, 1).font = bold
    ws.column_dimensions["A"].width = 44
    ws.column_dimensions["B"].width = 110
    for row in ws.iter_rows(min_row=1, max_row=ws.max_row):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")

    # 2 purchases
    ws = sheet("2_Purchases_Month", ["Purchase", "Date", "Vendor", "Category", "Unit", "Stock #", "Amount", "Shipping", "Other fees",
                                     "Payment source", "Receipt attached", "Review status", "Reviewed by", "Description"],
               note="Every purchase dated in the month, as entered. Blank shipping or fees are Unknown, not $0.00.")
    purchase_txn_ids = set()
    for p in data["purchases_detail"]["all"]:
        if p.transaction_id:
            purchase_txn_ids.add(p.transaction_id)
        ws.append([p.purchase_id or f"#{p.id}", p.purchase_date, p.vendor.name if p.vendor else "", _v(p.category),
                   p.unit.unit_id if p.unit else "", p.stock_number or "", _v(p.amount), _fee(p.shipping_cost), _fee(p.other_fees),
                   (p.transaction.payment_source if p.transaction else "") or "", "Yes" if p.receipt_attached else "No",
                   _v(p.review_status), svc.user_name(p.reviewed_by_user) if p.reviewed_by_user_id else "", p.description or ""])
    all_purchase_txn = {i for (i,) in db.query(Purchase.transaction_id).filter(Purchase.transaction_id.isnot(None))}

    # 3 non-purchase transactions
    ws = sheet("3_NonPurchase_Transactions", ["Transaction", "Date", "Type", "Business line", "Category", "Amount", "Payment source",
                                             "Review status", "Description"],
               note="Transactions dated in the month that are not a purchase's own transaction, so nothing appears twice.")
    for t in (db.query(Transaction).filter(Transaction.transaction_date >= period.start, Transaction.transaction_date <= period.end)
              .order_by(Transaction.transaction_date, Transaction.id)):
        if t.id in all_purchase_txn:
            continue
        ws.append([t.transaction_id or f"#{t.id}", t.transaction_date, _v(t.transaction_type), _v(t.business_line), t.category or "",
                   _v(t.amount), t.payment_source or "", _v(t.review_status), t.description or ""])

    # 4 and 5 Frazer entries
    head = ["Sequential ID", "Date", "Stock #", "Description (as Frazer recorded it)", "Method (as recorded; meaning not inferred)",
            "Transaction type", "Amount", "Group", "In the total?", "Uploads holding it"]

    def entry(e):
        f = e["fields"]
        return [e["identity"], e["date"], f.get("stock_number") or f.get("stock") or "", f.get("description") or "",
                f.get("transaction_method") or "", f.get("transaction_type") or "", float(e["amount"]), e["entry_class"],
                ("Listed as a fee assessment; not money received" if e["entry_class"] == "fee_assessment" and e["state"] == "counted"
                 else STATE_TEXT.get(e["state"], e["state"])), ", ".join(e["uploads"])]

    ws = sheet("4_Frazer_Payment_Entries", head, note="Each Frazer entry dated in the period, once per Sequential ID. Late-fee entries are on tab 5.")
    total = Decimal(0)
    for e in sorted(tx["entries"], key=lambda e: (e["date"], e["identity"])):
        if e["entry_class"] == "fee_assessment":
            continue
        ws.append(entry(e))
        if e["state"] in ("counted", "undecided", "kept"):
            total += e["amount"]
    ws.append([])
    ws.append(["Total counted (source total, not reconciled" + ("; UNRECONCILED" if tx["unreconciled"] else "") + ")", "", "", "", "", "",
               float(total)])
    ws.cell(ws.max_row, 1).font = bold
    ws = sheet("5_Frazer_Late_Fee_Entries", head,
               note="Entries Frazer describes as late fees. Treatment pending CPA confirmation. Shown as recorded; not money received.")
    for e in sorted(tx["entries"], key=lambda e: (e["date"], e["identity"])):
        if e["entry_class"] == "fee_assessment":
            ws.append(entry(e))

    # 6 snapshots and evidence
    ws = sheet("6_Snapshots_And_Evidence", ["Snapshot", "File", "Export date", "Rows", "Balance as reported", "Month end?"],
               note="Frazer snapshots. Customer-balance rows are open balance accounts as reported by Frazer: not performing contracts "
                    "and not confirmed rentals.")
    sup = svc.supplied_dates(db)
    for etype, label in ((svc.fp.CUSTOMERS, "Customer balances"), (svc.fp.VEHICLES, "Vehicles")):
        for u in svc._snapshots(db, etype):
            d_, src = svc.effective_date(u, sup)
            if not (d_ is None or (period.month <= d_ <= period.end)):
                continue
            s = u.summary_json or {}
            ws.append([f"{label} {u.upload_id}", u.original_filename, svc.date_text(u, sup), u.row_count,
                       s.get("balance_sum_as_reported") if label == "Customer balances" else "", "Yes" if d_ == period.end else "No"])
    ws.append([])
    ws.append(["Record", "Status", "Coverage and where kept", "Still needed", "Disclosure to CPA"])
    for c in ws[ws.max_row]:
        c.font = bold
    for it in items:
        disc = "; ".join(f"{svc.user_name(d['event'].user)} on {_local(d['event'].created_at)}: {d['event'].body}" for d in it["disclosures"] if d["event"])
        ws.append([it["label"], it["status_text"], it["detail"], it["still"], disc])

    # 7 open exceptions
    ws = sheet("7_Open_Exceptions", ["Type", "Reference", "What", "Status", "Note"],
               note="Everything still open when this workbook was made. A disclosed record is still missing.")
    for it in items:
        if it["state"] != "done":
            disc = "; ".join(d["event"].body for d in it["disclosures"] if d["event"])
            ws.append(["Missing record", it["key"], it["label"], it["status_text"], disc or it["still"]])
    for a in exc["undecided"]:
        ws.append(["Frazer entry no longer listed", a["identity"], f"{a['description'] or a['entry_class']}, {float(a['amount']):.2f}, dated {a['date']}",
                   "Counted; no decision (unreconciled)", "Held in " + ", ".join(n for n, _ in a["held_in"]) + "; not listed in " +
                   ", ".join(n for n, _ in a["missing_from"])])
    for r in exc["revised"]:
        ws.append(["Frazer entry differs between uploads", r["identity"], f"{len(r['versions'])} versions",
                   "Left out of the totals; not decided", "Uploads: " + ", ".join(r["uploads"])])
    for ident in exc["errored"]:
        ws.append(["Frazer entry with read errors", ident, "", "Left out of the totals", ""])
    for x in exc["lapsed"]:
        ws.append(["Earlier decision no longer applies", x["identity"], f"{float(x['amount']):.2f}", "Counted once", "A later export lists it again"])
    for p in exc["pending"]:
        ws.append(["Purchase pending review", p.purchase_id or f"#{p.id}", f"{p.vendor.name if p.vendor else ''} {float(p.amount):.2f} on {p.purchase_date}",
                   "Pending review", ""])
    for p in exc["no_receipt"]:
        ws.append(["Purchase without a receipt", p.purchase_id or f"#{p.id}", f"{p.vendor.name if p.vendor else ''} {float(p.amount):.2f} on {p.purchase_date}",
                   "No receipt attached", ""])
    for i in exc["issues"]:
        ws.append(["Open question", i.issue_id, i.title, svc.STATUS_LABEL[i.status], ""])

    for w in wb.worksheets:
        if w.title != "1_Cover_And_Scope":
            for col in "ABCDEFGHIJKLMN":
                w.column_dimensions[col].width = 22
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
