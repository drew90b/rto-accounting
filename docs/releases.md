# Versions and releases

This is the live app's version history. Each version is an **annotated Git tag** on a commit of `main` that is **running on ubuntu-dev**, plus a **GitHub Release** with the same notes. Until `v0.1.0` (2026-11-08) the repository had no version labels.

## How versions are labelled

Format: `vMAJOR.MINOR.PATCH` (for example `v0.1.0`).

| Part | Increase it when | Examples |
|---|---|---|
| **MAJOR** | The owner declares the system ready for routine use by all staff. Stays `0` until then | `v1.0.0` |
| **MINOR** | A deployment adds or changes something users or the books can see: a feature, a workflow, a business rule, a permission, or any **Alembic migration** | Opening Snapshot; a new review flag; schema 010 |
| **PATCH** | A deployment only fixes or tidies: a bug fix, a safe importer or script change, a configuration fix, no new migration, no change to what users can do | A corrected total; a wrong label |

While MAJOR is `0`, a MINOR release may change behaviour in ways that need a step from the operator (a backup, a migration, a `.env` change). The release notes must say so.

Rules:

1. **Tag what is deployed.** Merge to `main`, run the migration if there is one, restart `rto-web`, check it, then tag **that commit**. The tag and the running code must be the same commit (or differ only in documentation).
2. **Never move, re-use or delete a published tag.** If a release is wrong, fix forward with the next version and say so in its notes.
3. **Documentation-only, test-only and exploratory commits are not versions.** They ride along with the next release.
4. **One tag per deployment.** Do not tag a branch that has not been merged and deployed.
5. **The release notes** (tag annotation = GitHub Release body = the section below) say: what changed, what was validated, the deployment status (commit, schema revision, when it started running), any data effect (counts and totals only), and what is still open.
6. **Keep private information out of GitHub.** The repository is public. Never put purchase rows, customer or employee details, receipt links, credentials, reconciliation files or database snapshots in a commit, tag, or release. Aggregate counts and totals are fine.

To cut a release, from `/home/drew/projects/rto` after the deployment is verified:

```
git switch main && git pull --ff-only
git tag -a vX.Y.Z -m "<release notes>"          # annotated; never use -f
git push origin main vX.Y.Z
gh release create vX.Y.Z --verify-tag --title "vX.Y.Z" --notes-file <notes.md>
git describe --tags                              # should print exactly vX.Y.Z on the deployed commit
```

Then add a row to the table and a section below, in the same commit as the next change (not as a separate version).

## Releases

