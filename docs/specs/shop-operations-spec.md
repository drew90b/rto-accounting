# Shop Operations, Slice 1: Parts Ordering, Shipments and Receiving

**Status:** Draft SO-0.2, 2026-11-13. Built on `feature/shop-operations` (migrations `so01`, `so02`). Not merged, not deployed.
**Boundary:** shop records only. Shop actions write to the `shop_*` tables and, when a new vendor name is typed, to `vendors`
(the same find-or-create the Purchases form already uses). They never write a purchase, transaction, unit, document or payment.
The Purchases form may start a parts line in the same save as the purchase (section 7); the purchase and its transaction are
recorded exactly as before.
**Next slice (not here):** required-parts readiness, repair stages, paint booth events.

## 1. Purpose

Staff can see, per vehicle, which parts were ordered, which are still missing, and where (a shelf, a bin or inside the vehicle) the ones that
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
| REQ-SO-24 | **Receiving inside the intended vehicle (amends REQ-SO-04).** The storage-place choice on the receive form offers, besides the shelves and bins, **Inside the intended vehicle**, shown with the vehicle's unit number and description. The vehicle is the line's existing vehicle link (REQ-SO-01); nothing else is chosen or stored, so it cannot differ from the line's vehicle. The option is refused when the line has no linked vehicle (the database also requires one). It counts as a place for usable parts, so receiving no longer needs any shelf or bin to exist. A receipt is in a shelf/bin **or** inside the vehicle, never both, and "inside the vehicle" needs at least one usable part. Wherever a stored place is shown (the vehicle page and its receipt history, the purchase page's Parts card, Shop Readiness), an inside-the-vehicle place reads "the vehicle (unit number, year make model)". Voiding works as for any receipt. Shelf/bin receiving is unchanged. Numbers 20 to 23 are held by the uncommitted vehicle picker (SO-0.3) |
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
| AC-SO-21 | The receive page offers Inside the intended vehicle, naming the vehicle, with or without any shelf or bin set up |
| AC-SO-22 | Receive 1 of 2 inside the vehicle: the vehicle page shows 1 in the vehicle (unit number, description) and 1 outstanding, the history line says so, the purchase page and Shop Readiness show the same, and no purchase, transaction or unit changes |
| AC-SO-23 | One part received 1 into Bin B3 and 2 inside the vehicle shows both places; bin receiving behaves as before |
| AC-SO-24 | The option is refused for a line with no linked vehicle, and the database refuses a receipt that is both in a bin and inside the vehicle, or inside the vehicle with no usable part |
| AC-SO-25 | Voiding a receipt stored inside the vehicle puts the quantity back to outstanding. Migration `so04` upgrades with existing receipts unchanged and refuses to downgrade while any receipt is stored inside a vehicle |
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

## 7. Parts bought on the normal purchase screen (SO-0.2)

**Problem found in use:** a part bought through Record Purchase for a vehicle never appeared in Parts, because the two were
separate entries. Staff think "I bought a part", once.

| ID | Requirement |
|---|---|
| REQ-SO-13 | **One save.** On the purchase form, a PARTS category offers "list it in Parts" with two states: **Awaiting delivery** (preselected once the box is ticked) and **Already in hand**. Saving the purchase creates the outstanding parts line for the purchase's vehicle, on an order for the purchase's vendor that is linked to the purchase. Part description defaults to the purchase's Notes / Description; quantity defaults to 1. Tracking and expected date are added later in Parts |
| REQ-SO-14 | **One line per purchase.** A purchase tracks at most one parts line (unique in the database). Saving the purchase again, or forging the tracking fields on an edit, never adds or alters a line. Tracking may be turned on later from a purchase that has none, while the purchase is still editable |
| REQ-SO-15 | **The same purchase form sent twice records one purchase.** The Record Purchase form carries a one-time token (`purchases.submission_token`, unique). A repeat records nothing and shows the existing purchase, so no second transaction exists either |
| REQ-SO-16 | **Already in hand** still goes through the receiving step: after the save the person is taken to it to confirm how many usable units they have and where they went (a shelf, a bin or inside the vehicle, REQ-SO-24). Until then the units count as outstanding, labelled "in hand, not put away", never "awaiting delivery" |
| REQ-SO-17 | **Link, don't duplicate.** With a vendor's order number that matches an order already entered in Parts for the same vendor: a line there for the same vehicle and the same part description (case-insensitive) is adopted by the purchase and keeps its own quantity and receipts; otherwise the new line joins that order. An order with no purchase link gets this purchase; an existing link is left alone |
| REQ-SO-18 | **What stays out.** Tracking is refused, before anything is saved, for a non-PARTS category, for a Stock # that matches no vehicle on file, for a missing description or a quantity below 1. A parts purchase with tracking left off, and every ordinary expense, never reaches Parts. No vehicle is ever created by tracking |
| REQ-SO-19 | **No accounting effect.** Tracking writes `shop_*` rows only. Purchase amount, category, unit link and the transaction are whatever the purchase form alone would have produced |

