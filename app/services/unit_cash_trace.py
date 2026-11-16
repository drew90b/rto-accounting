"""
Unit cash trace: what one unit cost and what came back for it, from the records that exist today.

READ-ONLY. This module only queries. It never adds, changes or deletes a row, and it creates no link
between a unit and Frazer.

Where each figure comes from, and why nothing else is used:

  Recorded purchase costs   purchases with purchases.unit_id = the unit (a direct link). Amount plus
                            shipping and other fees where they are recorded. NOT the purchase's
                            transaction (a copy with the same amount) and NOT units.acquisition_cost
                            (repeats the acquisition purchase); either would count the cost twice.
  Frazer match              Two paths, tried in this order:
                            EXACT     the unit's full VIN (units.vin_serial) equals the VIN of exactly one
                                      Frazer stock, that stock carries no other VIN, and no other unit has
                                      that VIN. This identifies the vehicle; its receipts are the unit's.
                            PROPOSED  only when the unit has no VIN: the purchase tag (purchases.stock_number,
                                      by habit the last five VIN characters) ends exactly one Frazer VIN,
                                      no other unit uses that tag and no other unit's VIN is that VIN.
                                      A lead, not an identity: receipts are shown apart, never confirmed.
                            Anything else is AMBIGUOUS (left unresolved) or NONE. Neither gives any
                            Frazer figures.
  Traced receipts           Frazer payment entries for the matched stock, counted once by Sequential ID
                            however many uploads repeat them. An ID seen with different content in two
                            uploads is a conflict: listed, flagged, left out of every total. On an exact
                            match they are the confirmed receipts; on a proposed match they are reported
                            apart and confirmed receipts stay None.
  Assessed fees             Frazer fee-assessment entries (for example Late Fee). Charges, not cash.
  Reported by Frazer        The latest customer-balance snapshot: down payment, cumulative payments
                            received, unpaid balance, fees owed. Cumulative figures are as Frazer reports
                            them (their meaning is DEC-37) and are never added to traced receipts.

Unknown values are None, never 0. Lifetime payback (confirmed receipts minus recorded costs) is given only
when history is complete: an exact match, no conflicting entries, entry-by-entry payments from the sale
date on, and an acquisition purchase with no blank cost fields. Otherwise it is "unknown", with reasons.
Labour is never recorded, so a known payback is still "before labour" (flag no_labour).
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Optional

from sqlalchemy.orm import Session

from app.models.frazer_intake import FrazerSourceRow, FrazerUpload
from app.models.purchase import Purchase
from app.models.unit import Unit
from app.services import frazer_parse as fp

TAG_LENGTH = 5
ZERO = Decimal("0.00")

# Frazer payment-entry fields that split a receipt. Anything not applied to these is "other".
APPLIED = {"contract": "applied_contract", "interest": "applied_interest", "fees": "applied_fees"}
APPLIED_OTHER = ("applied_pickup_note", "applied_other_receivables", "applied_repairs", "applied_recurring_fees")
SNAPSHOT_MONEY = ("sales_price", "down_payment", "amount_financed", "total_payments_received",
                  "contract_balance_received", "balance", "principal_balance", "fees_owed")


# --- result shapes ------------------------------------------------------------------------------------------------------

@dataclass
class Flag:
    code: str
    message: str


@dataclass
class CostLine:
    purchase_id: str
    purchase_date: date
    kind: str                      # acquisition | parts | other
    category: str
    amount: Decimal
    shipping_cost: Optional[Decimal]
    other_fees: Optional[Decimal]
    receipt_attached: bool

    @property
    def recorded_total(self) -> Decimal:
        return self.amount + (self.shipping_cost or ZERO) + (self.other_fees or ZERO)


@dataclass
class RecordedCosts:
    lines: list[CostLine]
    acquisition: Decimal
    parts: Decimal
    other: Decimal
    total: Decimal                 # what is recorded; see flags for what is not


@dataclass
class FrazerMatch:
    status: str                    # exact | proposed | ambiguous | none
    stock: Optional[str]
    tags: list[str]
    basis: str
    candidates: list[str] = field(default_factory=list)


@dataclass
class Entry:
    sequential_id: str
    transaction_date: Optional[date]
    entry_class: str
    description: str
    amount: Optional[Decimal]
    applied: dict                  # contract / interest / fees / other -> Decimal or None
    uploads: list[str]             # every upload that holds this entry


@dataclass
class Conflict:
    sequential_id: str
    uploads: list[str]
    versions: int


@dataclass
class Receipts:
    entries: list[Entry]
    total: Optional[Decimal]
    applied: dict                  # contract / interest / fees / other -> Decimal or None
    coverage_start: Optional[date]
    coverage_end: Optional[date]


@dataclass
class AssessedFees:
    entries: list[Entry]
    total: Optional[Decimal]


@dataclass
class FrazerReported:
    upload_id: str
    snapshot_date: Optional[date]
    sale_date: Optional[str]
    values: dict                   # SNAPSHOT_MONEY field -> Decimal or None
    snapshots_seen: int


@dataclass
class UnitCashTrace:
    unit_id: str
    as_of: date
    recorded_costs: RecordedCosts
    match: FrazerMatch
    # Confirmed unit totals: only what is tied to the unit directly. Receipts are confirmed only on an
    # exact full-VIN match; otherwise confirmed receipts are None ("not established"), not zero.
    confirmed_receipts: Optional[Decimal]
    # The Frazer entries for the matched stock (exact or proposed). On a proposed match they are never
    # folded into the confirmed totals. Named for the original proposed-only case.
    proposed_receipts: Optional[Receipts]
    assessed_fees: Optional[AssessedFees]
    reported_by_frazer: Optional[FrazerReported]
    frazer_vehicle_cost: Optional[Decimal]
    conflicts: list[Conflict]
    lifetime_payback: object       # Decimal (receipts minus recorded costs) or the string "unknown"
    payback_reasons: list[str]
    flags: list[Flag]


# --- helpers ------------------------------------------------------------------------------------------------------------

def _money(v) -> Optional[Decimal]:
    if v is None:
        return None
    s = str(v).strip().replace(",", "")
    if not s or not re.fullmatch(r"-?\d+(\.\d+)?", s):
        return None
    try:
        return Decimal(s).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def _date(v) -> Optional[date]:
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)) if v else None
    except ValueError:
        return None


def _sum(vals) -> Optional[Decimal]:
    """Sum, or None when any part is unknown."""
    vals = list(vals)
    if any(v is None for v in vals):
        return None
    return sum(vals, ZERO)


def _kind(category) -> str:
    name = getattr(category, "name", str(category))
    if name.startswith("auction"):
        return "acquisition"
    if name.startswith("parts"):
        return "parts"
    return "other"


def _tag(stock_number) -> Optional[str]:
    s = (stock_number or "").strip().upper()
    return s if len(s) == TAG_LENGTH else None


def _rows(db: Session, record_type: str, as_of: date):
    """Frazer rows of one type from parsed uploads made on or before as_of, oldest upload first."""
    return (
        db.query(FrazerSourceRow, FrazerUpload)
        .join(FrazerUpload, FrazerUpload.id == FrazerSourceRow.upload_id)
        .filter(FrazerSourceRow.record_type == record_type, FrazerUpload.status == "parsed")
        .order_by(FrazerUpload.uploaded_at, FrazerUpload.id, FrazerSourceRow.row_number)
        .all()
    )


def _uploaded_by(up: FrazerUpload, as_of: date) -> bool:
    return up.uploaded_at is None or up.uploaded_at.date() <= as_of


# --- the pieces ---------------------------------------------------------------------------------------------------------

def _recorded_costs(db: Session, unit: Unit, as_of: date, flags: list[Flag]) -> RecordedCosts:
    purchases = (
        db.query(Purchase).filter(Purchase.unit_id == unit.id, Purchase.purchase_date <= as_of)
        .order_by(Purchase.purchase_date, Purchase.id).all()
    )
    lines = [CostLine(p.purchase_id or f"#{p.id}", p.purchase_date, _kind(p.category),
                      getattr(p.category, "name", str(p.category)), Decimal(p.amount),
                      None if p.shipping_cost is None else Decimal(p.shipping_cost),
                      None if p.other_fees is None else Decimal(p.other_fees), bool(p.receipt_attached))
             for p in purchases]
    by = defaultdict(lambda: ZERO)
    for ln in lines:
        by[ln.kind] += ln.recorded_total
    costs = RecordedCosts(lines, by["acquisition"], by["parts"], by["other"], sum(by.values(), ZERO))

    if not lines:
        flags.append(Flag("no_purchases", "No purchase is linked to this unit."))
    if not any(ln.kind == "acquisition" for ln in lines):
        flags.append(Flag("no_acquisition", "No acquisition purchase is linked to this unit."))
    blank = sum(1 for ln in lines if ln.shipping_cost is None or ln.other_fees is None)
    if blank:
        flags.append(Flag("costs_blank", f"{blank} purchase(s) have shipping or other fees left blank: unknown, not zero."))
    no_receipt = sum(1 for ln in lines if not ln.receipt_attached)
    if no_receipt:
        flags.append(Flag("no_receipts", f"{no_receipt} of {len(lines)} purchase(s) have no receipt attached."))
    flags.append(Flag("no_labour", "Labour is not recorded anywhere for this unit; repair cost is parts only."))
    if unit.acquisition_cost is not None and lines and Decimal(unit.acquisition_cost) != costs.acquisition:
        flags.append(Flag("acquisition_cost_differs",
                          f"The unit's acquisition cost ({Decimal(unit.acquisition_cost)}) differs from its "
                          f"acquisition purchases ({costs.acquisition}); the purchases are used."))
    return costs


def _frazer_vins(db: Session, as_of: date) -> dict:
    """Frazer stock -> set of VINs seen on vehicle or customer-balance rows."""
    out = defaultdict(set)
    for rt in ("vehicle", "customer_balance"):
        for r, up in _rows(db, rt, as_of):
            if not _uploaded_by(up, as_of):
                continue
            stock, vin = (r.fields_json or {}).get("stock"), ((r.fields_json or {}).get("vin") or "").strip().upper()
            if stock and vin:
                out[str(stock)].add(vin)
    return out


def _vin(v) -> Optional[str]:
    v = (v or "").strip().upper()
    return v or None


def _exact_match(db: Session, unit: Unit, vin: str, vins: dict, flags: list[Flag]) -> FrazerMatch:
    stocks = sorted(s for s, vs in vins.items() if vin in vs)
    twins = [u for (u,) in db.query(Unit.vin_serial).filter(Unit.id != unit.id, Unit.vin_serial.isnot(None))
             if _vin(u) == vin]
    if len(stocks) == 1 and len(vins[stocks[0]]) == 1 and not twins:
        flags.append(Flag("match_exact", f"Frazer stock {stocks[0]} has this unit's full VIN, and no other unit or "
                                         "Frazer vehicle does."))
        return FrazerMatch("exact", stocks[0], [], "The full VIN matches one Frazer vehicle and one app unit.", stocks)
    if not stocks:
        flags.append(Flag("no_frazer_match", "No Frazer vehicle has this unit's full VIN."))
        return FrazerMatch("none", None, [], "No Frazer vehicle has the unit's full VIN.")
    reasons = []
    if len(stocks) > 1:
        reasons.append(f"{len(stocks)} Frazer stocks carry this VIN")
    if any(len(vins[s]) > 1 for s in stocks):
        reasons.append("the Frazer stock is listed with more than one VIN")
    if twins:
        reasons.append("another unit has the same VIN")
    flags.append(Flag("match_ambiguous", "Left unresolved; no Frazer figures are used: " + "; ".join(reasons) + "."))
    return FrazerMatch("ambiguous", None, [], "; ".join(reasons), stocks)


def _match(db: Session, unit: Unit, as_of: date, flags: list[Flag]) -> FrazerMatch:
    vins = _frazer_vins(db, as_of)
    for stock, vs in vins.items():
        if len(vs) > 1:
            flags.append(Flag("frazer_vin_conflict", f"Frazer stock {stock} is listed with more than one VIN."))

    vin = _vin(unit.vin_serial)
    if vin:
        return _exact_match(db, unit, vin, vins, flags)

    tags = sorted({t for (s,) in db.query(Purchase.stock_number).filter(Purchase.unit_id == unit.id) if (t := _tag(s))})
    if not tags:
        flags.append(Flag("no_tag", f"The unit has no VIN and no purchase carries a {TAG_LENGTH}-character tag; "
                                    "there is no lead to a Frazer record."))
        return FrazerMatch("none", None, [], f"No VIN and no {TAG_LENGTH}-character purchase tag.")

    candidates = sorted(s for s, vs in vins.items() if any(v.endswith(t) for v in vs for t in tags))

    # Other units whose purchases carry one of these tags, or whose VIN is a candidate's VIN, make it ambiguous.
    other_units = {u for (u,) in db.query(Purchase.unit_id).filter(
        Purchase.unit_id.isnot(None), Purchase.unit_id != unit.id,
        Purchase.stock_number.isnot(None)).filter(
        Purchase.stock_number.in_(tags + [t.lower() for t in tags])).distinct()}
    candidate_vins = {v for s in candidates for v in vins[s]}
    claimed = [u for (u,) in db.query(Unit.vin_serial).filter(Unit.id != unit.id, Unit.vin_serial.isnot(None))
               if _vin(u) in candidate_vins]

    if len(candidates) == 1 and len(tags) == 1 and not other_units and not claimed:
        flags.append(Flag("match_proposed",
                          f"Frazer stock {candidates[0]} is a proposed match: its VIN ends in the purchase tag "
                          f"{tags[0]}. A VIN ending is a lead, not a confirmed identity."))
        return FrazerMatch("proposed", candidates[0], tags,
                           f"Purchase tag {tags[0]} matches the end of one Frazer VIN, and no other unit uses it.",
                           candidates)
    if not candidates:
        flags.append(Flag("no_frazer_match", "No Frazer VIN ends in this unit's purchase tag."))
        return FrazerMatch("none", None, tags, "No Frazer VIN ends in the purchase tag.")
    reasons = []
    if len(candidates) > 1:
        reasons.append(f"{len(candidates)} Frazer stocks have a VIN ending in the tag")
    if len(tags) > 1:
        reasons.append(f"the unit's purchases carry {len(tags)} different tags")
    if other_units:
        reasons.append(f"{len(other_units)} other unit(s) use the same tag")
    if claimed:
        reasons.append("another unit already has that full VIN")
    flags.append(Flag("match_ambiguous", "Left unresolved; no Frazer figures are used: " + "; ".join(reasons) + "."))
    return FrazerMatch("ambiguous", None, tags, "; ".join(reasons), candidates)


def _entry(r: FrazerSourceRow, uploads: list[str]) -> Entry:
    f = r.fields_json or {}
    amount = _money(f.get("amount"))
    applied = {k: _money(f.get(col)) for k, col in APPLIED.items()}
    others = [_money(f.get(c)) for c in APPLIED_OTHER if c in f]
    applied["other"] = _sum(others) if others else ZERO
    return Entry(str(r.identity), _date(f.get("transaction_date")), r.entry_class or fp.UNCLASSIFIED,
                 f.get("description") or "", amount, applied, uploads)


def _entries(db: Session, stock: str, as_of: date, flags: list[Flag]):
    """Frazer payment-file entries for one stock: once per Sequential ID; conflicting versions set apart."""
    by_id = defaultdict(list)
    no_id = 0
    payment_uploads = []
    for r, up in _rows(db, "payment_entry", as_of):
        if not _uploaded_by(up, as_of):
            continue
        payment_uploads.append(up)
        if str((r.fields_json or {}).get("stock")) != stock:
            continue
        if _date((r.fields_json or {}).get("transaction_date")) and _date(r.fields_json["transaction_date"]) > as_of:
            continue
        if not r.identity:
            no_id += 1
            continue
        by_id[str(r.identity)].append((r, up))

    entries, conflicts = [], []
    for sid, versions in by_id.items():
        uploads = sorted({up.upload_id or f"#{up.id}" for _, up in versions})
        if len({r.content_hash for r, _ in versions}) > 1:
            conflicts.append(Conflict(sid, uploads, len({r.content_hash for r, _ in versions})))
            continue
        entries.append(_entry(versions[0][0], uploads))
    entries.sort(key=lambda e: (e.transaction_date or date.min, e.sequential_id))

    if conflicts:
        flags.append(Flag("conflicting_versions",
                          f"{len(conflicts)} Frazer entr{'y' if len(conflicts) == 1 else 'ies'} appear with different "
                          "content in different uploads; left out of every total until resolved (DEC-42)."))
    if no_id:
        flags.append(Flag("entry_without_id", f"{no_id} Frazer row(s) have no Sequential ID and are not counted."))
    repeated = sum(len(e.uploads) - 1 for e in entries)
    if repeated:
        flags.append(Flag("repeated_entries", f"{repeated} repeated copy(ies) of Frazer entries across uploads "
                                              "were counted once by Sequential ID."))
    starts = [u.observed_coverage_start or u.declared_coverage_start for u in payment_uploads]
    ends = [u.observed_coverage_end or u.declared_coverage_end for u in payment_uploads]
    start = min((d for d in starts if d), default=None)
    end = max((d for d in ends if d), default=None)
    return entries, conflicts, start, end


def _receipts(entries: list[Entry], start, end) -> Receipts:
    pay = [e for e in entries if e.entry_class == fp.PAYMENT]
    keys = ("contract", "interest", "fees", "other")
    return Receipts(pay, _sum(e.amount for e in pay), {k: _sum(e.applied.get(k) for e in pay) for k in keys}, start, end)


def _reported(db: Session, stock: str, as_of: date, flags: list[Flag]) -> Optional[FrazerReported]:
    snaps = [(r, up) for r, up in _rows(db, "customer_balance", as_of)
             if _uploaded_by(up, as_of) and str((r.fields_json or {}).get("stock")) == stock]
    if not snaps:
        flags.append(Flag("no_contract_snapshot", "Frazer lists no customer-balance row for the matched stock."))
        return None
    r, up = snaps[-1]
    f = r.fields_json or {}
    snap_date = up.declared_export_date or up.declared_coverage_end or (up.uploaded_at.date() if up.uploaded_at else None)
    return FrazerReported(up.upload_id or f"#{up.id}", snap_date, f.get("sale_date"),
                          {k: _money(f.get(k)) for k in SNAPSHOT_MONEY}, len(snaps))


def _vehicle_cost(db: Session, stock: str, as_of: date, costs: RecordedCosts, flags: list[Flag]) -> Optional[Decimal]:
    rows = [r for r, up in _rows(db, "vehicle", as_of)
            if _uploaded_by(up, as_of) and str((r.fields_json or {}).get("stock")) == stock]
    if not rows:
        return None
    cost = _money((rows[-1].fields_json or {}).get("original_cost"))
    if cost is not None and cost != costs.acquisition:
        flags.append(Flag("frazer_cost_differs",
                          f"Frazer lists the vehicle's cost as {cost}; the app's acquisition purchases total "
                          f"{costs.acquisition}. Neither is added to the other."))
    return cost


def _payback_gaps(match, receipts, conflicts, reported, costs, as_of) -> list[str]:
    """Why lifetime payback cannot be given. Empty means the history is complete."""
    gaps = []
    if match.status != "exact":
        gaps.append("No exact full-VIN match, so no receipt is a confirmed unit receipt.")
    if receipts is None or receipts.coverage_start is None:
        gaps.append("No payment history is available entry by entry.")
    else:
        sale = _date(reported.sale_date) if reported else None
        if sale is None:
            gaps.append("The sale date is not known, so it cannot be shown that payments are complete.")
        elif receipts.coverage_start > sale:
            gaps.append(f"Payments before {receipts.coverage_start.isoformat()} (sale {sale.isoformat()}) are not "
                        "available entry by entry; they exist only in Frazer's cumulative figures (DEC-37).")
        if receipts.coverage_end is None or receipts.coverage_end < as_of:
            gaps.append(f"No payment export covers {receipts.coverage_end.isoformat() if receipts.coverage_end else 'the period'}"
                        f" to {as_of.isoformat()}.")
    if receipts is not None and receipts.total is None:
        gaps.append("Some Frazer payment amounts are blank.")
    if conflicts:
        gaps.append("Some Frazer entries conflict between uploads and are left out.")
    if not any(l.kind == "acquisition" for l in costs.lines):
        gaps.append("No acquisition purchase is recorded.")
    if any(l.shipping_cost is None or l.other_fees is None for l in costs.lines):
        gaps.append("Some purchases have shipping or other fees left blank.")
    return gaps


# --- entry point --------------------------------------------------------------------------------------------------------

def trace_unit(db: Session, unit_pk: int, as_of: date) -> UnitCashTrace:
    """Trace one unit's cash as of a date. Raises LookupError if the unit does not exist. Writes nothing."""
    unit = db.get(Unit, unit_pk)
    if unit is None:
        raise LookupError(f"No unit with id {unit_pk}.")
    flags: list[Flag] = []
    costs = _recorded_costs(db, unit, as_of, flags)
    match = _match(db, unit, as_of, flags)

    receipts = fees = reported = vehicle_cost = None
    conflicts: list[Conflict] = []
    if match.status in ("exact", "proposed"):
        entries, conflicts, start, end = _entries(db, match.stock, as_of, flags)
        receipts = _receipts(entries, start, end)
        fee_entries = [e for e in entries if e.entry_class == fp.FEE]
        fees = AssessedFees(fee_entries, _sum(e.amount for e in fee_entries))
        other = [e for e in entries if e.entry_class not in (fp.PAYMENT, fp.FEE)]
        if other:
            flags.append(Flag("unclassified_entries", f"{len(other)} Frazer entr{'y is' if len(other) == 1 else 'ies are'} "
                                                      "neither a payment nor a fee and are not totalled."))
        reported = _reported(db, match.stock, as_of, flags)
        vehicle_cost = _vehicle_cost(db, match.stock, as_of, costs, flags)
        sale = _date(reported.sale_date) if reported else None
        if start and (sale is None or start > sale):
            flags.append(Flag("history_starts", f"Frazer payment entries in the app start {start.isoformat()}; "
                                                "earlier payments exist only in Frazer's cumulative figures."))

    confirmed = receipts.total if match.status == "exact" and receipts is not None else None
    reasons = _payback_gaps(match, receipts, conflicts, reported, costs, as_of)
    payback = confirmed - costs.total if not reasons and confirmed is not None else "unknown"

    return UnitCashTrace(
        unit_id=unit.unit_id or f"#{unit.id}", as_of=as_of, recorded_costs=costs, match=match,
        confirmed_receipts=confirmed, proposed_receipts=receipts, assessed_fees=fees, reported_by_frazer=reported,
        frazer_vehicle_cost=vehicle_cost, conflicts=conflicts, lifetime_payback=payback,
        payback_reasons=reasons, flags=flags)
