# RTO Accounting System — Progress Log

Tracks what has been built, decisions made, and current state of the system.
Update this file as work is completed.

---

## Current State

**Phase:** 1.5 — Workflow Hardening (in progress); Phase 5 employee access deployed
**As of:** 2026-10-24
**Server:** The running instance is the systemd service `rto-web` (enabled, since 2026-10-24) on ubuntu-dev: uvicorn as `drew`, bound to its Tailscale address on port 8000, against `rto_accounting_dev`. Manage it with `sudo systemctl restart|status rto-web` and `journalctl -u rto-web`; see README "Running as a service". Crash-restart and reboot tests passed 2026-10-24.
**Database:** Migrations 001–009 exist in the repo and `rto_accounting_dev` is at 009 (applied 2026-10-24). Employee sign-in is live; see the 2026-10-23 "Employee Sign-In" entry.
**Backups:** A nightly systemd timer (`rto-backup.timer`, 02:30 America/Chicago) writes verified database, receipt and configuration backups to `~/rto-backups/auto`, then copies the newest one, encrypted, to a private Backblaze B2 bucket (enabled 2026-10-25; everything is kept). Local retention is 14 days plus weekly/monthly; the cloud keeps every upload. The cloud path was restore-tested once (2026-10-25). The first unattended timer run had **not yet occurred** as of 2026-10-25 00:56 UTC (next 07:30 UTC); confirm it in the journal. Known gaps: D-0001 not protected, no failure alert, no backfill of a missed upload, the B2 key can delete, and a geographically separate key-recovery location is pending. These are application/data backups, not a VM-image backup. See `docs/backup_recovery.md`.
**Open work:** Pending: Belinda's office-computer onboarding, HTTPS through Tailscale Serve, a geographically separate key-recovery location and the other backup follow-ups (alert, backfill), and a planned server move (runbook section 12). Historical inventory reconciliation is paused (see 2026-10-23 entry). Immediate business milestones, not yet done: November purchase capture, then closing November's books in December.

---

## Completed Work

### 2026-12-06 — Shop Readiness: arrived shipments are no longer "late", and the sales handoff shows where parts are (not yet deployed)

- **Why (benchmark C-02B):**
  - A car whose first shipment (expected Nov 27) had arrived still showed "expected Nov 27 (late)" while its second shipment (Dec 4) was on its way. This was a false morning alarm.
  - A car on the sales handoff list didn't say that its received parts were on Shelf A1, so parts could be stranded at delivery.
- **What:**
  - A part's expected date comes only from shipments that have not arrived. A shipment has arrived when receipts recorded against it cover its quantity. Receipts that don't name a shipment close shipments only once everything shipped has arrived; nothing is guessed.
  - Handoff rows show "Parts received for this car: n in <place>" with a link to the car's parts.
  - No migration.
- **Tests:** 3 new in `tests/test_shop_readiness.py`, each failing before the change; full suite 842 passed, 9 skipped; browser acceptance on PostgreSQL 51/51 and 66/66.

### 2026-12-06 — Units: a VIN already on another unit is refused (not yet deployed)

- **Why:** one car must be one unit, or its costs split. On the manual unit form, an exact repeated VIN crashed the save (losing what was typed), and the same VIN in other capitals or with spaces was accepted as a second car, because the database's uniqueness check is case-sensitive.
- **What:** adding a unit, or changing a unit's VIN, to a VIN already on another unit (ignoring case and surrounding spaces) is refused. The message names the existing unit and links to it, and the form is shown again with everything typed. Nothing is merged or changed on the existing unit. Surrounding spaces are trimmed from a saved VIN. Salvaged in part from the unmerged fleet-honesty work (REQ-FH-12). No migration.
- **Data:** live data (read-only, 2026-12-06) has 5 units with a VIN, no duplicates in any case or spacing, and none with surrounding spaces.
- **Tests:** 3 new in `tests/test_unit_vin_guard.py`; full suite 839 passed, 9 skipped. The lookup was checked on PostgreSQL.

### 2026-12-06 — Enum columns declared as the varchar the migrations built (known defect since v0.3.0; not yet deployed)

- **Why:** 27 model columns declared native PostgreSQL enums, but every migration built them as varchar. Saving two or more rows of the same model in one flush (for example several units, purchases or transactions in one save) failed on a migrated database with `type "unittype" does not exist`. No current screen does that, but any future bulk entry or import would.
- **What:** every enum column is now `native_enum=False` with the column's actual length. Stored values (the enum name) are unchanged, and there is no migration. This replaces the narrower, never-merged fix of 2026-11-08 (`fix/purchase-enum-varchar`, purchases only).
- **Tests:** `tests/test_enum_columns_postgres.py` (opt-in, `ENUM_PG_URL` set to a disposable migrated database) checks every enum column against the migrated schema and flushes several rows of each affected model. It failed before the fix and passes after. Full suite 838 passed, 7 skipped. The browser acceptance runs on PostgreSQL passed: purchase linking 51/51, guided preparation 66/66. The live column types were checked read-only and match.

### 2026-12-06 — Choose vehicle on the purchase form (not yet deployed; builds on the stock-number change)

- **Why:** iPhone Safari never showed the Stock # suggestion list, so people typed vehicle numbers from memory (the source of typos like "U-002").
- **What:** a **Choose vehicle** button lists vehicles in progress as tappable rows, with search by unit number or VIN and **Search all vehicles**; tapping fills Stock # and the form names the vehicle it will link to. Listing a part in Parts with a Stock # that doesn't identify one vehicle is stopped before sending, with everything kept. Employees see identity only; administrators also see status. Ported from the uncommitted 2026-11-14 picker, which stays untouched in its worktree. Spec: `docs/specs/shop-operations-spec.md` section 8. No migration.
- **Tests:** 5 new in `tests/test_vehicle_picker.py`; full suite 836 passed, 7 skipped. Browser and PostgreSQL acceptance at phone and desktop width: 51 checks. **Not tested in Safari or on a physical iPhone.**

### 2026-12-06 — Purchases: a stock number links only to the vehicle it exactly identifies (not yet deployed)

- **Why:** a parts purchase typed against "U-002" for U-0002 saved unlinked under "Purchase recorded", could be marked reviewed, and left the vehicle's Unit Cash Trace short (benchmark C-01D).
- **What:** exact matching on unit number, full VIN, or the vehicle's own acquisition stock number (owner decision 2026-12-06); several qualifying vehicles link nothing; the form previews the vehicle before saving; an unresolved stock number is saved as typed, shown as not linked, flagged, and blocks Reviewed until corrected, confirmed, or kept unlinked by an administrator with a reason; a refused save keeps everything typed. No migration.
- **Tests:** 12 in `tests/test_purchase_stock_link.py`; refusal tests updated for the kept-input form. Browser and PostgreSQL acceptance on a disposable database, phone and desktop: 43 checks.

### 2026-12-06 — CPA workbook: undated snapshots not shown as a month's evidence (deployed 2026-12-06 in v0.4.1)

- **What:** tab 6 of the CPA workbook listed a Frazer upload with no supported export date in every month's snapshot table (benchmark C-09C). It now lists only snapshots dated in the month; an undated or Unknown upload appears in a separate "not assigned to any month and not counted" section, and the upload is never changed. A supplied export date attributes it to that month only. No migration.
- **Tests:** 3 new in `tests/test_undated_snapshot_months.py`; full suite 819 passed, 7 skipped.

### 2026-12-05 — Guided Monthly Preparation, Slice 1a (deployed 2026-12-05 in v0.4.0)

- **What:** a guided preparation card at the top of Monthly Review (four plain-language steps, one next action, "Not reconciled · Not closed"), explicit preparation policies, three outcomes for missing-record issues, supplied export dates for undated snapshots, a preparation sign-off, a 7-tab CPA workbook, and a month filter on the purchase review queue. Details in `docs/monthly_review.md`, "Guided preparation".
- **Owner decisions (2026-12-05):** PD-01 single-owner sign-off only when explicitly configured, recording the reviewer and that independent review was not performed; PD-02 one administrator may record Square or the floor-plan statement as not required, with a reason and an evidence reference where one exists; PD-03 missing-record issues end as Evidence received, Not required, or Missing — disclosed to CPA, and a disclosed gap stays visible in the app and the workbook.
- **Migration `mp01`:** two new insert-only tables, `preparation_policy_settings` and `review_export_dates`. No existing table or row changes. Downgrade refuses while either holds rows.
- **Tests:** 17 new (15 in `tests/test_guided_preparation.py`, 2 in `tests/test_monthly_review.py`); 7 existing Monthly Review tests changed, 4 for PD-03 (the old guarantees kept for issues PD-03 does not cover) and 3 for the new layout. Full suite 791 passed, 7 skipped.
- **After sign-off (correction, same day):** "Changed since sign-off" with when/who/what and stated detection limits, sign-off and withdrawal history, a summary kept in the sign-off record, earlier disclosures shown with their current status, and "Figures as of <generation time>" on every workbook tab. No migration. 6 new tests in `tests/test_after_signoff.py`; full suite 797 passed, 7 skipped.
### 2026-12-05 — Stage 1 stabilisation after the v0.3.0 audits (deployed 2026-12-05 in v0.4.0)

Two independent audits of v0.3.0 reported defects. Each one fixed below was reproduced first. No migration, no new
permission, no business-rule change.

- **Unit Cash Trace:** payment coverage now comes from every payments export, using its declared range first, and any
  uncovered day between the sale and the as-of date is a named gap (no payback, no break-even estimate). A quiet last week
  no longer shortens a declared range. A down payment Frazer reports must appear as Frazer's own "Down Payment" entry before
  the history counts as complete (never assumed; DEC-37 stays open). The "stock listed with more than one VIN" warning
  appears only on units whose match involves that stock.
- **Purchases:** an explicit $0.00 shipping or fee is stored and shown as zero; a blank stays unknown (no fee is inferred).
- **Transactions:** a transaction created by a purchase can no longer have its purchase-owned fields (date, type, line,
  amount, description, category, unit, vendor, payment source) changed on the Transactions page; they change only
  through the purchase and its review lock. Other coding fields still save.
