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
