# Shop Operations, Slice 1: Parts Ordering, Shipments and Receiving

**Status:** Draft SO-0.1, 2026-11-13. Built on `feature/shop-operations` (migration `so01`). Not merged, not deployed.
**Boundary:** shop records only. This slice writes to the `shop_*` tables and, when a new vendor name is typed, to `vendors`
(the same find-or-create the Purchases form already uses). It never writes a purchase, transaction, unit, document or payment.
**Next slice (not here):** required-parts readiness, repair stages, paint booth events.

## 1. Purpose

Staff can see, per vehicle, which parts were ordered, which are still missing, and which shelf or bin holds the ones that
arrived. It answers "can we work on this car yet, and where is the part?" It is not inventory valuation and not an expense
record: money stays in Purchases.

## 2. Vocabulary

- **Vehicle**: an existing app Unit (`units.id`). This slice never creates one. A car that exists only in a Frazer export
  (a reconciliation row with no app Unit) cannot have parts ordered against it yet (DEC-SO-06).
- **Order**: one order placed with one vendor, identified by the vendor and the vendor's order reference. It may hold
  lines for different vehicles. It may be linked to one existing Purchase (the expense); the link copies and changes nothing.
- **Order line**: one part description and a whole-number quantity, for exactly one vehicle.
- **Shipment**: one package of an order, with a tracking number or link and an expected delivery date. An order may have
  several. A shipment lists how many units of which lines it carries.
- **Receipt**: one receiving event for one line: how many usable units arrived, how many arrived unusable, and the storage
  place the usable ones were put in. ("Receipt" here is a parts receipt, not a purchase receipt document.)
- **Storage place**: a named shelf or bin from a fixed list (for example "Bin B3").
- **Outstanding** = quantity ordered − usable units received (receipts that were not voided) − units cancelled.

## 3. Requirements

| ID | Requirement |
|---|---|
| REQ-SO-01 | **Vehicle identity.** Every line references an existing Unit by its integer key. No shop action creates or edits a Unit, and none changes `units.status` (including `waiting_parts`; see DEC-SO-05) |
| REQ-SO-02 | **Order lines.** From the vehicle's parts page a signed-in user adds a line with vendor, part description, quantity (whole number, 1 or more) and order reference. A line joins an existing order when the vendor matches (case-insensitive, as Purchases does) and the order reference matches exactly after trimming, and that order is not for a different vendor; otherwise a new order is created. A blank order reference always starts a new order |
| REQ-SO-03 | **Shipments.** A user records a tracking number or link, an expected delivery date and how many units of the line are in that package. Recording the same tracking text again on the same order adds the line to that existing shipment. A line may be spread over several shipments. A link is shown as a link only when it starts with `http://` or `https://` |
| REQ-SO-04 | **Receiving.** From a phone, a user records for one line: usable units, unusable units (optional), and a storage place (required when any usable unit arrived). A partial receipt is normal. Usable units may not exceed what is outstanding; nothing may be received on a cancelled remainder |
| REQ-SO-05 | **A repeated submission counts once.** Each receive form carries a one-time token. A second submission with the same token records nothing and shows the existing receipt. Enforced by a unique database constraint, and the line is locked while a receipt is counted so two phones cannot over-receive |
| REQ-SO-06 | **What the vehicle page shows.** Per line: ordered, usable received, outstanding, where each received quantity is stored, each shipment with tracking and expected date, and anything that arrived unusable. Outstanding stays visible until it is zero |
| REQ-SO-07 | **No financial effect.** Ordering, shipping and receiving create no Purchase, Transaction or expense, and change no cost. Linking an order to a Purchase stores only the link on the order. Tests compare the purchase, transaction and unit tables before and after |
| REQ-SO-08 | **Corrections do not erase.** A receipt, a shipment, or the remaining quantity of a line is never edited or deleted. An administrator voids a receipt or shipment, or cancels the remaining quantity, with a reason; the record stays visible with who, when and why, and stops counting |
| REQ-SO-09 | **Permissions (server).** Signed-out: nothing. Any signed-in user (administrator or employee): open the parts pages, add lines, record shipments, receive, link an unlinked order to a purchase. Administrator only: void a receipt, void a shipment, cancel a line's remaining quantity, change or remove a purchase link, manage storage places (PROVISIONAL, DEC-SO-01) |
| REQ-SO-10 | **What an employee sees of a vehicle.** Unit number, year, make, model and VIN only. No cost, customer, contract or status (DEC-SO-02) |
| REQ-SO-11 | **Attribution.** Every line, shipment, receipt, void and cancellation stores the signed-in user and the time, taken from the session, never from a form field |
| REQ-SO-12 | **Phone-first.** The vehicle parts page and the receive form work at 390 px wide with no sideways scrolling; the receive form is one short screen |