- **Employee view:** purchase pages no longer show a unit's acquisition cost or the admin-only unit link to employees
  (REQ-SO-10); administrators see "Unknown" instead of $0.00 when no cost is recorded.
- **Vehicle Reconciliation:** an upload reconciliation cannot load (for example one stock listed twice) is refused on its
  own, with its reason shown; the other uploads are still used and Refresh no longer returns an error.
- **Dashboard:** the money cards say they cover this app's records only (not Frazer) and name units with no cost recorded.
- **Tests:** 19 new; full suite 793 passed, 7 skipped; the shop, vehicle-reconciliation and receipt PostgreSQL tests
  run on disposable databases; a 25-check browser run at phone width on disposable PostgreSQL with synthetic accounts.

### 2026-12-05 — Receiving option "Inside the intended vehicle" (branch `feature/shop-receive-in-vehicle`; not merged, not deployed)

- **What:** the receive form's storage place now offers **Inside the intended vehicle**, named with the vehicle's unit number and description, next to the shelves and bins (REQ-SO-24). It uses the part line's existing vehicle link, so nothing else is chosen or stored, and it is refused for a line with no linked vehicle. Receiving into a shelf or bin is unchanged. With the new option, receiving works even before any bin has been set up.
- **Shown:** a place inside the vehicle reads "the vehicle (U-0003, 2015 DEMOMAKE WAGON)" on the vehicle page, in its receipt history, in the Parts card on the purchase page, and in Shop Readiness.
- **Migration `so04`:** adds `shop_receipts.stored_inside_vehicle` (boolean, not null, default false) and replaces one check. `ck_shop_receipt_location` now also accepts "inside the vehicle", and a new `ck_shop_receipt_one_place` forbids both a bin and the vehicle, or the vehicle with no usable part. Existing receipts keep their meaning. Downgrade refuses while any receipt is stored inside a vehicle.
- **Tests:** 14 new; full suite 709 passed, 5 skipped, with the PostgreSQL concurrency tests run. Migration upgrade, refused downgrade, clean downgrade and re-upgrade checked on an isolated PostgreSQL database seeded at `so03`.

### 2026-11-16 — Transactions list paged (feature branch; not merged, not deployed)

- **Transactions list:** 50 per page with Previous / Next and "Page X of Y", the same controls as Purchases. All six filters (type, line, revenue stream, review status, date from, date to) stay applied when changing page. A page number below 1 or past the end shows the nearest real page.
- **Order:** newest first, as before. Transactions on the same date are now ordered by entry (latest entered first) so a row cannot appear on two pages or on none; before, their order within a date was not fixed.
- **Unchanged:** the Excel export still returns every matching row; the list remains administrators only. No migration, no stylesheet change.
- **Follow-up 2026-12-05 (after a browser check):** (1) the table is now a sideways-scroll region on a phone (`.table-container.mr-scroll`, the class `main` already has) instead of being cut off at the right edge; (2) a page value that is not a whole number (`abc`, `2.5`, blank) shows page 1 instead of an error page; (3) the Export Excel link now says what it exports. **The export has only ever applied the two dates**: it exports every transaction in the date range and ignores the type, line, revenue stream and review filters. The link reads "Export Excel: all in date range" (or "all transactions" with no dates), and a note appears when one of the other four filters is set. Export behaviour itself is unchanged. All six filters were already kept on Previous/Next; a test now covers all six together.
- **Tests:** `tests/test_transaction_pagination.py` (9). Full suite 659 passed, 5 skipped. Also checked over HTTP against a throwaway PostgreSQL database with 137 made-up transactions and test accounts.

### 2026-11-16 — Shop Readiness list (approved 2026-11-18; feature branch, not merged, not deployed)

- **What:** a new page, Shop Readiness (`/shop/readiness/`), open to any signed-in user like Parts. One shared list of up to five cars in progress. Each car shows its status, one next action (what, owner name, due date, overdue flag), its outstanding parts with the expected arrival when a shipment has one, and the bins holding parts already received. Cars can be reordered and taken off; actions are completed or cancelled with a reason. Nothing is deleted.
- **Reused:** `units.status` (read only) and the Parts records through `shop_service` (outstanding quantity, shipment expected dates, bins).
- **Rule kept:** no route here writes a Unit (REQ-SO-01). Completing an action or receiving the last part leaves the status alone. A car appears under "Ready for the sales handoff" only when its status is Frontline ready, which is still set on the Units page (administrators). A Frontline ready car no longer takes one of the five places.
- **Files:** `app/models/shop_readiness.py`, migration `so03` (two new tables, `shop_priorities` and `shop_actions`; no existing table changed), `app/services/shop_readiness_service.py`, `app/routes/shop_readiness.py`, `app/templates/shop/readiness.html`, `app/scripts/shop_readiness_demo.py`, `tests/test_shop_readiness.py`, a sidebar link, and the employee allow-list in `tests/test_access.py`.
- **Tests:** 10 new; full suite 640 passed, 5 skipped (with the PostgreSQL concurrency tests).
- **Approved by Drew, 2026-11-18:** employees may use the page; the owner is a typed name, not a login; the list is shared, not one per person; nobody can set Frontline ready from this page (that stays on the Units page, administrators only).

### 2026-11-13 — Parts bought on the purchase screen reach Parts in the same save (feature branch; not merged, not deployed)

Found in the phone demo: a part bought through Record Purchase for a vehicle did not appear in Parts. Spec section 7 (SO-0.2), migration `so02` (three nullable/defaulted columns; no data change).

- **Purchase form:** a PARTS category offers "list it in Parts" with **Awaiting delivery** (preselected) or **Already in hand**. The save records the purchase and transaction exactly as before and creates the outstanding parts line for the purchase's vehicle, linked to the purchase. In hand goes straight to the receiving step to confirm quantity and bin.
- **Repeat-safe:** one parts line per purchase (unique); re-saving the purchase adds nothing. The Record Purchase form now carries a one-time token (`purchases.submission_token`), so the same form sent twice records one purchase and one transaction.
- **Stays out:** ordinary expenses, parts purchases with tracking off, and anything whose Stock # matches no vehicle (refused before saving; no vehicle is created).
- **Link, don't duplicate:** a part already entered in Parts under the same vendor and order number is adopted by the purchase.
- **Decisions open:** DEC-SO-10..13 (automatic tracking, one part per purchase, later corrections, the new purchases column).
- **Fixed after the first phone try (2026-11-13):** a refusal message containing "#" was cut off in the redirect ("To track this part, Stock"); it is now fully encoded, names the stock number typed, and says nothing was saved. Stock # now suggests the vehicles on file (unit number, year, make, model), and the placeholder no longer shows a made-up unit number.
- **Tests:** `tests/test_shop_purchase_parts.py` (14); full suite 626 passed, 5 skipped including the PostgreSQL concurrency tests; `so02` up/down/up on the private cluster; the flow from New Purchase in headless Chromium at 390 px (20 checks).
- **Owner retest on a laptop (2026-11-14, demo database): passed**, including correcting an existing purchase whose Stock # matched no vehicle and a fresh purchase through receiving.
- **Still to retest: the Stock # vehicle suggestions on an iPhone.** They have not been checked on a physical phone since the fix.

### 2026-11-13 — Shop operations slice 1: parts ordering, shipments, receiving (feature branch; not merged, not deployed)

Spec `docs/specs/shop-operations-spec.md` (SO-0.1). A **Parts** page per existing vehicle (`/shop/vehicles/{unit id}`, linked from the unit and vehicle-reconciliation pages and the menu for both roles): order lines (vendor, part, quantity, order reference; one order can hold lines for several vehicles), shipments with tracking and expected date (an order can ship in pieces), phone receiving of usable units into a named shelf or bin, and a per-vehicle view of ordered / usable received / outstanding / where stored.

- **Boundary:** writes only `shop_*` tables (migration `so01`, additive; written on `vr01`, re-pointed to `fh02` on 2026-11-27) and a Vendor when a new name is typed. Never creates or changes a purchase, transaction or unit; `units.status` is untouched. An order may point at one existing Purchase; the link changes nothing on it.
- **Counting:** outstanding = ordered − usable received (not voided) − cancelled. A repeated receive submission counts once (one-time form token, unique constraint, row lock on the line). Receiving more than outstanding is refused.
- **Permissions (provisional):** any signed-in user orders, records shipments and receives; an employee sees vehicle identity only (unit number, year/make/model, VIN). Voiding a receipt or shipment, cancelling a remainder, changing a purchase link and managing shelves/bins are administrator-only. Nothing is edited or deleted; voids keep who, when and why.
- **Decisions open:** DEC-SO-01..09 in the spec (who may order/receive/void, employees seeing units, unusable arrivals, over-receipt, unit status, Frazer-only cars, real bin names, purchase-link rule, labels).
- **Tests:** `tests/test_shop_parts.py` (19), `tests/test_shop_parts_pg.py` (2, opt-in via `SHOP_PG_URL`: simultaneous receipts). The acceptance flow was also run in headless Chromium at 390 px against a private throwaway PostgreSQL cluster (23 checks, no horizontal overflow). `rto_accounting_dev` and the Frazer release were not touched.
- **Demo seed:** `python -m app.scripts.shop_parts_demo CREDENTIALS_FILE` (refuses any database not named demo/test).
- **Merge note (resolved 2026-11-27):** the Frazer helper release added `fh01`/`fh02` on `vr01` and merged first; `so01` now follows `fh02`, giving one head (`so03`).

### 2026-11-08 — Monthly Review workspace (built on an unmerged feature branch; not deployed)

Spec v0.5 section 20 (Increment M) and an administrator-only **Finance → Monthly Review** page: close workday indicator, month-end close progress bar, closing schedule, records received and missing, issues with owners and history, supported figures, reconciliation status and owner review notes. It reviews a month and never reconciles, verifies or closes one. Details: [`monthly_review.md`](monthly_review.md).

