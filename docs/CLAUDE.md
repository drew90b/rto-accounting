\# CLAUDE.md



\## Project Overview



This repository contains the MVP for an internal finance operations system for a small used car and golf cart business.



The purpose of the system is to create a simple but disciplined operating backbone for:

\- car and golf cart inventory tracking

\- purchase and repair cost tracking

\- sales, lease, and collections tracking

\- receipt/document linkage

\- exception handling

\- month-end close support

\- accountant-friendly exports



This is not a full ERP or general ledger. It is an operational finance control system designed for a small team with limited accounting discipline and limited technical skill.



---



\## Business Model and Revenue Streams



The business has two primary lines:

\- cars

\- golf carts



The system must support and clearly distinguish all primary revenue streams:



\### Golf cart revenue

1\. golf cart sales

2\. golf cart repairs

3\. golf cart parts sales



\### Car revenue

4\. car sales

5\. car rent-to-own / lease collections

6\. car repair revenue (materials and labor billed to customers)

Note: Not all repair jobs generate revenue. BHPH customer support repairs may be performed at no cost or below cost to support lease customers. These should still be tracked as repair jobs but may not generate repair_revenue transactions.



These revenue streams must be explicit in:

\- transaction entry

\- data model

\- reporting

\- exports

\- dashboards

\- month-end review



Do not collapse these streams into a single generic revenue category.



---



\## Core Product Goals



The system must:



1\. capture financially relevant business events in one place

2\. connect revenue and spend to units, jobs, or overhead

3\. distinguish revenue by business line and revenue stream

4\. prevent silent failures through visible exception queues

5\. link receipts and documents to transactions

6\. support monthly review and close

7\. provide Excel-friendly views and exports for accountant review

8\. remain simple enough for low-skill users



---



\## Primary Users



\- Owner / operator

\- Office administrator

\- Salesperson

\- Site manager

\- Mechanics (limited workflow only)

\- Accountant (primarily through exports and review views)



---



\## Architecture Decision



Use a Python web application as the system of record.



\### Preferred stack

\- FastAPI

\- SQLAlchemy

\- Alembic

\- PostgreSQL

\- Jinja templates or lightweight frontend

\- Pandas / openpyxl for Excel export

\- local file storage for receipts initially

\- role-based authentication (admin and employee: built on `feature/employee-access`; see `docs/business_rules.md`)



\### Key design principles

\- The database is the source of truth.

\- Excel is a review and export layer, not the core system of record.

\- Receipts and documents are stored outside the database and linked by metadata.

\- The UI should provide spreadsheet-style table views for review and export.



---



\## Functional Priorities



Build in this order:



1\. units register

2\. customer register

3\. purchase entry

4\. repair job entry

5\. sales entry

6\. lease / RTO account entry

7\. collections entry

8\. receipt upload and linkage

9\. exception queue

10\. spreadsheet-style transaction register

11\. month-end export pack

12\. inventory count and variance workflow

13\. dashboards and cash warnings



Do not start with advanced dashboards or overbuilt automation.



---



\## Operating Model



The system should support this practical operating model:



\### Unit lifecycle

A car or golf cart enters inventory, receives purchase and repair cost accumulation, may be sold or leased, and eventually reaches a closed status.



\### Revenue capture model

Revenue should be entered according to the real business event:

\- sale of a golf cart

\- repair of a golf cart

\- sale of golf cart parts

\- sale of a car

\- car lease / RTO charge or collection

\- repair of a car



\### Cost capture model

Costs should be linked to:

\- a specific unit

\- a specific repair job

\- overhead

\- or a mixed case that requires review



\### Accountant review model

The accountant should be able to review records in Excel-style exports and browser-based registers without relying on the live app for day-to-day operational entry.



---



\## Required Modules



\### 1. Units Register

Track:

\- cars

\- golf carts



Fields should include:

\- internal unit ID

\- unit type

\- business line

\- VIN / serial number

\- year

\- make

\- model

\- purchase date

\- purchase source

\- acquisition cost

\- current status

\- repair status

\- sales status

\- lease / RTO status if applicable

\- linked customer if sold or leased

\- linked transactions



Suggested statuses:

\- acquired

\- in inspection

\- in repair

\- waiting parts

\- frontline ready

\- sold

\- leased / RTO active

\- closed

\- returned / special review



---



\### 2. Customer Register

Track customers for:

\- car sales

\- car lease / RTO accounts

\- golf cart sales

\- repair jobs

\- collections



Fields should include:

\- customer ID

\- full name

\- phone

\- email

\- address

\- notes

\- active/inactive status



For later phases, this can be expanded, but keep MVP simple.



---



\### 3. Transactions

Track:

\- inventory purchases

\- parts/materials purchases

\- outsourced labor

\- overhead spend

\- golf cart sales

\- golf cart repair revenue

\- golf cart parts sales revenue

\- car sales

\- car lease / RTO charges

\- down payments

\- customer collections

\- car repair revenue (when repairs are billed to a customer)

\- manual adjustments



Required transaction attributes:

\- transaction ID

\- transaction date

\- entry date

\- transaction type

\- business line

\- revenue stream

\- vendor or customer

\- amount

\- description

\- unit ID if applicable

\- repair job ID if applicable

\- sale ID if applicable

\- lease account ID if applicable

\- category

\- payment method if applicable

\- payment source (which card, account, cash source, or person paid) if known

\- receipt attached yes/no

\- coding complete yes/no

\- review status

\- exception status

\- entered by



\### Required classification structure

Claude should model these dimensions separately:



\- `business\_line`

&nbsp; - car

&nbsp; - golf\_cart

&nbsp; - shared (expenses only)

&nbsp; - unallocated (expenses only)



\- `revenue\_stream`

&nbsp; - golf\_cart\_sale

&nbsp; - golf\_cart\_repair

&nbsp; - golf\_cart\_parts\_sale

&nbsp; - car\_sale

&nbsp; - car\_rto\_lease

&nbsp; - car\_repair



\- `transaction\_type`

&nbsp; - purchase

&nbsp; - sale

&nbsp; - charge

&nbsp; - collection

&nbsp; - repair\_revenue

&nbsp; - parts\_revenue

&nbsp; - labor\_cost

&nbsp; - materials\_cost

&nbsp; - overhead

&nbsp; - adjustment



Do not merge these into one field.



---



\### 3a. Purchases Module

Added 2026-09-12. Replaces the business's Google Purchase Order Form as the single front door for recording purchasing activity — the employee thinks "I made a purchase," not "I need to log a Transaction."



A Purchase is a first-class domain model, distinct from a Transaction:



\- Purchase — the durable, employee-facing record of what was submitted (who bought it, from whom, for how much, in which legacy expense category, optional stock number/mileage/notes, receipt, review status).

\- Transaction — the accounting ledger entry. Every Purchase always creates exactly one linked Transaction (`transaction\_type=purchase`); `business\_line` is derived from the expense category, never asked of the user.



Fields captured (verbatim from the legacy Google Form — do not rename, consolidate, or normalize):



\- Who Made the Purchase (purchaser)

\- Date of Purchase

\- Vendor / Store — free text; matched case-insensitively to an existing Vendor or a new Vendor is created automatically (`app/services/purchase\_service.py: find\_or\_create\_vendor`)

\- Amount ($)

\- Payment Source — free text, required on every new purchase: which card, account, cash source, or person paid. The form suggests values already used and always offers "Unknown - needs review" so an employee who does not know can still submit. Stored on the linked Transaction (`transactions.payment\_source`). Never backfilled for historical purchases.

\- Expense Category — one of the 13 strings below (`PurchaseCategory` enum in `app/models/enums.py`): the 9 verbatim legacy categories plus 4 general-expense categories

\- Site Location (e.g. "Eunice")

\- Stock # — free text. For a non-vehicle category it links only on an exact match to one vehicle's `unit\_id`, full `vin\_serial`, or the stock number recorded on that vehicle's own acquisition (`auction\_\*`) purchase (`match\_expense\_vehicle`; owner decision D-APP-05, 2026-12-06). Leading zeros count; case and surrounding spaces don't; Frazer stock numbers are not consulted; nothing is fuzzy-matched or guessed. When more than one vehicle qualifies, or the identifiers point to different vehicles, nothing links. The form shows which vehicle a stock number will link to (identity only, never cost) before saving, and the saved page names it. `Unit` has no stock-number column; the tag lives only on the Purchase. A non-vehicle purchase whose stock number does not resolve is saved exactly as typed but unlinked, and the page says so instead of reporting success; it stays unresolved — and cannot be marked reviewed — until the stock number is corrected, a person confirms the one exact match that appeared later ("Link to U-xxxx"), or an administrator records with a reason that it stays unlinked (for that exact stock number only). A purchase may legitimately have no associated unit (general/shop expenses: leave Stock # blank, or keep it unlinked with a reason). A refused save re-shows the form with everything typed. Batch imports keep their own linking rule. For a vehicle category (`auction\_*`), an unmatched stock number and VIN always create a new Unit (`resolve\_vehicle\_unit`), so choosing an auction category for a parts or repair purchase creates a bogus Unit. Historical stock tags are often VIN suffixes or shop placeholders ("Shop", "Misc") and never match. See `docs/progress.md` (2026-10-23).