## 4. Acceptance criteria

| ID | Criterion |
|---|---|
| AC-SO-01 | Order 2 units of a part for a test vehicle; receive 1 into Bin B3. The vehicle page shows 1 usable in Bin B3 and 1 outstanding |
| AC-SO-02 | Receive the second unit. The page shows nothing outstanding |
| AC-SO-03 | Re-submitting the first receipt form (same token) leaves one receipt and the same counts |
| AC-SO-04 | One order holds lines for two different vehicles; each vehicle's page shows only its own lines |
| AC-SO-05 | An order with two shipments shows both, each with its tracking and expected date |
| AC-SO-06 | After the whole flow, the counts and contents of purchases, transactions and units are unchanged, and the unit's status is unchanged |
| AC-SO-07 | A signed-out visitor is sent to sign-in on every shop page and write. An employee is refused (403) on void, cancel, unlink and storage-place management, and the receipt is unchanged |
| AC-SO-08 | Receiving more usable units than are outstanding is refused and records nothing |
| AC-SO-09 | A voided receipt stops counting, stays visible with its reason, and the outstanding quantity returns |
| AC-SO-10 | The vehicle parts page and the receive form have no horizontal overflow at 390 px |

## 5. Decisions needed (provisional behaviour is built; each is a small change)

| ID | Question | Built now (provisional) |
|---|---|---|
| DEC-SO-01 | **Who may change what.** Should every employee be able to order and receive, or only named people? Who may void a receipt? | Any signed-in user orders, ships and receives; only an administrator voids or cancels |
| DEC-SO-02 | **Employees seeing vehicles.** Employees could not see units before. May they see unit number, year/make/model and VIN for every unit? | Yes, identity only |
| DEC-SO-03 | **Unusable arrivals.** A damaged or wrong part arrives. Does it count as arrived? | No. It is recorded and shown, and the unit stays outstanding until a usable one arrives or an administrator cancels the remainder |
| DEC-SO-04 | **Receiving more than ordered.** Vendor ships 3, we ordered 2 | Refused; add a line for the extra unit first |
| DEC-SO-05 | **Rental / unit status.** Should an outstanding part ever set a unit to "waiting parts", or receiving the last part move it on? | Never; status is untouched. Belongs with next slice's readiness rules |
| DEC-SO-06 | **Cars with no app Unit.** Frazer-only vehicles cannot take parts lines | Not supported; the unit must exist first (creating units stays where it is today) |
| DEC-SO-07 | **Storage places.** The real shelf and bin names, and whether staff may add one on the spot | Administrator-managed list; no names are shipped. "Bin B3" exists only in tests and the demo |
| DEC-SO-08 | **Purchase link.** Is one purchase per order right (one order paid in two charges, or one charge covering two orders)? Should an order with no purchase after N days be flagged for review? | One optional purchase per order; a purchase may be linked from several orders; nothing is flagged |
| DEC-SO-09 | **Labels.** "Parts" (menu), "Order line", "Storage place", "Usable", "Arrived unusable", "Outstanding" are provisional wording | As listed |

## 6. Not in this slice

Editing a line's description or quantity after entry (cancel the remainder and add a new line), moving a received part
between bins, using up or installing a received part, required-parts lists and readiness, repair stages, paint booth events,
parts cost per vehicle, golf-cart-specific wording, Excel export.