- **Honest by construction:** a close step completes only when its records, capabilities, decisions and recorded confirmation/review are all satisfied. No gated capability is built and no decision is confirmed, so progress is 0% and Formal close is blocked; resolving an issue or saving a note changes neither.
- **Provisional:** the business calendar (six assumed holidays, WD0 = last business day) is labelled provisional until confirmed (DEC-40).
- **Integration:** this branch combines main + Opening Snapshot (010) + Frazer intake (011) + Monthly Review (012); the combined sequence was tested on a disposable PostgreSQL. The clock-dependent Opening Snapshot test was fixed here. Nothing is committed, merged, pushed or deployed.
- **Refinement (same day):** separate Preparation and Close readiness bars built from evidence milestones; a restricted **My actions** view for assignees (migration 013 adds issue files); controlled not-applicable rules (only CL-4 under a stated condition with two administrators); a compact phone-friendly overview; the calendar anchors made explicit and the BD/WD equivalence verified (no failing example). Spec v0.5.1.
- **Phone fix:** wide tables were silently clipped by the shared `overflow: hidden` table wrapper; they now stack into labelled rows on phones (scoped, desktop geometry unchanged), verified in Chromium at 375/390/430 px including expanded sections and My actions.
- **Tests:** full suite passes (523 passed, 2 skipped, including the PostgreSQL migration tests).

### 2026-11-08 — Frazer CSV Intake and Preview (built on an unmerged branch; not deployed)

Spec v0.4 section 19 (Increment F) and an administrator-only **Finance → Frazer Intake** screen: upload a Frazer vehicle, customer-balance or payments CSV, see counts, source totals, new/unchanged/changed/conflicting/unresolved, exceptions with source line numbers, and cross-file checks. Nothing is written to purchases, units, payments or cash records. Details: [`frazer_intake.md`](frazer_intake.md).

- **Verified on the real Nov 8 files** (private report outside Git): every preliminary count and amount confirmed (108 vehicles, 64 customer balances, 22 transaction entries; amounts are in the private report); the customer-balance layout is now implemented; the declared period (filename) is shown apart from the dates present (Nov 2 to 7).
- **Tests:** full suite passes; 22/22 HTTP end-to-end checks on a disposable PostgreSQL; combined migration sequence 009 > 010 > 011 tested. Merge order decided: Opening Snapshot first.
- **Bug found by the real files and fixed:** the payments cross-file check compared Sequential ID with stock numbers.
- **Not done:** no commit, merge, push, deploy, live migration or live import. Merge Opening Snapshot (010) first, then re-point 011 to 010 (one line; see `frazer_intake.md`).

### 2026-11-08 — Google Form Purchase Catch-Up Import (52 purchases)

Applied the reviewed catch-up of purchases that were in the old Google Form register but not in the app. Source data, reports and the import file are kept outside Git (`/home/drew/rto-reviews/2026-11-08-purchase-catchup/`).

- **Identity:** `source_reference = historical-import:<sheet row>` (header = row 1), the same scheme as the original import; checked against all 959 existing imported purchases (dates agree on all).
- **Applied to the live database:** 52 purchases totalling $4,626.92 (PO-3791 to PO-3842), one purchase and one transaction each. All **Pending**, payment source `Unknown - needs review`, no receipts attached, `entered_by = "Historical Import (catch-up 2026-11-08)"`. 0 units and 0 vendors created. A second run skipped all 52.
- **Code (deployed, merge 23044f7):** the importer now requires a `review_status` column and honors it (the old importer forced Reviewed), passes `payment_source` through, and takes `--entered-by` and `--no-new-vehicles`; receipt links are no longer printed. The review queue exempts from the missing-payment-source and missing-receipt flags only purchases with a `source_reference` **and** `entered_by = "Historical Import"` (all 959 original rows), so the new rows show both flags. `docs/historical_import_catchup.md` records the rules.
- **Held, not imported (59 rows; a row can have more than one reason, so the counts below overlap):** 10 text amounts and 2 mismatched amounts; 40 AUCTION-labelled rows that read as parts and 7 with category `Parts`; 10 IAA vehicle purchases (text amounts, and one stock tag on two vehicles); 1 row skipped by the earlier import for an unknown reason; 1 stock tag that looks like an amount. The four existing rows whose amounts differ from the corrected sheet (rows 119, 160, 167, 210) were left unchanged.
- **Receipts:** the sheet's Google Drive links are inventoried only. No attachment importer exists and none was built; nothing was downloaded or attached.
- **Safeguards:** fresh backup before the import (`rto_20261108_134440`, restore-checked); target database verified before running; the importer's `--dry-run` was not used against the live database; read-only verification of all 52 rows afterwards.
- **To do next:** review the 52 Pending purchases in the Review Queue (resolve the payment source and attach the receipt on each), then decide the held rows.

### 2026-10-29 — Outage Diagnostics Logger (read-only investigation; not yet installed)

The app was reported to be intermittently unreachable after the server was reconnected through a TP-Link RE315 extender. Nothing was restarted and no network, Tailscale, router or application setting was changed.

- **Added:** `deploy/rto-netcheck.py` with a systemd unit and logrotate config (30-second samples; report command). Usage, limits, the laptop-side check and removal: README "Outage diagnostics". Validated by a live `once` probe, a 100-second run into a scratch directory, and unit tests of the outage grouping; the unit file passed `systemd-analyze verify` and the logrotate config a dry run. Installing it needs sudo and was **not done**; the commands are in the README.
- **Observed, from the VM's logs (the VM is a Proxmox guest; ens18 is a virtual NIC):**
  - At the 2026-10-28 01:59 UTC boot the VM got `192.168.0.100/24` via gateway `192.168.0.254`. At 02:09:44 UTC, after "DHCP lease lost", it got `192.168.1.205/24` via `192.168.1.254`, which it still has. It was therefore on a different subnet for about 10 minutes.
  - `tailscaled` started with no usable route and could not resolve its log server. `rto-web` failed to start four times (02:01 to 02:07 UTC: the pre-start wait for the Tailscale address ran out) and started at 02:07:54 UTC, which is why its restart counter reads 4. It has run continuously since.
  - The clock was stepped at 02:07:48 UTC ("Clock change detected").
  - From 02:10 UTC to the time of this check there are no gateway, link-carrier, DHCP or `rto-web` errors in the journal, no reboots, and `/login` on the bound address answered 200 in about 1 ms. Tailscale was Running; the laptop `drewhome` showed offline (last seen about 1 day earlier; that does not establish why it disconnected), the iPhone active with a direct connection.
  - `tailscaled` logged a peer with a changing key and "derp-9 does not know about peer" at 00:33 to 00:40 UTC; the peer is most likely a client reconnecting, which is unconfirmed.
- **Who supplied 192.168.0.100 (checked read-only, 2026-10-29):** unknown. The only record is one systemd-networkd line, "DHCPv4 address 192.168.0.100/24, gateway 192.168.0.254 acquired from 192.168.0.254", which names the DHCP server only by IP address. networkd keeps just the current lease (`/run/systemd/netif/leases/2`, now 192.168.1.205 from server 192.168.1.254, the AT&T gateway the VM uses today), so the earlier lease's server MAC, name and options are gone, and no ARP entry for 192.168.0.254 remains. An IP address cannot identify a device. Possible suppliers include the extender in a default or setup state or another router; that is a guess, and TP-Link extenders commonly ship with a 192.168.0.x setup address, which is also unconfirmed. To settle it, check the extender's admin page (LAN/DHCP settings) or its label, and the Proxmox host's own address and gateway.
- **Unconfirmed:** whether the extender, the router, the Proxmox host's link, or the client side caused the interruptions the owner saw. The server's own logs show no outage after 02:10 UTC on 2026-10-28, so this server cannot confirm any; they may sit on the path between the server and the client, which the logger cannot see (README "Outage diagnostics").
- **Still unknown:** how the Proxmox host connects to the extender (Wi-Fi or Ethernet), and why the address changed from 192.168.0.x to 192.168.1.x.

### 2026-10-25 — Pre-Move Checks (read-only)

- **From the VM:** latest local backup `rto_20261025_005138` passed its restore check and its upload passed the checksum comparison; B2 holds two backups. The virtual disk had 66 GB free of 79 GB. The VM is a QEMU/KVM guest, so it shows no SMART data or temperatures, and it has no access to Proxmox (`/etc/pve` and `qm` are absent). The first unattended nightly run had still not fired (next 07:30 UTC).
- **From the Proxmox host (reported by the owner):** VM 100 Start at boot is enabled. `/dev/nvme0n1`: SMART PASSED, critical warning 0, 27 °C, available spare 100%, 19% endurance used, 0 media and data-integrity errors. The error-log count is 5,566; the latest 16 entries are invalid command field, namespace/format or log-page errors. **Cause unconfirmed**, and not described as media failure. No settings were changed.
- **Still unchecked:** VM 100 Start/Shutdown order; VM-image backups under Datacenter → Backup; the host BIOS power-loss setting; other drives. The Ubuntu reboot test (2026-10-24) proved guest recovery only. Checklist: `docs/backup_recovery.md` section 12.

### 2026-10-25 — Documentation Reconciliation

Checked against the live system and logs, then aligned README, roadmap, architecture, this log, the recovery runbook and the deployment note.

- **Deployed and operating:** employee sign-in, purchase attribution and history, review locking with reopen-with-reason, and the paged mobile purchases list (live since 2026-10-24; walkthrough passed on iPhone and desktop). Migration 009 is applied (`rto_accounting_dev` at 009).
- **systemd:** `rto-web` starts at boot and restarts after a crash; a forced kill and a manual reboot both recovered on their own (2026-10-24). Still Tailscale-only on port 8000, plain HTTP.
- **Backups:** nightly local backups and automatic encrypted copies to Backblaze B2 are enabled. A cloud backup was downloaded and decrypted on the Windows laptop and restored in isolation (revision 009, 963 purchases, 967 transactions, 157 units, 2 documents, 44 receipt files); the latest automatic upload (`rto_20261025_005138.tar.gpg`) passed its checksum comparison. That upload itself was not downloaded or restored.
- **First unattended nightly run:** not yet. As of 2026-10-25 00:56 UTC the timer had not fired (no timer-started entry in the journal; next 07:30 UTC = 02:30 CDT). Not assumed successful; record the result after it runs.
- **Retention:** local keeps 14 days of runs plus the oldest of each of the last 8 weeks and 6 months; the cloud keeps every upload, so it holds more than the local copy after pruning.
- **Key copies (correction):** two verified copies of the private key exist (USB copy 1, hash- and decrypt-tested, and the laptop); a geographically separate recovery location is pending. The passphrase is recorded on paper; its location is deliberately not documented.
- **Known gaps:** D-0001 attachment missing and in no backup; no proactive failure alerts; no backfill of a missed upload (only the newest run is uploaded); the B2 key is Read and Write and can delete; a geographically separate key-recovery location is pending.
- **Not complete:** Belinda's office-computer onboarding; HTTPS through Tailscale Serve; November purchase capture; closing November's books in December.
- **Planned server move:** before/after checklist in `docs/backup_recovery.md` section 12. These are application and data backups, not a Proxmox-host or VM-image backup (section 13).