\- Mileage

\- Notes / Description

\- Upload Receipt — uses the existing Document architecture (`linked\_record\_type="purchase"`), attachable in the same request that creates the purchase



Expense categories (preserved verbatim, including inconsistent quoting/capitalization):



\- PARTS - "RTO" car parts (Repair)

\- PARTS - "RTO" - Car parTs (WIP)

\- PARTS - "Flip" - Car Parts (Repair)

\- PARTS - "Flip" - Car Parts (WIP)

\- PARTS - "Flip" - Golf Cart Parts - (Built to sell)

\- PARTS - "Repairs" - Golf Cart Parts - (repairs only)

\- AUCTION - Purchased Cars (RTO)

\- AUCTION - Purchased Cars ("Flip")

\- AUCTION - Purchased Golf Carts - ("Flip")



General-expense categories (added 2026-10-23; not on the legacy form). They record operating spending that is not a vehicle or parts purchase, never create or link a Unit, and set the Transaction `business\_line`:



\- EXPENSE - General operating (Car) — `car`

\- EXPENSE - General operating (Golf Cart) — `golf\_cart`

\- EXPENSE - General operating (Shared) — `shared`

\- EXPENSE - Not sure (needs review) — `unallocated`, flagged in the Review Queue until recoded





Routes (`app/routes/purchases.py`):



\- `GET /purchases/` — ledger with filters (date range, vendor, purchaser, category, stock number, review status)

\- `GET /purchases/new`, `POST /purchases/new` — the "+ Record Purchase" form (one page, three visual sections: What did you buy? / What is it for? / Receipt)

\- `GET /purchases/{id}/edit`, `POST /purchases/{id}/edit` — owner correction; also re-syncs the linked Transaction and accepts a replacement/late receipt upload

\- `POST /purchases/{id}/review` — toggles review status between "Needs Review" (`pending`) and `reviewed`

\- `GET /purchases/export` — Excel export