| Version | Date | Schema (Alembic) | Summary |
|---|---|---|---|
| [`v0.1.0`](https://github.com/drew90b/rto-accounting/releases/tag/v0.1.0) | 2026-11-08 | 009 | First labelled release. Google Form purchase catch-up: importer and review-queue changes; 52 purchases imported as Pending |
| [`v0.2.0`](https://github.com/drew90b/rto-accounting/releases/tag/v0.2.0) | 2026-11-16 | fh02 | Frazer Export Helper; Monthly Review flags transactions missing from a later export and records a reviewer's decision (row added with v0.3.0; the full notes are on the release page) |
| [`v0.3.0`](https://github.com/drew90b/rto-accounting/releases/tag/v0.3.0) | 2026-12-05 | so04 | Parts, Shop Readiness, paged Transactions list, Unit Cash Trace; employees can open Parts and Shop Readiness; repeat protection on Record Purchase |
| [`v0.4.0`](https://github.com/drew90b/rto-accounting/releases/tag/v0.4.0) | 2026-12-05 | mp01 | Guided Monthly Preparation (Slice 1a): guided card, preparation settings (off by default), three outcomes for missing records, sign-off with change tracking, CPA workbook; Stage 1 audit fixes |
| [`v0.4.1`](https://github.com/drew90b/rto-accounting/releases/tag/v0.4.1) | 2026-12-06 | mp01 | CPA workbook fix: an undated Frazer snapshot is listed as not assigned to any month instead of as the month's evidence |
| [`v0.5.0`](https://github.com/drew90b/rto-accounting/releases/tag/v0.5.0) | 2026-12-13 | mp01 | Purchases link to a vehicle only by an exact identifier; vehicle picker; duplicate-VIN guard on the unit form; Shop Readiness no longer calls an arrived shipment late, and the handoff shows where parts are |

## v0.5.0 (2026-12-13)

**Exact purchase linking, the vehicle picker and the duplicate-VIN guard.** It names the application as deployed on ubuntu-dev on 2026-12-13, at commit `3e3a6065ac6d6250f7ba08487a8bc66eba51c402`, with Alembic revision `mp01` (unchanged). This is a MINOR release: it changes what users see, with no migration.

### What changed in this release (since `v0.4.1`)

- **Purchase linking:** a purchase links to a vehicle only by an exact identifier (unit ID, full VIN or acquisition stock number). A typed number that matches nothing is saved as "not linked" and must be corrected before review. It was previously shown as linked.
- **Vehicle picker:** Record Purchase has a "Choose vehicle" picker instead of typing the stock number.
- **Duplicate-VIN guard:** the unit form refuses a VIN that is already on another vehicle.
- **Shop Readiness:** an arrived shipment is no longer called late, and the sales handoff shows where received parts are stored.
- **Internal:** enum columns are declared consistently. The database is unchanged.

### Schema (Alembic)

No migration. The schema stays at `mp01`.

### Access

No change. A signed-out visitor is sent to sign-in (checked after deployment).

### Data effect (counts only)

No stored record changes. The Review queue flags 55 existing purchases as "not linked. Correct it before review." These are typed stock numbers that match no vehicle, which v0.4.1 showed as linked. An administrator corrects them by hand.

### Validation

- **Independent QA:** ACCEPT, with no P0 or P1 findings. The P2 and P3 observations are fixed in later candidates.
- **Full automated suite:** 842 passed and 9 skipped (opt-in PostgreSQL tests), in random order.
- **Browser acceptance:** 51 checks at 390 px and 1,280 px, plus 66 integration checks, on disposable PostgreSQL with synthetic accounts. All passed.
- **Rehearsal:** this code ran against a restored copy of the 2026-12-12 backup with schema `mp01`. Sixteen key pages returned 200. The copy was then dropped.
- **Before deploying:** the 2026-12-13 backup passed its checksums, and its offsite copy was uploaded and checked.
- **After deploying:** `/login` answered 200, protected pages sent a signed-out visitor to sign-in, and the service journal showed no errors.

### Deployment status

Deployed to ubuntu-dev on 2026-12-13: `main` was fast-forwarded from `7ebf709` to `3e3a606`, and `rto-web` was restarted through systemd at 14:26:15 UTC. The tag is on the documentation commit that follows; the running code is identical to it.

### Rollback

Return to `v0.4.1` code and restart. No schema step is needed.

### Still open

- The 55 "not linked" purchases need correcting. Link proposals arrive in the next release, which is awaiting QA.

## v0.4.1 (2026-12-06)

**CPA workbook fix: an undated Frazer snapshot is no longer shown as a month's evidence.** It names the application as deployed on ubuntu-dev on 2026-12-06, at commit `2f913db24eb4bd7f9c657e91e54fbdf3503869f9`, with Alembic revision `mp01` (unchanged). This is a PATCH release: one bug fix, no migration, no change to what users can do.

### What changed in this release (since `v0.4.0`)

- **CPA workbook, tab 6 (Snapshots and evidence):** in v0.4.0 a Frazer upload with no supported export date was listed in every month's snapshot table, so it looked like evidence for that month. The table now holds only snapshots dated in the month and says so when there are none. An upload with no supported date, or one recorded as Unknown, appears only in a separate section: "not assigned to any month and not counted". The upload itself is never changed.
- **When an export date is recorded** (who, when and on what basis, as in v0.4.0), the upload is attributed to that month only.
- Monthly Review already did not count an undated upload toward a month's record; that is unchanged and is now covered by tests.

### Schema (Alembic)

No migration. The schema stays at `mp01`.

### Access

No change. The workbook is administrator-only. A signed-out visitor is sent to sign-in (checked after deployment).

### Data effect (counts only)

None. Every table had the same rows and contents before and after a read-only build of the workbooks (1,022 purchases, 1,026 transactions, 159 vehicles, 9 documents). Every Frazer upload has an export date, so the new "not assigned" section does not appear for current data. Both preparation settings stay at their defaults.

### Validation

- **Full automated suite:** 819 passed and 7 skipped (opt-in PostgreSQL tests), in random order. Three new tests cover November and December with an undated upload, an upload recorded as Unknown, and a supplied date attributing the upload to December only.
- **Browser acceptance:** the same 66 checks as v0.4.0, on disposable PostgreSQL with synthetic accounts, all passed on this commit.
- **Before deploying:** a restore-verified backup.
- **After deploying:** `/login` answered 200, every protected page (including the workbook download) sent a signed-out visitor to sign-in, the service journal was clean, and November and December workbooks built from current data in a read-only transaction changed nothing.

### Deployment status

Deployed to ubuntu-dev on 2026-12-06: `main` was fast-forwarded from `d266825` to `2f913db`, and `rto-web` was restarted through systemd at 01:32:13 UTC. The tag is on the documentation commit that follows; the running code is identical to it.

### Rollback

Return to `v0.4.0` code and restart. No schema step is needed.

### Still open

Unchanged from v0.4.0.

## v0.4.0 (2026-12-05)

**Guided Monthly Preparation (Slice 1a) and the Stage 1 fixes from the v0.3.0 audits.** It names the application as deployed on ubuntu-dev on 2026-12-05, at commit `d4a393dbb64f75f0a391d8dd21744d213cb1debc`, with Alembic revision `mp01`. This is a MINOR release: it adds a migration and changes what administrators see and can record in Monthly Review.

### What changed in this release (since `v0.3.0`, `ad65de3`)

**Guided Monthly Preparation (administrators)**

- **A guided card at the top of Monthly Review:** four plain-language steps, one next action, and a standing "Not reconciled · Not closed" label. The detailed close view is still there, collapsed below it.
- **Preparation settings, both off by default:** a single-owner preparation sign-off, and one administrator recording a source as not required. Each change needs a reason and is kept as history. While single-owner mode is on, a sign-off records the reviewer and says that independent review was not performed. It is never called reconciliation or close.
- **Missing records end in one of three ways:** Evidence received; Not required, with a reason; or Missing — disclosed to CPA. A disclosed gap stays visible in the app and in the workbook. General manual resolution of a missing-record issue is no longer offered.
- **Undated Frazer snapshots:** the upload is kept as it is. An administrator may record the export date, with who, when and on what basis, or record it as Unknown.
- **Preparation sign-off:** allowed once the month has ended and every record is received, not required or disclosed. If exceptions are still open, they must be acknowledged first. A sign-off can be withdrawn with a reason.
- **After sign-off:** a "Changed since sign-off" list shows when, who and what for the month's records, issues, Frazer uploads and decisions, and purchase edits, including a purchase moved into or out of the month. What cannot be detected is stated next to it. Sign-offs and withdrawals stay in a visible history. Earlier disclosures stay visible with their status now. A withdrawn sign-off is never shown as current.
- **CPA workbook (download):** seven tabs covering scope, purchases, non-purchase transactions, Frazer payment and late-fee entries, snapshots and evidence, and open exceptions. Every tab says "Figures as of <generation time>", and the cover separates the sign-off as recorded then from the current data. Generating it writes nothing.
- **Purchase review queue:** a month filter, and a link back to that month's preparation.

**Stage 1 fixes (from two independent audits of v0.3.0, each reproduced first)**

- **Unit Cash Trace:**
  - Payment coverage must be continuous. A declared export range is used first, and any uncovered day is a named gap, with no payback or break-even estimate.
  - A down payment counts only when it appears as Frazer's own "Down Payment" entry.
  - The duplicate-VIN warning appears only on the vehicles it concerns.
- **Purchases:**
  - An explicit $0.00 shipping cost or fee is kept as zero, and a blank stays unknown.
  - Employees no longer see a vehicle's acquisition cost.
- **Transactions:** fields that belong to a purchase can be changed only through that purchase.
- **Vehicle Reconciliation:** an upload that can't be loaded is refused on its own, and the other uploads are still used. Refresh no longer fails.
- **Dashboard:** the money figures say what they cover (this app's records, not Frazer) and how many vehicles have no cost recorded.

### Schema (Alembic): `so04` to `mp01`

| Revision | Change |
|---|---|
| `mp01` | Two new insert-only tables: `preparation_policy_settings` and `review_export_dates` |

No existing table or row changes. `mp01` refuses to downgrade while either new table has rows.

### Access

No new access. Monthly Review, the preparation actions and the CPA workbook are administrator-only, as Monthly Review already was. Employees are refused all of them (checked). Employees no longer see a vehicle's acquisition cost on purchase pages.

### Data effect (counts only)

None to existing records. Every existing table had the same rows and contents before and after the migration (47 tables compared): 1,022 purchases, 1,026 transactions, 159 vehicles, 9 documents. Both new tables are empty. Both preparation settings are at their defaults (two-person sign-off, two administrators for "not required") and stay so until the owner enables them.

### Validation

- **Full automated suite:** 816 passed and 7 skipped, in random order. The skipped tests are opt-in PostgreSQL tests; the shop, vehicle-reconciliation and receipt PostgreSQL tests, and the earlier migration round-trips, were run separately on disposable databases.
- **Browser acceptance:** 66 checks in headless Chromium at iPhone width on disposable PostgreSQL, with synthetic accounts and synthetic months. It covered the full preparation-to-workbook path, a month with missing records and unresolved Frazer entries, and the after-sign-off behaviour (new evidence, an edited purchase, a disclosure later satisfied, withdrawal, and an unrelated month). **Not tested in Safari or on a physical iPhone.**
- **Migration rehearsal on a copy restored from the pre-deployment backup:** the upgrade left all 47 existing tables identical. The downgrade returned identical data and an identical schema, and the re-upgrade was clean.
- **The deployed code on that migrated copy:** 51 HTTP checks passed, with synthetic accounts. They covered sign-in, the guided Monthly Review, the administrator's workbook download (7 tabs, each dated), purchases, Parts and Shop Readiness, and employee refusals of the finance pages, the workbook and every preparation action. One synthetic parts purchase was saved once even though the form was submitted twice, and no vehicle changed.
- **The previous release on the migrated schema:** it was run against the `mp01` copy and worked normally (sign-in, Monthly Review, purchases, Parts, Shop Readiness, Transactions). Returning to the previous code therefore does not require a schema downgrade.
- **Before deploying:** a restore-verified backup.
- **After deploying:**
  - `/login` answered 200, and every protected page sent a signed-out visitor to sign-in.
  - No table changed between the migration and the restart.
  - Both new tables were empty.
  - The service journal was clean.

### Deployment status

Deployed to ubuntu-dev on 2026-12-05:

1. `main` was fast-forwarded from `ad65de3` to `d4a393dbb64f75f0a391d8dd21744d213cb1debc`.
2. `alembic upgrade head` took the schema from `so04` to `mp01`.
3. `rto-web` was restarted and has run the new code since 22:49:23 UTC.

The tag is on the documentation commit that follows; the running code is identical to it.

### Not in this release

- The "Choose vehicle" picker on the purchase form is still excluded.
- The open Slice 1b decisions (PD-04 to PD-08) are not built: late fees, the cash-account code, conflicting Frazer entries, purchase and transaction review sync, and the close calendar.

### Known defect (unchanged from v0.3.0)

Saving two or more `Transaction` or `Purchase` rows in one database flush still fails on the production schema (native-enum declarations in the models). No code path does that, and this release adds none.

### Still open

- A check in Safari on a physical iPhone.
- The owner enabling the preparation settings, if wanted.
- Signing in with the owner's own account. The deployed code's signed-in checks ran on the restored copy, not on the live database.
- The items listed under v0.3.0.

## v0.3.0 (2026-12-05)

**Shop operations (Parts), Shop Readiness, a paged Transactions list and the read-only Unit Cash Trace.** It names the application as deployed on ubuntu-dev on 2026-12-05, at commit `73573900875c158264a748c5bc7359e29388c885`, with Alembic revision `so04`. This is a MINOR release: it adds migrations and changes who can open what.

### What changed in this release (since `v0.2.0`, `0d7eb7f`)

- **Parts (shop operations).** A Parts page per existing vehicle: parts orders (a part is for exactly one vehicle), shipments with tracking and an expected date, and receiving by quantity. Received parts are put in a named shelf or bin **or inside the intended vehicle** (always the part line's own vehicle; the option is refused if a line had no vehicle). Damaged or wrong arrivals are recorded and stay outstanding, receiving more than was ordered is refused, and only an administrator can void a receipt or shipment, cancel the remainder of a line or manage shelves and bins, always with a reason. Nothing is deleted. These pages write only their own tables: they never create or change a vehicle, a vehicle's status, a purchase or a transaction.
- **Record Purchase form.** A parts purchase for a vehicle can be listed in Parts in the same save, either awaiting delivery or already in hand (which goes straight to receiving). Every purchase entered through the form now carries a one-time token, so a repeated or simultaneous submission of the same form returns the existing purchase instead of creating a second one. A new purchase uses a fresh form and is unaffected.
- **Shop Readiness.** One shared list of up to five vehicles in progress: status, one next action (what, a typed owner name, due date, overdue flag), outstanding parts with the expected arrival, and where received parts are. Vehicles whose status is Frontline ready appear in a separate sales-handoff section; that status is still set on the Units page by an administrator.
- **Transactions list (administrators).** 50 per page with Previous / Next and "Page X of Y". All six filters (type, line, revenue stream, review status, date from, date to) are kept across pages. Newest first, with entry order breaking ties so no row repeats or is skipped. On a phone the table scrolls sideways instead of being cut off, a page value that is not a whole number shows page 1, and the Export Excel link now says what it exports: every transaction in the date range (only the dates have ever applied to the export; the other filters do not).
- **Unit Cash Trace (administrators, read-only).** For one vehicle: recorded purchase costs, the Frazer match (an exact full VIN identifies the vehicle; a five-character ending is only a lead), payment receipts counted once per Sequential ID, fees assessed and Frazer's own reported figures, shown apart and never added together. Tables stack into labelled rows on a phone. A **break-even estimate** (payments needed, estimated date, months remaining) is shown only when the history and the costs are complete; otherwise the card is omitted and the page keeps saying why lifetime payback is unknown.
- **Wording.** The receive form, the in-hand notices and the purchase form hint now say a part can go to a shelf, a bin or inside the vehicle.

### Schema (Alembic): `fh02` to `so04`

| Revision | Change |
|---|---|
| `so01` | Six new `shop_*` tables: orders, order lines, shipments and their lines, receipts, and the shelf and bin list |
| `so02` | `purchases.submission_token` (nullable, unique) and two columns on order lines (the purchase that created the line, and awaiting delivery or already in hand) |
| `so03` | Two new tables for Shop Readiness (the top-five list and next actions), making eight `shop_*` tables in all |
| `so04` | `shop_receipts.stored_inside_vehicle` (boolean, default false) and a replaced check on that table so a receipt is in a shelf or bin, or inside the vehicle, never both |

No existing row is rewritten. `so04` refuses to downgrade while any receipt is stored inside a vehicle.

### New access

Any signed-in **employee** can now open Parts and Shop Readiness, see each vehicle's unit number, description and VIN there, and record orders, shipments and receipts, link an order to a purchase, and keep the Shop Readiness list and next actions. Only administrators void receipts or shipments, cancel the remainder of a line, manage shelves and bins, or open the Transactions list, Unit Cash Trace and the finance pages (unchanged). The owner approved this access and the repeat protection on the Record Purchase form on 2026-12-05. Nothing in Parts or Shop Readiness changes a vehicle's status.

### Data effect (counts only)

None to existing records. Counts before and after were identical: 1,022 purchases, 1,026 transactions, 159 vehicles, 9 documents. No existing purchase has a submission token. The new shop tables were empty at deployment; shelf and bin names and shop staff sign-ins are still to be added.

### Validation

- Full automated suite: 776 passed, 5 skipped (other features' PostgreSQL-only tests). The shop PostgreSQL concurrency tests were run.
- Migration path from the production revision, on disposable PostgreSQL databases: applied one revision at a time from a database at `fh02` filled with sample data; all 38 existing tables kept identical rows and contents; downgrading to `fh02` returned an identical schema and data; re-upgrading was clean. The same upgrade ran on a database whose schema was restored from a production backup (schema only, no data).
- Purchase-save workflow on that production-schema PostgreSQL database, over real HTTP with synthetic accounts, 19 checks: a parts purchase saves the purchase, its generated transaction (same amount, linked), a Parts order and a Parts line together; the vehicle is untouched; repeating the form and two simultaneous submissions create exactly one of each; a database fault injected while the Parts line was inserted, and again while the transaction was inserted, saved nothing and the same form then saved once; an in-hand part was received inside the vehicle.
- Browser acceptance in headless Chromium at iPhone width (390 px) on an isolated database with synthetic accounts, 29 checks: the Transactions table scrolls and its last column is reachable; all six filters survive paging; receiving inside a vehicle as an employee shows the vehicle on the vehicle page and in Shop Readiness; Unit Cash Trace opens for an administrator, is refused to an employee and redirects a signed-out visitor; its tables stack; the break-even card shows with complete history and is omitted otherwise. **Not tested in Safari or on a physical iPhone.**
- Before deploying: a restore-verified backup. After: the running application answered `/login` with 200, every new page redirected a signed-out visitor to sign-in, the service journal was clean and the row counts above matched.

### Deployment status

Deployed to ubuntu-dev on 2026-12-05: `main` fast-forwarded from `0d7eb7f` to `73573900875c158264a748c5bc7359e29388c885`, `alembic upgrade head` (`fh02` to `so04`), and `rto-web` restarted; it has run the new code since 01:42:48 UTC. The tag is on the documentation commit that follows; the running code is identical to it.

### Not in this release

The "Choose vehicle" picker on the purchase form (spec section SO-0.3) is **excluded**. It is uncommitted work that still needs a real iPhone test, and none of it is deployed.

### Known defect (not fixed here)

The production database stores the enum columns of `transactions` and `purchases` as plain text, but the application models declare them as native PostgreSQL enum types. Saving one row at a time works, which is how every page and script in the application saves them. Saving **two or more** `Transaction` or `Purchase` rows in one database flush fails with `type "reviewstatus" does not exist` (confirmed on the production schema). No code path does that today and this release adds none, but a future bulk feature would hit it. The fix is to declare those columns as non-native enums in the models, matching how the migrations built them; a partial fix for two `Purchase` columns exists on an unmerged branch and is not part of this release.

### Still open

Real shelf and bin names; sign-ins for shop staff; the remaining provisional Shop decisions (unusable arrivals stay outstanding, over-receipt is refused, a vehicle's status is never changed by Parts, units must already exist, one tracked line per purchase from the form, one optional purchase per order, and the wording); a Shop Readiness section in the shop operations spec; a check in Safari on a physical iPhone; and, for the Unit Cash Trace break-even estimate, confirming that Frazer's customer-balance export carries each contract's payment amount and schedule.

## v0.1.0 (2026-11-08)

**First version label.** It names the application as deployed on ubuntu-dev on 2026-11-08, including the purchase catch-up below. The application itself (units, customers, purchases and the review queue, repair jobs, sales, lease/RTO, payments, transactions, invoices, documents, exceptions, individual sign-in, the `rto-web` service, nightly backups with an encrypted off-server copy, and the outage diagnostics logger) was built before versions were labelled; see `README.md` and `docs/progress.md`.

### What changed in this release (since the last published commit, `4419611`)

- **The one-time purchase importer can now load later catch-up batches.** It requires a `review_status` column (`pending` or `reviewed`, never assumed; the old importer forced every row to Reviewed), accepts an optional `payment_source` column, and takes `--entered-by` and `--no-new-vehicles` (fails any row that would create a vehicle). Receipt links are no longer printed. Row identity is unchanged: `source_reference = historical-import:<sheet row>`, so duplicate protection holds across batches. **Operator note:** an import file without a `review_status` column is now refused.
- **The review queue now exempts only the original historical import** (a `source_reference` **and** `entered_by = "Historical Import"`, which is all 959 original rows) from the missing-payment-source and missing-receipt flags. Catch-up rows are flagged like any other purchase.
- Documentation: `docs/historical_import_catchup.md` (rules for catch-up batches), this file, and the progress log.
- No migration. Schema stays at revision `009`.

### Data effect (aggregates only)

- **52 purchases totalling $4,626.92** were imported into the live app from the old Google Form register, one purchase and one transaction each. All are **Pending**, with payment source `Unknown - needs review` and no receipt attached. No vehicles and no vendors were created. A second run skipped all 52.
- **59 rows from that register remain unresolved and were not imported** (amounts written as text, parts labelled as vehicle auctions, an unmapped category, vehicle purchases that would create units, and two rows needing correction).
- The four existing purchases whose amounts differ from the corrected sheet were left unchanged. The 959 originally imported purchases are untouched.
- Receipts: the register's Google Drive links were inventoried only. No receipt was downloaded or attached.

### Validation

- Full automated suite: 302 passed, 1 skipped (a PostgreSQL-only test). Three deliberate breakages of the new rules were each caught by a test.
- The importer ran twice on a disposable PostgreSQL database rebuilt from read-only metadata; the second run created nothing.
- Before the live import: a fresh restore-checked backup, and the target database name was confirmed.
- After: a read-only verifier confirmed every imported purchase field-by-field against the import file; purchases 965 to 1,017; vendors, units and documents unchanged; a second live run skipped all 52; the Review Queue showed the 52 with both flags.

### Deployment status

Deployed to ubuntu-dev on 2026-11-08: merged to `main`, `rto-web` restarted at about 13:44 UTC, imported afterwards. The code running since then is identical to this tag; the commits after the restart changed documentation only.

### Still open

Review the 52 Pending purchases (set each real payment source, attach each receipt); decide the 59 held rows; decide whether to build a receipt attachment importer. The Opening Snapshot work is on a branch and is **not** part of this release.