### 2026-10-25 — Off-Server Backup Enabled (encrypted, Backblaze B2)

- **Recovery test passed (2026-10-25):** the 2026-10-24 13:37 UTC backup was encrypted and uploaded by `deploy/rto-backup-offsite.sh` (12,967,710 bytes; stored object is PGP data). It was downloaded in the browser on the owner's Windows laptop (the browser reported an error but the file was complete: size and SHA-1 matched B2's), decrypted with the USB-copy key, and all four `SHA256SUMS` entries were OK. The decrypted folder was copied to ubuntu-dev and restored into a throwaway PostgreSQL cluster and temporary receipts folder with `rto-backup-verify.sh`: revision 009, 963 purchases, 967 transactions, 157 units, 2 documents, 44 receipt files; identical to the local original. D-0001 was reported as missing, as before. The live database and app were not touched; the temporary copy on ubuntu-dev was deleted.
- **Enabled:** `rto-backup-offsite.service` runs after each successful local backup (`OnSuccess=` in `rto-backup.service`). Starting the backup service by hand uploaded `rto_20261025_005138.tar.gpg` (12,967,711 bytes) and passed the script's SHA-1 comparison with B2. The timer is still enabled for 02:30 America/Chicago (next run Sun 2026-10-25 02:30 CDT); the first unattended run has not been observed yet.
- **Rules:** `rclone copyto` only with `--immutable`, never sync, move or delete; unique names; refuses to run if a secret GPG key is present on the server; all uploads kept, no lifecycle rule (owner's initial decision; storage will grow).
- **Earlier the same day:** Backblaze account and private bucket `rto-backups-drew`; GPG key "RTO Backup Recovery" (fingerprint `288D0C359BDE2DCA218D5F94A251C38DF361E451`) made on the laptop, private key on USB copy 1 (hash- and decrypt-tested) with the export retained on the laptop; passphrase recorded on paper; public key and `rclone` remote `b2rto` (bucket-restricted key, config mode 600) set up on ubuntu-dev.
- **Limitations (accurate as of now; the key wording was corrected the same day: two verified copies exist, USB and laptop, and a geographically separate recovery location is the pending item):** the upload key is Read and Write and can delete; only the newest run is uploaded each night, with no backfill and no email alert on failure; only one backup has been restore-tested from the cloud; D-0001 is not in any backup; pruning is undecided. Details and the follow-up checklist: `docs/backup_recovery.md` section 11.

### 2026-10-24 — Nightly Backups (local; off-server copy pending)

- **Job:** `deploy/rto-backup.sh` run by `rto-backup.service` from `rto-backup.timer` (02:30 America/Chicago, `Persistent=true`). Per run: `pg_dump -Fc`, a receipts archive, a copy of `.env` for recovery, a manifest (git commit, alembic revision, counts, packages) and checksums, in a mode-700 folder under `~/rto-backups/auto`. Credentials come from `.env` into `PG*` variables, never onto a command line or into output.
- **Consistency:** database first, receipts second, so every document row has its file; an upload during the run only adds an unreferenced file. Overlap is prevented with `flock`.
- **Verification on every run:** checksums, then restore into a throwaway PostgreSQL cluster (unix socket only) and a temporary receipts folder; the revision must match, restored row counts must lie between the counts taken before and after the dump, and every document row whose file exists live must be in the archive. The service-created run at 2026-10-24 13:37 UTC passed: revision 009, 963 purchases, 967 transactions, 157 units, 2 documents, 44 receipt files.
- **Known gap, not protected:** document D-0001 (purchase 2, uploaded 2026-09-13) points to a file on the original Windows machine that was never copied here, so no backup contains it. It is reported as a note on each run and is not counted as protected.
- **Installed:** `rto-backup.timer` is enabled and active; next run Sun 2026-10-25 02:30 CDT (07:30 UTC). The manual first-run and test backups remain in `auto/` and age out under the normal retention.
- **Tested:** retention on synthetic folders (other names untouched, idempotent); missing env file and wrong password fail with a non-zero exit, no leftover partial folder and no password in the output; a second run is refused while one is running; a corrupted dump and a missing receipt file are both caught by the verification; the script ran as a sandboxed transient user unit with the journal capturing its output.
- **Retention:** last 14 days of runs, the oldest run of each of the last 8 weeks and 6 months, and always the newest; only `rto_*` folders under `auto/`. The manual pre-deployment backups in `~/rto-backups` are not touched.
- **Not done (since done, see 2026-10-25):** an off-server copy. Nothing was configured (no rclone, no remote hosts); the backups share the machine and disk with the live data. Plan prepared in README "Off-server copy: Backblaze B2 setup": encrypted with a GPG public key on the server and the private key held off it, a bucket key without delete access, and a restore drill. Nothing bought or installed; waiting for the owner's account, key ID and approval to install rclone.

### 2026-10-24 — Employee Access Deployed and Verified

- **Deployed:** `feature/employee-access` was fast-forwarded into `main` and the app restarted. Migration 009 is applied to `rto_accounting_dev`. Before it, the database and `storage/receipts` were backed up and the backups verified (the dump was restored into a scratch cluster and its revision and row counts matched live; the archive's file count matched the folder). Existing business records were unchanged: 962 purchases, 157 units, 966 transactions before and after.
- **Accounts:** the real admin and employee (Belinda) accounts were created through hidden password prompts and both passed browser checks on the live app. No test accounts or data were copied.
- **Operational:** purchase permissions, entered-by / reviewed-by attribution, correction history, review locking, and reopen with a reason all worked in the live walkthrough. The iPhone walkthrough passed for the mobile menu and 50-row pagination.
- **Live test entry:** PO-3788 was created by Belinda's sign-in check and corrected by the admin to $0 with "VOID - TEST"; its receipt and history are kept. The app has no void feature; this was the existing reopen/edit path.
- **systemd:** the app is managed by `rto-web` (see the entry above). A forced `kill -9` was followed by an automatic restart in about 6 seconds; after a manual reboot the service started on its own with one listener on `100.123.116.111:8000`, login 200, anonymous routes redirecting to `/login`, database at 009.
- **Network:** unchanged. Tailscale-only on port 8000, plain HTTP.
- **Pending:** Belinda's office-computer onboarding; HTTPS through Tailscale Serve (then `SESSION_COOKIE_SECURE=true` and a new `ALLOWED_ORIGINS`); scheduled backups and an off-server copy (scheduled local backups were added later the same day; see the next entry).
- **Immediate business milestones, not yet done:** November purchase capture, then closing November's books in December.

### 2026-10-24 — systemd Service for the Live App

- `deploy/rto-web.service` runs uvicorn as `drew` from the existing checkout and `.venv`, bound to `100.123.116.111:8000`, `Restart=always` (5 s), no start limit. It starts after `tailscaled` and `postgresql`, and an `ExecStartPre` waits up to 2 minutes for the Tailscale address before binding.
- Install, verification (including a kill -9 restart test and a reboot) and rollback to tmux are in README "Running as a service". The tmux app must be stopped before the service starts.
- Installed and enabled 2026-10-24; the tmux `web` window was stopped first. Verified afterwards: one listener on 100.123.116.111:8000 (the service's uvicorn, parent pid 1, in `rto-web.service`'s cgroup), login page 200, anonymous requests redirected to `/login`, export and docs closed, record counts unchanged. Then a forced `kill -9` was followed by an automatic restart about 6 s later, and a reboot brought the service up by itself (started 5 s after boot, no restarts, one listener, login 200, database at 009 with counts intact). Belinda's office-computer setup waits until she is available.
- PO-3788 (test entry) was corrected to $0 as "VOID - TEST" with its receipt and history kept.

### 2026-10-24 — Purchases List Paging and Mobile Menu Startup (deployed 2026-10-24)

Prompted by an iPhone Safari demo where pages kept loading and the menu sometimes needed two taps. Not reproduced without the phone; the code-level cause found was structural.

- **Cause found:** `/purchases/` sent all 962 rows (about 1 MB, 0.5 s on the server) and the Menu button's script sat at the very end of the page, so the button was visible but did nothing until the whole page had loaded.
- **Mobile menu:** the menu script now sits right after the sidebar in `base.html`, so it is wired before any page content. The `/review/count` fetch stays at the end (it is optional).
- **Paging:** `/purchases/` shows 50 per page, newest first, with Previous/Next and "Page N of M · X purchases". The vendor, purchaser, stock #, category, review status and date filters carry across pages. Out-of-range pages are clamped. Export is unchanged and still includes every purchase.
- **Not changed:** the menu height (`100vh`); the suspected Safari toolbar overlap has not been reproduced.
- **Verified:** `tests/test_purchase_pagination.py` (7 tests); suite 288 passed, 1 skipped. On the isolated test app with the restored dev data, both test accounts get 50 rows and about 55 KB for page 1, and 12 rows on page 20.

### 2026-10-23 — Employee Sign-In and Purchase Permissions (built on `feature/employee-access`; deployed 2026-10-24)

**Goal:** Let Belinda (employee) sign in individually, enter purchases, attach receipts and correct pending purchases, while review and everything else stays administrator-only. Record who entered and who reviewed each purchase, separate from who made it. Enforce on the server.

#### What was built
- [x] Stage 0: test isolation fixed with SQLAlchemy's pysqlite SAVEPOINT recipe (`tests/conftest.py`). The suite is green in random order; the `pytest-randomly` workaround below is no longer needed.
- [x] Stage 1: migration 009 (additive, no backfill): `users`, `purchases.entered_by_user_id` / `reviewed_by_user_id` / `reviewed_at`, `purchase_events`. User CLI `python -m app.scripts.users` (create, reset-password, disable, enable, set-role, unlock, list). Passwords are argon2-hashed, at least 12 characters, prompted or generated, never passed as arguments.
- [x] Stage 2: `app/auth.py` (`require_user`, `require_admin`), `app/csrf.py` (Origin/Referer check on every POST), `app/routes/auth.py` (login, logout, change password). Signed session cookie, absolute 12-hour limit, re-checked against the database on every request; `/docs` and `/openapi.json` are off. Five wrong passwords lock an account for 15 minutes.
- [x] Stage 3: employees can create, list, search and edit **pending** purchases and attach receipts; they can download receipts linked to purchases and nothing else. Mark reviewed and reopen are admin-only (`POST /purchases/{id}/reviewed`, `/reopen` with a required reason; the old toggle is gone). A reviewed purchase is locked for everyone until reopened. Vehicle purchases keep their unit on edit, and category changes that cross the vehicle line (or car/golf cart) are rejected, so an edit cannot overwrite another unit's acquisition cost. The `entered_by` form field is gone and an edit no longer erases it. Receipts are stored under random names.
- [x] Stage 4: `purchase_events` history (created, edited with old → new, receipt added, reviewed, reopened) shown on the purchase page.

#### Fixes after independent review
- Purchase creation with a receipt crashed on PostgreSQL: the `users.role` and `purchase_events.action` models declared native enums over varchar columns. Now `native_enum=False`. Reproduced on an isolated PostgreSQL cluster (`type "purchaseeventaction" does not exist`), fixed, and covered by `tests/test_model_columns.py` plus the opt-in `tests/test_postgres_receipt.py`.
- 30-minute idle timeout added (`SESSION_IDLE_MINUTES`, session `seen_at`), inside the 12-hour absolute limit; tested at 29 and 31 minutes and for sliding activity.
- The app refuses to start with an empty `ALLOWED_ORIGINS`.
- Wrong "current password" guesses on the change-password page count toward the same lockout as sign-in.
- Receipt history records the stored, sanitized filename.
- Rehearsal for deployment must include creating a purchase with a receipt on PostgreSQL.

#### Unit cost provenance (added after review)
- Review found that editing any purchase linked to an existing unit overwrote the unit's acquisition cost (a $5,001 unit became $300 when the only linked purchase, for $300, was saved). Fix: `purchases.created_unit` (in migration 009, default false, no backfill) is true only for the purchase that created the unit; only that purchase syncs a cost correction. Others leave the cost alone and are flagged "Unit cost not changed" in the review queue (new entries only; historical rows are not flagged). Tested with the $5,001 → $300 scenario, including when it is the only linked purchase, and with a second purchase on a unit the first created.
- Historical purchases have `created_unit = false`, so editing them never changes a unit's cost; the owner corrects those on the unit if needed.

#### Decisions
- Reviewed means reviewed as it stands: no edits (including a late receipt) without an admin reopening with a reason. Reopen clears the reviewer; the event keeps who and when.
- Historical purchases keep NULL attribution and show "(typed, not verified)" / "Reviewed — reviewer not recorded". Nothing is backfilled or guessed.
- Argon2 and the lockout were kept as planned although two users would be fine with less.
- `tests/conftest.py`: `client` is now signed in as an administrator through the real `POST /login`; `anon_client` and `employee_client` are added. Auth is never bypassed in tests. Tests also write receipts to a temporary folder (earlier runs left test folders under `storage/receipts/purchase/`; they were not touched).

#### Validation
- 281 tests pass (plus 1 opt-in PostgreSQL test), in random order, repeatedly. Deliberate breakages (an admin router opened to employees, the pending-only edit guard, the other-unit guard) were each caught.
- Migration 009 rehearsed on a throwaway PostgreSQL cluster restored from the pre-rollout backup: 007 → 008 → 009, downgrade to 008, upgrade again. The 962 purchases were byte-identical (checksum) and every attribution column was NULL. The app was then run against that copy and exercised end to end (sign-in, forced password change, Belinda's 403s, create/edit/review/reopen, history). `rto_accounting_dev` was not touched.

#### Deployment plan (carried out 2026-10-24; see that day's "Employee Access Deployed" entry)
Back up the database and `storage/receipts`; add `SESSION_SECRET`, `ALLOWED_ORIGINS` (and `SESSION_COOKIE_SECURE` if HTTPS) to `.env`; `pip install -r requirements.txt`; `alembic upgrade head`; create the admin and Belinda with `users create ... --temporary`; restart `rto:web`. Rollback: check out the previous commit (the old code runs against the new schema); a downgrade destroys attribution, so restore from backup instead. HTTPS through Tailscale Serve was a separate decision and is still pending; running under systemd was done afterwards (2026-10-24).

### 2026-10-23 — General Expenses and Payment Source

**Goal:** Let staff record general operating spending (not a vehicle, not parts for a unit), say who or what paid, tag it car / golf cart / shared, and mark uncertain ones for review. Ready for November entry. Historical records untouched.

#### Findings that shaped the design
- No existing workflow covered it. Transactions → Log Transaction accepts `overhead` but has no payment source, no `shared` line, no receipt upload, and its entries never reach the Review Queue (the queue lists only unit-linked transactions). The database held zero overhead transactions.
- Enums are stored as plain strings with no check constraint, so new enum values need no migration.

#### New files
- [x] `alembic/versions/008_transaction_payment_source.py` — adds nullable `transactions.payment_source` varchar(100). No backfill.
- [x] `tests/test_general_expense.py` — 32 tests.

#### Modified files
- [x] `app/models/enums.py` — 4 `general_expense_*` purchase categories; `BusinessLine.shared` and `.unallocated`; `ASSET_BUSINESS_LINES` (car, golf_cart).
- [x] `app/models/transaction.py` — `payment_source`.
- [x] `app/services/purchase_service.py` — category→line mapping; `payment_source` parameter on `record_purchase`; `payment_source_suggestions()`; `is_payment_source_unknown()`.
- [x] `app/routes/purchases.py`, `templates/purchases/form.html`, `list.html` — required Payment Source field with suggestions; list column; export column; edit never erases an existing value.
- [x] `app/routes/review.py` — new flags (uncertain classification, payment source missing or unknown, missing receipt). Shared is not flagged. Imported purchases are not flagged for payment source or receipt.
- [x] `app/routes/transactions.py`, `templates/transactions/form.html` — payment source field and export column.
- [x] `app/routes/units.py`, `sales.py`, `repair_jobs.py` — dropdowns use `ASSET_BUSINESS_LINES`, so units, sales, and repair jobs cannot be `shared` or `unallocated`.
- [x] `tests/test_purchase_workflow.py`, `tests/test_review_queue.py` — existing purchase posts now send `payment_source`; one "clean entry" test marks a receipt attached.

#### Key decisions
- **"Not sure" is `unallocated`, separate from `shared`.** It stays out of both lines until someone recodes it, and the review queue flags it.
- **Payment source is free text with suggestions** taken from earlier entries, plus a permanent "Unknown - needs review" option. Required by the form, not by the schema or `record_purchase`, so the historical importer can leave it blank rather than guess.
- **No unit is ever created for a general expense.** Spending stays visible in the Purchases ledger, transactions, exports, and review queue. It is not counted in dashboard inventory investment (which sums `Unit.acquisition_cost`).
- Shared expenses are not split automatically and are not a review warning (revised 2026-10-23): `shared` is a valid classification, kept separate in reporting, and can be marked reviewed while staying shared. Marking reviewed is separate from resolving warnings. Applied to the temporary test app only; dev on port 8000 and `rto_accounting_dev` are unchanged.

#### Validation
- 184 tests pass in fixed order (152 existing + 32 new). Four deliberate breakages (historical guard, required check, asset dropdowns, unsure mapping) were each caught by the new tests.
- Migration 008 tested on a throwaway PostgreSQL cluster: upgrade from 007 with legacy rows (payment source stays NULL), ORM round-trip of all four categories and both new business lines, downgrade, re-upgrade. `rto_accounting_dev` was not touched.

#### Known issue (pre-existing)
- (Fixed on `feature/employee-access`, Stage 0.) `pytest-randomly` shuffled test order, and per-test rollback did not hold on SQLite because pysqlite's SAVEPOINTs need `isolation_level=None` plus an explicit `BEGIN`; random order failed 1–6 tests per run. Until that branch is merged, run `pytest -p no:randomly`. `tests/test_review_queue.py` points to `memory/test_isolation_bug.md`, which is not in the repository.


### 2026-10-23 — Historical Inventory Reconciliation: Findings (investigation only, paused)

No code or data was changed. All queries ran read-only against `rto_accounting_dev`.

#### Confirmed findings
- The historical importer (`app/scripts/import_historical_purchases.py`) takes the form's category as is. Vehicle categories (`auction_car_rto`, `auction_car_flip`, `auction_golf_cart_flip`) always create a unit when stock number and VIN match no `unit_id` or `vin_serial`. Historical tags never match, so every vehicle-category row created a unit (154 rows, 154 units).
- `Unit` has no stock-number column. The tag exists only on `purchases.stock_number`.
- The importer links parts rows to units through an in-memory map (`stock_to_unit`). A repeated stock number overwrites the earlier entry, so parts link to the vehicle row with the highest `source_row`. Only a warning is logged.
- `source_reference` is `historical-import:<source_row>`. The updated source file `purchase-orders-updated-2026-10-23.csv` (raw Google Form export, no `source_row` column) lines up with all 959 imported purchases at position = `source_row` (header = row 1) on date, amount, stock number and notes. Vendors differ only by spelling or abbreviation.
- Form category for refs 865, 902 and 934 was an `AUCTION` category in the source, so the importer was faithful.
- The review queue flags "Vehicle purchase has no linked unit" but nothing flags a unit created from an unverified stock tag.
- Dashboard inventory investment sums `Unit.acquisition_cost`, so suspect units inflate it.

#### Affected records (dev database)
- U-0617 (golf cart, $69): purchase 2979 (ref 902, "Car ramps", stock "Shop") plus 15 car-line "Shop" parts purchases ($972.92).
- U-0615: purchase 2977 (ref 865, $647.57, stock 169025, "Ac compressor. Hoses supplies"). U-0620: purchase 2982 (ref 934, $554.31, stock 169025, "Abs bearing sensor brake fluid") plus parts purchases 3597, 3618, 3786.
- Neither unit has VIN, year, make or model, repair jobs, sales, leases or non-purchase transactions.
- Same pattern elsewhere: "Misc" (62 rows on 2 units, U-0580 and U-0582), "F36140", "Misc. Kevin", and 20 numeric stock numbers with two or three vehicle rows each. Not yet reviewed.
- Frazer vehicle master export (`FRZDATA1.CSV`): no Stock # = 169025. Last 6 VIN and full VIN ending 169025 both match one 2015 Chevrolet Trax (Frazer stock 10064, purchased 04/03/26, original cost $5,990). The forms also use the tag 69025 for a 2015 Chevy Trax (U-0592, IAA, $1,754, 4/17/2026).

#### Unresolved questions
- Are U-0592 and the Frazer 10064 Trax the same vehicle? The dates and costs differ.
- Are purchases 2977 and 2982 parts for that Trax filed under the vehicle category? Notes suggest so, but the source cannot confirm it.
- Is "Car ramps" (2979) a shop expense? Which category should it have?
- Are tags like 169025 and 69025 VIN suffixes in general? Not checked beyond this tag.
- What are the other duplicate-stock groups?

#### Proposed (not built)
- Importer prevention: hold rows with placeholder tags ("Shop", "Misc*") or conflicting stock matches for review. Import them as unit-less pending purchases so spending stays visible. Rerun-safe via `source_reference`.
- Correction for units 615, 617 and 620 only after the owner confirms the vehicle questions above.


### 2026-03-15 — Balance Due and Remaining Months on List Views

**Goal:** Show outstanding balance and remaining payment months on the Sales and Lease list views so the owner can assess portfolio health without opening individual records.

#### New files
- [x] `tests/test_balance_and_months.py` — 15 tests: sale balance (no payments, partial, full, total_contract override, map), remaining months (monthly, bi-weekly, weekly, zero, None), build_months_map, route smoke tests, cancelled dash display

#### Modified files
- [x] `app/services/sale_service.py` — added `calculate_sale_balance()` and `build_sale_balance_map()`; added `from sqlalchemy import func` import
- [x] `app/services/lease_service.py` — added `calculate_remaining_months()` and `build_months_map()`; added `import math`, `from typing import Optional`
- [x] `app/routes/sales.py` — imports `build_sale_balance_map`; passes `balances` map to list template
- [x] `app/routes/lease_accounts.py` — imports `build_months_map`; pre-computes `balance_map` then passes both `balances` and `months` to list template
- [x] `app/templates/sales/list.html` — replaced "Down Payment" column with "Balance Due"; cancelled sales show dash
- [x] `app/templates/lease_accounts/list.html` — renamed "Balance" → "Balance Due" + status check; added "Remaining" column; colspan fixed to 10

#### Key decisions
| Decision | Reason |
|---|---|
| `calculate_remaining_months` uses `remaining / scheduled_payment_amount` | LeaseAccount has no `term_months` field. This is the only truthful derivation available. It is an approximation (assumes on-schedule payments). |
| `build_months_map` accepts a pre-computed `balance_map` | Avoids a second round of DB queries; reuses the same balances already computed for the "Balance Due" column |
| Cancelled records show "—" not "$0.00" | A cancelled record's balance is meaningless — showing $0.00 or the full financed amount would mislead the owner |
| Sales list: replaced "Down Payment" with "Balance Due" | Down payment is already visible on the detail/edit form. Balance Due is more operationally useful on the list view. Column count stays at 9. |
| `calculate_sale_balance()` mirrors inline logic in `edit_sale_form` | Consistent formula: `total_contract_amount ?? (sale_amount + fees)` minus `SUM(payments)` |
| No changes to `calculate_remaining_balance()` or `invoice_service` | Not touching existing functions; no circular import risk |

**Assumption on remaining months:** The `LeaseAccount` model has no `term_months` or `end_date` field. Remaining months is derived from `remaining_balance / scheduled_payment_amount`, adjusted for frequency. This will drift slightly for irregular payers. If the business wants calendar-accurate remaining months, adding a `term_months` column would enable it exactly.

**Result:** 61 tests pass. Both list views now show live Balance Due. Lease list shows Remaining Months. Cancelled records display dashes. Dashboard delinquent balance metric is unaffected (uses `build_balance_map` directly).

---

### 2026-03-15 — Duplicate Sale Guard

**Goal:** Prevent a unit from being linked to more than one active sale. Exact scenario: U-0004 was already linked to both S-0001 and S-0002 in seed data — this guard prevents it from recurring.

#### New files
- [x] `tests/test_sale_duplicate_guard.py` — 7 tests: blocked duplicate (pending), blocked duplicate (complete), allowed after cancel, allowed clean unit, edit blocked on unit switch, edit allowed keeping same unit, edit allowed switching to unit with only cancelled sale

#### Modified files
- [x] `app/routes/sales.py` — added `_TERMINAL_SALE_STATUSES` set and `_active_sale_for_unit()` helper; guard added to `create_sale` (before record created) and `update_sale` (before fields updated, only when unit is changing)
- [x] `app/templates/sales/form.html` — added `?error=` banner (same pattern as lease form)

#### Key decisions
| Decision | Reason |
|---|---|
| Terminal = `cancelled` only | `SaleStatus` has three values: `pending`, `complete`, `cancelled`. "returned" does not exist in this model — only `cancelled` is terminal |
| Edit guard fires only on unit change | If the unit isn't changing, no new conflict can be introduced by the edit |
| Error message includes conflicting sale ID | Owner needs the sale ID to investigate and resolve before proceeding |
| No schema change | Existing `status` column on `sales` is sufficient for the guard |
| Existing seed data not altered | U-0004 / S-0001 / S-0002 left as-is; guard only prevents future occurrences |

**Result:** 46 tests pass. Units with only cancelled sales are freely available. Active (pending or complete) units are protected.

---

### 2026-03-14 — Lease Auto-Calculated Financed Balance

**Goal:** Remove manual `financed_balance` entry from the lease create form. Derive it server-side as `original_agreed_amount − down_payment`. Add live JS display and input validation.

#### New files
- [x] `tests/test_lease_financed_balance.py` — 6 tests: derived value stored correctly, submitted value ignored, zero down payment, down > agreed error, missing agreed error, zero agreed error

#### Modified files
- [x] `app/routes/lease_accounts.py` — `POST /new`: removed `financed_balance` Form param; added validation (agreed > 0, down ≤ agreed); derives `financed = agreed - dp` server-side
- [x] `app/templates/lease_accounts/form.html` — new form: replaced editable input with read-only calculated display; added live JS (inline, no dependencies); added `?error=` display at top; edit form: hidden input passes stored value through

#### Key decisions
| Decision | Reason |
|---|---|
| Server derives financed_balance on create only | Edit route left unchanged — allows manual correction of existing records if needed |
| JS updates display on input, shows red text if down > agreed | Gives immediate visual feedback before form submission |
| Hidden input on edit form | `update_lease` route still accepts `financed_balance` Form param; hidden input passes stored value through without exposing an editable field |

**Result:** New leases no longer require manual financed balance entry. Value is always `agreed − down`, validated before save.

---

### 2026-03-14 — Dashboard Cash and Control Metrics

**Goal:** Replace count-based stat cards with money and control metrics visible at a glance for the owner.

#### New files
- [x] `app/services/dashboard_service.py` — three aggregation functions: `cash_collected_this_month()`, `delinquent_balance_total()`, `inventory_investment()`
- [x] `tests/test_dashboard_metrics.py` — 13 tests covering all three service functions plus a dashboard route smoke test

#### Modified files
- [x] `app/main.py` — dashboard route updated: imports dashboard_service, computes `metrics` dict, updates exception count to include `in_review`, updates exceptions panel query to match
- [x] `app/templates/index.html` — stats-grid replaced with four money/control metric cards; exceptions panel gains Status column; old count widgets removed
- [x] `app/static/css/style.css` — added `.stat-value.money`, `.stat-value.warning`, `.stat-meta` classes

#### Key decisions
| Decision | Reason |
|---|---|
| New `dashboard_service.py` rather than inline queries | Keeps route thin; service functions are independently testable |
| `delinquent_balance_total` filters `status = active` | Prevents paid_off/cancelled leases with stale delinquency_status from inflating the figure |
| Reuse `build_balance_map()` for delinquent total | Keeps balance calculation consistent with the rest of the app; avoids a second code path |
| Exception count changed from `open` only to `open + in_review` | In_review exceptions still require attention; count should reflect total workload |
| Dashboard exceptions panel updated to match (open + in_review) | Prevents mismatch between metric card count and visible panel rows |
| `acquisition_cost = NULL` units excluded from inventory investment | SQL SUM ignores NULLs; noted in service docstring as a known understatement risk |

**Result:** All 33 tests pass. Dashboard now shows Cash Collected, Delinquent Balance, Inventory Investment, and Active Exceptions.

---

### 2026-03-14 — Vendor UI

**Goal:** Expose the existing vendors table and ORM model through a complete CRUD interface, consistent with the customers module pattern.

#### New files
- [x] `app/routes/vendors.py` — `GET /vendors/` (list + search), `GET/POST /vendors/new` (add), `GET/POST /vendors/{id}/edit` (edit), `GET /vendors/export` (Excel)
- [x] `app/templates/vendors/list.html` — list view with name search, table, and export/add actions
- [x] `app/templates/vendors/form.html` — add/edit form with name, phone, email, address, notes
- [x] `tests/test_vendor_create.py` — 4 tests: create + persist, list 200, new form 200, missing edit redirects

#### Modified files
- [x] `app/main.py` — vendors router imported and registered at `/vendors`
- [x] `app/templates/base.html` — Vendors link added under People section of sidebar

#### Key decisions
| Decision | Reason |
|---|---|
| No status field | Vendor model has no status column; no enum or filter added |
| Human-readable ID: `V-{id:04d}` | Consistent with all other entity ID patterns |
| Placed under People in sidebar | Vendors and Customers are both contact/relationship records |
| No service layer needed | No business logic beyond CRUD; routes call db directly, same as customers |

**Result:** All 20 tests pass. Vendors can be listed, added, edited, and exported to Excel.

---

### 2026-03-12 — Invoice / Receipt Generator

**Goal:** Auto-generate a persistent Invoice record for every revenue event, with a printable HTML document and a browsable invoice list.

#### New files
- [x] `app/models/enums.py` — `InvoiceType` (sale, repair, rto_payment) and `InvoiceStatus` (open, paid) added
- [x] `app/models/invoice.py` — `Invoice` and `InvoiceItem` ORM models; `invoice_number` set post-flush (`INV-00001`); relationships to customer, sale, repair_job, lease_account, payment, items
- [x] `app/models/__init__.py` — Invoice, InvoiceItem imports added
- [x] `alembic/versions/004_add_invoices.py` — Migration 004: creates `invoices` and `invoice_items` tables with all FKs, indexes, and server_defaults
- [x] `app/services/invoice_service.py` — Five public functions: `create_invoice_from_sale()`, `create_invoice_from_repair()`, `create_invoice_from_rto_payment()`, `create_simple_receipt()`, `generate_invoice_document()`; private helpers: `_build_invoice()`, `_add_item()`, `_unit_description()`, `_compute_remaining_balance()`, `_load_invoice_context()`; `load_invoice_for_display()` utility for route handlers
- [x] `app/routes/invoices.py` — `GET /invoices/` (list with type/status filter); `GET /invoices/{id}/print` (display invoice)
- [x] `app/templates/invoices/list.html` — filterable list view extending base.html
- [x] `app/templates/invoices/invoice.html` — standalone printable invoice; shows line items, payment history, and balance; adapts heading/label text to invoice type

#### Modified files
- [x] `app/models/customer.py`, `sale.py`, `repair_job.py`, `lease_account.py`, `payment.py` — `invoices`/`invoice` relationship added (one line each)
- [x] `app/services/sale_service.py` — `finalize_new_sale()` calls `create_invoice_from_sale()` after payment and unit update
- [x] `app/services/repair_service.py` — `close_repair_job()` calls `create_invoice_from_repair()` after transaction flush
- [x] `app/services/lease_service.py` — `record_rto_payment()` calls `create_invoice_from_rto_payment()` after transaction flush
- [x] `app/main.py` — invoices router imported and registered at `/invoices`
- [x] `app/templates/base.html` — "Invoices" link added to Finance section of sidebar
- [x] `app/static/css/style.css` — `.badge-paid` and `.badge-open` aliases added

#### Key decisions
| Decision | Reason |
|---|---|
| `_compute_remaining_balance()` inlined in invoice_service | Avoids circular import: `lease_service` imports `invoice_service`, so invoice_service cannot import lease_service |
| Invoice total = payment amount for RTO receipts (not lease total) | Receipt model: each payment event gets its own receipt showing amount collected and remaining lease balance |
| Existing `sales/receipt.html` and `repair_jobs/invoice.html` kept as-is | New invoice system is additive; standalone receipts still accessible from their respective views |
| `storage/invoices/` for saved HTML files | Consistent with `storage/receipts/` pattern; `generate_invoice_document()` available for CLI or background use |

**Result:** All 16 tests pass. Invoices auto-created on every sale, repair close, and RTO payment.

---

### 2026-03-12 — Transactional pytest Architecture

**Goal:** Eliminate cross-test state contamination and hidden ordering dependencies in the pytest suite.

#### What changed

- [x] `tests/conftest.py` — Complete rewrite. New fixture hierarchy:
  - `engine` (session-scoped) — single SQLite in-memory engine with `StaticPool`; schema created once via `Base.metadata.create_all()`; dropped at session end
  - `db_connection` (per-test) — opens a connection, begins an outer `BEGIN` transaction; rolls back and closes after each test regardless of commits inside the test
  - `db` (per-test) — `sessionmaker(bind=db_connection, join_transaction_mode="create_savepoint")`; sessions use SAVEPOINTs so that `db.commit()` inside services only releases the savepoint, not the outer transaction
  - `client` (per-test) — `FastAPI TestClient` with `get_db` overridden to yield sessions from the same `db_connection`; both `client` and `db` share one connection so route-committed data is visible to test verification queries
- [x] `tests/test_customer_create.py` — Removed local `http_db` and `client` fixtures; test now uses `client` and `db` from conftest; `StaticPool` isolation is no longer needed since the shared connection handles it
- [x] `requirements-dev.txt` — Added `pytest-randomly`; forces random test order on every run to surface hidden state dependencies early

#### Result

- All 16 tests pass with randomized execution order
- No SAWarning about deassociated transactions
- No per-test schema creation overhead
- `pytest-randomly` active (`Using --randomly-seed=...` shown in output)

#### Key decisions

| Decision | Reason |
|---|---|
| `join_transaction_mode="create_savepoint"` | Prevents route `db.commit()` from committing the outer test transaction; supported natively in SQLAlchemy 2.0 |
| `StaticPool` on session-scoped engine | SQLite `:memory:` databases are per-connection; StaticPool ensures all `engine.connect()` calls return the same physical connection and therefore the same database |
| `db_connection` as a separate fixture | Provides a clean rollback point that both `db` and `client` fixtures can depend on; pytest resolves function-scoped fixtures once per test, guaranteeing both share the same connection |
| `pytest-randomly` | Randomizes ordering to catch tests that silently rely on preceding test state |

---

### 2026-03-12 — Nullable Human-Readable ID Alignment

**Goal:** Bring ORM model definitions into alignment with migration 003 so that tests using SQLite (`create_all`) behave consistently with the PostgreSQL schema.

- [x] `alembic/versions/003_nullable_human_readable_ids.py` — migration added; removes `NOT NULL` from all human-readable ID columns across 10 tables
- [x] `app/models/unit.py` — `unit_id` changed to `nullable=True`
- [x] `app/models/repair_job.py` — `job_id` changed to `nullable=True`
- [x] `app/models/sale.py` — `sale_id` changed to `nullable=True`
- [x] `app/models/lease_account.py` — `lease_id` changed to `nullable=True`
- [x] `app/models/payment.py` — `payment_id` changed to `nullable=True`
- [x] `app/models/transaction.py` — `transaction_id` changed to `nullable=True`
- [x] `app/models/document.py` — `document_id` changed to `nullable=True`
- [x] `app/models/exception_record.py` — `exception_id` changed to `nullable=True`
- [x] `app/models/vendor.py` — `vendor_id` changed to `nullable=True`
- [x] `app/services/lease_service.py` — `record_rto_payment()` updated to use enum members (`TransactionType.collection`, `BusinessLine.car`, `RevenueStream.car_rto_lease`) instead of plain strings; fixes test assertion on `.value`
- [x] `tests/test_lease_balance.py` — `make_payment` helper updated to use flush-then-set-id pattern (consistent with service layer); eliminates duplicate `payment_id` collision when same amount is used multiple times on the same lease
- [x] `docs/data_model.md` — added Design Note explaining nullable human-readable IDs and the flush-then-set lifecycle
- [x] `docs/business_rules.md` — added Section 0 documenting the human-readable ID lifecycle rule
- [x] `docs/progress.md` — this entry

Root Cause:
SQLite test schema was generated from ORM models using create_all,
while production schema was managed by Alembic migrations.
Human-readable ID columns were nullable in migration 003 but still
non-nullable in ORM models, causing schema drift between environments.


**Result:** All 16 pytest tests pass. ORM models and DB migrations are now consistent.

---

### 2026-03-09 — Revenue Capture: Auto-Records, Receipts, and Close-Job Workflow

**Goal:** Make the system the source of truth for all completed revenue events without becoming a POS system.

#### Services
- [x] `app/services/sale_service.py` — `finalize_new_sale()`: atomically creates sale transaction + payment on new sale save; auto-sets golf cart sales to complete with full-amount payment; updates unit status.
- [x] `app/services/repair_service.py` — `close_repair_job()`: closes job and auto-creates repair_revenue transaction for customer_repair jobs. `record_repair_payment()`: records payment event for a closed repair job.

#### Routes
- [x] `app/routes/sales.py` — calls `finalize_new_sale()` on create; adds `GET /sales/{id}/receipt`; adds `POST /sales/{id}/complete` with payment-or-lease enforcement; passes payment summary to edit view.
- [x] `app/routes/repair_jobs.py` — adds `GET/POST /repair-jobs/{id}/close`; adds `GET/POST /repair-jobs/{id}/record-payment`; adds `GET /repair-jobs/{id}/invoice`; passes payment summary to edit view.

#### Templates (modified)
- [x] `app/templates/sales/form.html` — adds "Payment Method" field on new sale; shows payment history and "Mark Complete" button on edit; shows "Print Receipt" link.
- [x] `app/templates/repair_jobs/form.html` — shows "Close Job", "Record Payment", and "Print Invoice" action buttons based on job status.

#### Templates (new)
- [x] `app/templates/sales/receipt.html` — printable sale receipt (no sidebar); customer, unit, amounts, payments, balance.
- [x] `app/templates/repair_jobs/invoice.html` — printable repair invoice; charges, payments, balance due; "Record Payment" button.
- [x] `app/templates/repair_jobs/close_job.html` — focused close-job form; confirms billing amounts before closing.
- [x] `app/templates/repair_jobs/record_payment.html` — 4-field payment form for repair jobs (mirrors lease record_payment).

#### Enums
- [x] `app/models/enums.py` — added `customer_support_repair` to `RepairJobType` (no migration needed; column is String in DB).

#### Docs
- [x] `docs/business_rules.md` — updated Sale Rules (auto-creation, golf cart full-payment, completion enforcement); updated Repair Job Rules (auto-revenue-transaction on close).
- [x] `docs/system_workflows.md` — updated workflows 3, 4, 7, 9 to reflect auto-creation and new shortcut paths.
- [x] `docs/progress.md` — this entry.

#### Key decisions
| Decision | Reason |
|---|---|
| Golf cart sales always complete + full payment at save time | Business rule: always paid in full at counter |
| Revenue transaction created at close time, not at billing entry | Prevents phantom revenue; close is the commit point |
| Repair payment recorded separately from close (no auto-payment on close) | Cash may be collected later; don't assume it |
| Receipts are printable HTML, no PDF library | Browser print-to-PDF covers the use case; no new dependencies |
| Parts sales handled via customer_repair job type | No SKU catalog needed; job notes serve as description |

---

### 2026-03-08 — Lease Balance Refactor

**Removed `outstanding_balance` as mutable stored state.** Remaining balance is now computed at runtime.

- [x] `app/services/lease_service.py` — `calculate_remaining_balance(lease, db)` and `build_balance_map(leases, db)`
- [x] `app/services/__init__.py` — package marker
- [x] `app/models/lease_account.py` — removed `outstanding_balance` Column; replaced with comment pointing to service
- [x] `app/routes/lease_accounts.py` — removed `outstanding_balance` form params from create and update; import and use service in list, edit, and export handlers
- [x] `app/templates/lease_accounts/list.html` — balance column reads from `balances` dict passed by route
- [x] `app/templates/lease_accounts/form.html` — replaced editable balance input with read-only computed display (edit view only)
- [x] `app/templates/index.html` — dashboard delinquent panel reads from `delinquent_balances` dict
- [x] `app/main.py` — computes and passes `delinquent_balances` to dashboard template
- [x] `scripts/seed.py` — removed `outstanding_balance` kwarg from LeaseAccount constructor
- [x] `alembic/versions/002_deprecate_outstanding_balance.py` — renames column to `outstanding_balance_deprecated`
- [x] `tests/__init__.py`, `tests/conftest.py` — SQLite in-memory test fixture
- [x] `tests/test_lease_balance.py` — 8 test scenarios (no payments, single, multiple, partial, adjustment, null financed_balance, multi-lease map, isolation)
- [x] `requirements-dev.txt` — pytest
- [x] `docs/data_model.md`, `docs/business_rules.md`, `docs/system_workflows.md`, `docs/roadmap.md` — updated to reflect computed balance

---

### 2026-03-08 — MVP Scaffold

**Initial scaffold built.** All core modules created from scratch.

#### Infrastructure
- [x] `requirements.txt` — FastAPI, SQLAlchemy, Alembic, psycopg2, Jinja2, openpyxl, python-multipart
- [x] `.env.example` — DATABASE_URL template
- [x] `alembic.ini` — Alembic configuration
- [x] `app/config.py` — DATABASE_URL and STORAGE_DIR from environment
- [x] `app/database.py` — SQLAlchemy engine, session, DeclarativeBase, `get_db` dependency
- [x] `app/main.py` — FastAPI app, router registration, `create_all`, dashboard route
- [x] `storage/receipts/` — local document storage directory

#### Data Models (`app/models/`)
- [x] `enums.py` — All enums: BusinessLine, UnitType, UnitStatus, TransactionType, RevenueStream, ExceptionType, and all others
- [x] `customer.py` — Customer table with all fields and relationships
- [x] `vendor.py` — Vendor table
- [x] `unit.py` — Unit table with status enum, business line, all inventory fields
- [x] `repair_job.py` — Repair job table (internal recon, customer repair, customer support repair)
- [x] `sale.py` — Sale table with amounts, status, business line
- [x] `lease_account.py` — Lease/RTO table with balance, delinquency, payment schedule
- [x] `payment.py` — Payment events table, linked to sale/lease/repair job
- [x] `transaction.py` — Financial event log with all classification fields
- [x] `document.py` — Receipt/document metadata table
- [x] `exception_record.py` — Exception queue table with audit history

#### Routes (`app/routes/`)
- [x] `units.py` — List (with filter), add, edit, Excel export
- [x] `customers.py` — List (with filter), add, edit, Excel export
- [x] `repair_jobs.py` — List (with filter), add, edit, Excel export
- [x] `sales.py` — List (with filter), add, edit, Excel export
- [x] `lease_accounts.py` — List (with filter), add, edit, Excel export
- [x] `payments.py` — List (with filter), add, edit, Excel export
- [x] `transactions.py` — List (with filter + date range), add, edit, Excel export
- [x] `documents.py` — List, upload, download
- [x] `exceptions.py` — List (with filter), add, edit, audit history on status change

#### Templates (`app/templates/`)
- [x] `base.html` — Sidebar layout, nav links, flash message support
- [x] `index.html` — Dashboard: counts, open exceptions, delinquent leases, quick actions
- [x] `units/list.html` + `form.html`
- [x] `customers/list.html` + `form.html`
- [x] `repair_jobs/list.html` + `form.html`
- [x] `sales/list.html` + `form.html`
- [x] `lease_accounts/list.html` + `form.html`
- [x] `payments/list.html` + `form.html`
- [x] `transactions/list.html` + `form.html`
- [x] `exceptions/list.html` + `form.html`
- [x] `documents/list.html`

#### Static
- [x] `app/static/css/style.css` — Custom sidebar layout, table, form, badge, and button styles. No external CSS framework.

#### Database Migration
- [x] `alembic/env.py` — Configured to read DATABASE_URL from config
- [x] `alembic/script.py.mako` — Migration template
- [x] `alembic/versions/001_initial_schema.py` — Full initial schema: all 10 tables with columns, FKs, and indexes

#### Seed Data (`scripts/seed.py`)
- [x] 5 customers (FL-based, realistic names)
- [x] 4 vendors (auction, parts, tire, golf cart wholesale)
- [x] 7 units (4 cars, 3 golf carts — mix of statuses)
- [x] 3 repair jobs (internal recon ×2, customer repair ×1)
- [x] 2 sales (1 car, 1 golf cart)
- [x] 1 lease/RTO account (active, current)
- [x] 5 payments (down payments, RTO collections, repair payment)
- [x] 8 transactions (purchases, sales, collections, repair revenue, cost)
- [x] 2 open exceptions (missing receipt, missing coding)

#### Documentation
- [x] `CLAUDE.md` — Governing spec (pre-existing)
- [x] `data_model.md` — Full table schema with columns, types, nullability, enums, and ER diagram
- [x] `business_rules.md` — Business rules across all modules including repair job types, revenue stream mapping, exception triggers
- [x] `system_workflows.md` — Step-by-step workflows for 13 common business events
- [x] `docs/roadmap.md` — 6-phase roadmap with status indicators and next steps
- [x] `docs/progress.md` — This file

---

## Known Gaps and Pending Work

### Phase 1 — Still needed
| Item | Notes |
|---|---|
| ~~Vendor UI~~ | ✅ Complete — 2026-03-14 |
| ~~Dashboard cash warning~~ | ✅ Complete — 2026-03-14 |
| Form validation feedback | Forms silently fail on missing required fields in some cases. No inline error messages yet. |
| Pagination | Purchases (2026-10-24) and Transactions (2026-11-16, feature branch) are paged at 50 per page. Other list views still load all records. |
| Duplicate transaction guard on sale edit | If a user edits sale_amount after save, the auto-created transaction will be stale. No warning is shown. |

### Phase 2 — Not started
| Item | Notes |
|---|---|
| Month-end export pack | Single workbook, multiple tabs. See roadmap Phase 2. |
| Revenue by stream report | Summary view with period filter. |
| Unit profitability view | Acquisition + recon cost vs. sale/lease revenue. |
| Lease portfolio summary | Active accounts, balances, payment schedule. |

### Phase 3–6 — Not started
See `docs/roadmap.md` for full list.

---

## Key Decisions Log

| Date | Decision | Reason |
|---|---|---|
| 2026-03-08 | Use server-rendered Jinja2 templates, no JS framework | Low-skill users; simpler to maintain; no build step |
| 2026-03-08 | Human-readable IDs generated post-flush (`U-0001`, `C-0001`, etc.) | Easier for staff to reference records verbally and in notes |
| 2026-03-08 | All enum values stored as strings in the DB (not native PG enums) | Easier to add values later without schema migrations |
| 2026-03-08 | `outstanding_balance` on lease accounts updated manually | Avoids complex auto-calculation in MVP; acceptable for small portfolio |
| 2026-03-08 | `outstanding_balance` refactored to computed-at-runtime | Eliminated mutable stored state; balance = `financed_balance − SUM(payments)`; column renamed to `outstanding_balance_deprecated` in migration 002; `app/services/lease_service.py` is the single authoritative calculation |
| 2026-03-08 | No authentication in Phase 1 | Speeds up MVP; single-user or trusted-network use assumed initially. **Superseded 2026-10-23** by individual sign-in (branch `feature/employee-access`). |
| 2026-03-08 | `customer_support_repair` added as a third repair job type | BHPH model requires tracking goodwill/retention repairs as a portfolio cost, not revenue |
| 2026-03-08 | Documents stored on disk, metadata in DB | Simple; avoids binary storage in Postgres; easy to back up |
| 2026-03-08 | Flash messages via URL query param (`?msg=...`) | No session middleware required; keeps stack simple |
| 2026-03-08 | `create_all` runs on startup in addition to Alembic | Allows quick startup in dev without running migrations manually. **Superseded:** no `create_all` call exists in `app/` as of 2026-10-23; apply migrations with Alembic. |
| 2026-10-24 | Sessions end after 30 minutes idle or 12 hours from sign-in | Belinda's office computer is primarily hers but not confirmed private |
| 2026-10-24 | The live app runs under systemd, bound to the Tailscale address only | Starts after reboot, restarts after a crash; no public exposure |

---

## How to Update This File

When work is completed:
1. Add a dated section under **Completed Work** describing what was built
2. Move the item from **Known Gaps** to the completed section
3. Add any new decisions to the **Key Decisions Log**
4. Update **Current State** at the top with the current phase and date