This is data-quality review, not an approval workflow — keep it that simple. The Review Queue (`/review/`) flags: a non-vehicle purchase whose stock number does not resolve to one vehicle (it cannot be marked reviewed until resolved; see Stock # above), vehicle purchase with no unit, missing VIN or stock number, uncertain classification ("Not sure"), missing or unknown payment source, and missing receipt. "Shared" is a valid classification and is not flagged. Marking a purchase reviewed is a separate action from resolving its flags: it never changes the data, and a reviewed purchase keeps any unresolved flags visible. Purchases created by the original historical import (`source\_reference` set and entered by "Historical Import") are not flagged for payment source or receipt, because those were never recorded. Later catch-up imports use the same `source\_reference` scheme but a different `entered\_by` (for example "Historical Import (catch-up 2026-11-08)"), stay Pending, and are flagged.



---



\### 4. Repair Jobs

The system must support repair jobs for both cars and golf carts.



Fields should include:

\- repair job ID

\- business line

\- related unit ID if applicable

\- customer ID if customer-owned repair

\- job type

\- open date

\- close date

\- status

\- labor amount

\- materials amount

\- total billed amount

\- notes



Repair jobs should support three operational cases:

\- internal reconditioning tied to inventory units

\- customer-paid repair work that generates repair revenue

\- BHPH customer support repairs performed at no cost or below cost



The system should distinguish:

\- internal cost accumulation (inventory recon)

\- repair revenue from customer-paid repairs

\- BHPH support repairs that may generate little or no revenue



---



\### 5. Sales Records

The system must support outright sale records.



Fields should include:

\- sale ID

\- customer ID

\- unit ID

\- sale date

\- business line

\- sale amount

\- down payment

\- fees if used

\- total contract amount

\- status

\- notes



This should support:

\- car sales

\- golf cart sales



---



\### 6. Lease / RTO Accounts

The system must support car rent-to-own / lease accounts.



Fields should include:

\- lease account ID

\- customer ID

\- unit ID

\- deal date

\- original agreed amount

\- down payment

\- financed or lease balance

\- scheduled payment amount

\- payment frequency

\- status

\- outstanding balance

\- delinquency status

\- notes



This does not need to be a full loan servicing platform in MVP.

It does need to support:

\- deal setup

\- balance tracking

\- payment history

\- status visibility



---



\### 7. Collections / Payments

The system must capture payment events separately from original sales or lease setup.



Fields should include:

\- payment ID

\- customer ID

\- payment date

\- amount

\- payment method

\- related sale ID if applicable

\- related lease account ID if applicable

\- related repair job ID if applicable

\- notes

\- entered by



This allows:

\- down payments

\- regular RTO / lease payments

\- repair payments

\- partial payments



Do not mix payment events into the original sale record without a separate payments table.



---



\### 8. Receipt / Document Linkage

Files should be stored outside the database and linked by metadata.



Required metadata:

\- document ID

\- linked record type

\- linked record ID

\- file path

\- original file name

\- file type

\- upload timestamp

\- uploaded by

\- optional notes



Possible linked record types:

\- transaction

\- unit

\- repair\_job

\- sale

\- lease\_account

\- payment



---



\### 9. Exception Queue

The system must surface incomplete or suspicious records.



Exception types include:

\- missing receipt

\- missing assignment

\- missing coding

\- duplicate suspected

\- review needed

\- invalid status transition

\- inventory variance

\- close blocker

\- missing revenue stream

\- unmatched customer payment

\- negative balance inconsistency

\- missing linked unit or customer



Each exception needs:

\- exception ID

\- type

\- linked record type

\- linked record ID

\- opened date

\- owner

\- status

\- notes

\- target resolution date

\- resolution action

\- audit history



---



\### 10. Spreadsheet-Style Registers

Provide browser-based table views for:

\- transactions

\- units

\- customers

\- sales

\- lease / RTO accounts

\- payments

\- repair jobs

\- exceptions



These should support:

\- filtering

\- sorting

\- search

\- column selection

\- export to Excel

\- limited inline edits where appropriate



These views should make it easy for the accountant or manager to review:

\- revenue by stream

\- spend by category

\- cost by unit

\- payment history

\- unresolved exceptions



---



\### 11. Accountant Export Pack

Support monthly exports for:

\- transaction register

\- categorized spend

\- revenue by stream

\- unresolved exceptions

\- inventory variances

\- sales summary

\- lease / RTO collections summary

\- repair revenue summary

\- unit profitability

\- month-end review checklist



Preferred format:

\- one Excel workbook with multiple tabs

\- each tab clearly named

\- columns stable and consistent across months



---



\## Recommended MVP Data Model



Claude should use a relational data model with the following core entities:



\- `users`

\- `roles`

\- `customers`

\- `units`

\- `vendors`

\- `repair\_jobs`

\- `sales`

\- `lease\_accounts`

\- `payments`

\- `transactions`

\- `documents`

\- `exceptions`

\- `inventory\_counts`

\- `close\_periods`



\### Entity relationship guidance



\- one `customer` can have many `sales`

\- one `customer` can have many `lease\_accounts`

\- one `customer` can have many `payments`

\- one `unit` can have many `transactions`

\- one `unit` can have zero or many `repair\_jobs`

\- one `unit` can have zero or one active `sale`

\- one `unit` can have zero or one active `lease\_account`

\- one `repair\_job` can have many `transactions`

\- one `sale` can have many `payments`

\- one `lease\_account` can have many `payments`

\- one record of many types can have many `documents`

\- one record of many types can have many `exceptions`



\### Important design rule

Do not design the schema around a single overloaded table with ambiguous meanings.

Use separate tables for:

\- units

\- repair jobs

\- sales

\- lease accounts

\- payments

\- documents

\- exceptions



Transactions may act as the detailed financial event log, but they should reference these more specific business entities.



---



\## UX Rules



This system is for low-skill users.

Design accordingly.



\### Required UX principles

\- short forms

\- clear labels

\- limited required fields

\- obvious statuses

\- visible next actions

\- forgiving workflows

\- minimal accounting jargon



\### Avoid

\- dense enterprise screens

\- complicated accounting workflows

\- too many required fields

\- hidden automation that users cannot understand



---



\## Non-Goals



Do not build these in the MVP:

\- full general ledger

\- payroll replacement

\- full CRM

\- full loan servicing platform

\- mobile app

\- advanced forecasting engine

\- enterprise ERP features

\- complex workflow engine



---



\## Development Rules



When generating code or proposing changes:



1\. prefer simple, maintainable patterns

2\. optimize for operational clarity over elegance

3\. make errors and missing data visible

4\. preserve auditability for key records

5\. keep forms and workflows short

6\. avoid unnecessary abstractions

7\. do not overengineer for future scale

8\. include seed data where useful

9\. create real files, not just explanations

10\. keep exports accountant-friendly

11\. make revenue streams explicit in the data model, UI, and reports

12\. separate sales, lease, parts, and repair revenue clearly

13\. separate setup records from payment events

14\. keep Excel exports stable and easy for an accountant to review



---



\## Repository Expectations



Suggested structure:



\- `app/`

\- `app/models/`

\- `app/routes/`

\- `app/services/`

\- `app/templates/`

\- `app/static/`

\- `storage/receipts/`

\- `scripts/`

\- `tests/`

\- `docs/`

\- `sample\_data/`



---



\## Git and GitHub Conventions



Established by the history of this repository; follow it for every commit and pull request.



\### Commits



\- Title: one concise, imperative line naming the actual change ("Only the purchase that created a unit may change its acquisition cost"). No trailing period, no vague titles like "updates".

\- Body (blank line after the title), wrapped near 72 columns: why the change was needed and what behaviour results; name migrations, permissions or data effects; state validation only for checks that were actually run (tests, an isolated Postgres rehearsal), and say what was not tested.

\- Keep each commit to one logical change with its tests and docs. Do not mix a feature with unrelated cleanup.

\- Review `git diff --staged` before committing. Stage files by name, never `git add -A` blindly. Never commit `.env`, secrets, `storage/receipts/`, database dumps or backups, `.claude/settings.local.json` changes, or unrelated files.

\- Attribution: end the message with the trailer lines the session provides (`Co-Authored-By: …` and `Claude-Session: …`). Do not invent other authors or trailers.

\- Identity: the repository has no configured git user. Commit with `git -c user.name=drew90b -c user.email=drew.bollich@gmail.com commit …`.

\- Do not commit or push unless asked. Push normally to `origin`; never `--force` on `main` or any shared branch. Fix a pushed mistake with a new commit.



\### Pull requests



\- There is no PR template in this repository. Lead with the problem and the resulting behaviour, then list validation (commands and results actually observed) and material limitations or deployment steps (migrations, `.env` changes, restarts).

\- End the description with the attribution lines the session provides.

\- Deployment is manual on ubuntu-dev; say in the PR when a change needs a backup, migration or `.env` change before it goes live.


\### Versions and releases



\- Each deployed state is labelled with an annotated tag `vMAJOR.MINOR.PATCH` on the `main` commit that is running on ubuntu-dev, plus a GitHub Release with the same notes. The rules (what bumps MINOR vs PATCH, never move a tag, no private data in a release) and the release history are in `docs/releases.md`.

\- Tag only after the deployment is verified. Documentation-only and test-only commits are not versions; they ride with the next release.

\- The repository is public: keep purchase rows, customer or employee details, receipt links, credentials and database snapshots out of commits, tags and releases. Counts and totals are fine.



---



\## Output Expectations for Claude



When asked to scaffold or extend the system:



\- create actual files

\- keep the architecture consistent

\- explain key decisions briefly

\- include setup instructions

\- include sample seed data when useful

\- include migrations when schema changes are introduced

\- include export capability for table-based accountant review

\- preserve explicit revenue-stream tracking throughout the system

\- generate real schema, routes, templates, and sample workflows



---



\## Success Criteria



The MVP is successful if it can:

\- capture purchases and collections in one place

\- link spend to units/jobs/overhead

\- attach or link receipts

\- track revenue by stream

\- distinguish car sales, car lease/RTO income, repairs, parts sales, and golf cart activity

\- support repair jobs cleanly

\- support customer and unit lookup cleanly

\- separate payment history from original deals

\- surface incomplete records

\- provide spreadsheet-style review screens

\- export monthly review packs to Excel

\- improve month-end visibility without overwhelming the team