| ID | Criterion |
|---|---|
| AC-SO-11 | A parts purchase for a vehicle saved with Awaiting delivery shows on that vehicle's Parts page as outstanding and awaiting delivery, without visiting Parts first |
| AC-SO-12 | Saved with Already in hand, the next screen is the confirm step; after choosing a bin the vehicle shows the units stored there and nothing outstanding for that part |
| AC-SO-13 | Sending the same new-purchase form twice leaves one purchase, one transaction, one parts line, and unchanged totals |
| AC-SO-14 | Saving the purchase's edit form again (twice) leaves one parts line and unchanged totals |
| AC-SO-15 | A part already entered in Parts under the same vendor and order number is linked, not listed twice |
| AC-SO-16 | An ordinary expense, and a parts purchase with tracking off, do not appear in Parts |
| AC-SO-17 | Tracking with no matching vehicle is refused and saves nothing |

| ID | Question | Built now (provisional) |
|---|---|---|
| DEC-SO-10 | **Should every parts purchase for a vehicle be tracked automatically?** | No. The person ticks "list it in Parts"; left off, the purchase is an expense only. Automatic tracking would put shop supplies and old purchases' parts into the outstanding count |
| DEC-SO-11 | **One part per purchase.** A single receipt often covers several parts | One tracked line per purchase from this form; further parts on the same receipt are added from the vehicle's Parts page with the same vendor and order number |
| DEC-SO-12 | **After the save.** If the purchase's vehicle or vendor is corrected later, should the parts line follow? | No. The line stays where it was created; an administrator cancels its remainder and the part is re-entered |
| DEC-SO-13 | **Repeat protection changes the purchases table** (one new nullable column). It also stops accidental double purchases that are not parts | Applies to every purchase entered through the form |

## 8. Choosing the vehicle on the purchase form (SO-0.3, 2026-12-06)

**Problem found on an iPhone (2026-11-14):** the Stock # field relied on the browser's own suggestion list, and iPhone Safari showed none. The person could not see which vehicles exist. Built 2026-11-14 as uncommitted work on `feature/shop-operations`; ported 2026-12-06 onto the exact-matching rules of owner decision D-APP-05 (see `docs/CLAUDE.md`, Stock #).

| ID | Requirement |
|---|---|
| REQ-SO-20 | **A visible picker.** Next to Stock # a **Choose vehicle** button opens tappable rows drawn by the page (no browser suggestion list). It opens on vehicles in progress (acquired, in inspection, in repair, waiting parts), newest first, each with unit number, year, make, model and VIN. A search box narrows by unit number or VIN. Tapping a row fills Stock #, and the form then names the vehicle the purchase will link to. Employees see identity only (REQ-SO-10); an administrator also sees the status label |
| REQ-SO-21 | **Search all vehicles.** When the vehicle is not in progress, **Search all vehicles** searches every vehicle on file, for any signed-in user. A vehicle found there can take the part; it is marked "Not in progress", and its status is not changed (REQ-SO-01) |
| REQ-SO-22 | **No match.** When nothing matches, the picker says what to do: check the unit number or VIN, or ask the person who maintains vehicle records. With "list it in Parts" ticked and a Stock # that does not identify exactly one vehicle, the page stops the save before sending and keeps everything typed. If the save reaches the server anyway, it is refused and the form is shown again with what was typed (the receipt file must be chosen again). No vehicle is created |
| REQ-SO-23 | **The picker decides nothing.** It only fills Stock #. The server matches Stock # by the D-APP-05 rule |

| ID | Criterion |
|---|---|
| AC-SO-18 | Choose vehicle lists in-progress vehicles; picking one and saving lists the part for that vehicle |
| AC-SO-19 | A vehicle outside the in-progress list is found through Search all vehicles; the part attaches and the vehicle's status is unchanged |
| AC-SO-20 | A Stock # that matches nothing, with tracking ticked: no purchase, transaction, parts line or vehicle is created, and the typed details remain on screen |

| ID | Question | Built now (provisional) |
|---|---|---|
| DEC-SO-14 | **Employees seeing status.** Should the picker show employees a vehicle's status label ("In repair", "Sold")? | No: employees see identity only, as REQ-SO-10 already says; administrators see the label. Needs the owner before changing (employee permissions) |
| DEC-SO-15 | **What counts as in progress.** | Acquired, in inspection, in repair, waiting parts. Everything else is reached through Search all vehicles |

