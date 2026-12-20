# Standard work: architecture (D-APP-51)

**Status:** permanent architectural requirement, set by Drew on 2026-12-14. Slice 1 is implemented on the development line; later slices are listed at the end. Business rules here are Drew's; where this document and `business_rules.md` disagree, `business_rules.md` wins and the difference is recorded in the decision register.

## 1. Purpose

Mudbugs should run 250–300 performing contracts without management labor growing in proportion. Work that recurs is written down once as a **responsibility**, owned by a named person with a backup, checked by the records the work already creates, and visible to the person and their manager without a meeting or a side report.

Every person's home screen (My actions) answers five questions:

1. What do I need to do today?
2. What is overdue?
3. What is preventing completion?
4. How do I perform this task?
5. Who needs to know if I cannot complete it?

## 2. Principles

- **Evidence before checkboxes.** If doing the work leaves a record in the app (an attempt, a plan, a verification, a next action, a removal), that record is the completion evidence. A person ticks nothing that the app already knows. A manual confirmation exists only for work the app cannot observe, and it says so.
- **Activity is not outcome.** Each responsibility reports what was done (activity, from records made today or this week) separately from what resulted (outcome, from later facts such as Frazer's next list, a car reaching Frontline ready, an ad coming down). An outcome is never credited to a person's activity.
- **Built on what exists.** Responsibilities read the existing records and link to the existing pages. They do not duplicate collections plans, shop next actions, critical-action results, hand-offs or escalations. Those stay the place where the work is done.
- **Unknown is a state.** Stale sources, missing assignments and unobservable work are shown as such, never as "done".
- **Permissions are inherited.** A responsibility shows a person only what the underlying page would show them. Customer financial information stays with administrators and collectors.
- **Revisions and history are insert-only.** Procedures, assignments, exceptions and period results are never edited in place.
- **Measurement stays independent.** Development reports the records. Astra-Lean assesses management burden and effectiveness independently; Astra Finance owns business performance measures. Nothing here scores people.

## 3. Model

| Concept | What it is | Where it lives |
|---|---|---|
| **Responsibility** | A recurring piece of work: key, title, role, frequency (daily, weekly, monthly, event-driven), default due time, completion criteria, outcome criteria, link to the page where it is done, and its **evidence rule** | Code registry `app/services/standard_work_service.py` (`RESPONSIBILITIES`). Evidence rules are code, so the definition ships with them. A configurable registry for responsibilities without code evidence is a later slice. |
| **Assignment** | Who does it, who backs them up, who is told when it can't be done, and the due time | `standard_work_assignments`, insert-only; the newest row per responsibility is current, earlier rows are the history |
| **Procedure** | The written standard operating procedure: steps, optional video link, printable page | `standard_work_procedures`, insert-only versions with author, date and reason for change. A built-in first version ships with each pilot. |
| **Evaluation** | For a responsibility and a day: the work items, which are done (with the evidence), blockers, the outcome, and the state | Computed on request from existing records (`evaluate()`); not stored |
| **Period result** | The evaluation frozen when a period closes, for history and trends | `standard_work_results` (slice 3) |
| **Exception** | "I cannot complete this", with a reason code and note, acknowledged and resolved separately (as D-APP-48) | `standard_work_exceptions` (slice 2) |
| **Training record** | A person has read a procedure version (and watched its video) | `standard_work_training` (slice 4) |

States, in order: **not assigned** (nobody owns it: shown to administrators), **nothing due**, **done** (every item has evidence), **in progress** (some items done, due time not passed), **overdue** (due time passed with items not done), **blocked** (an item cannot be done because of something outside the person's control, named with its link). A stale source is a blocker, not a pass.

## 4. Pilot responsibilities

### 4.1 Collections follow-up (daily, collector, due 5:00 PM)

- **Items:** past-due accounts the person owns whose next action is due today or earlier, and accounts reopened by a broken promise.
- **Activity evidence:** an attempt recorded today on the account, or a new plan recorded today that moves the next action to a later date. A plan that only re-states today's action is not evidence. No checkbox.
- **Outcome (separate):** promises from this person's attempts judged on Frazer's newest list: kept, broken, not yet judged. Never attributed beyond that.
- **Blockers:** Frazer's customer-balance list older than the performing definition's freshness limit (payments since then are unknown); an open escalation on one of the accounts that nobody has acknowledged.
- **Link:** Collections, and each account page.

### 4.2 Vehicle preparation and shop readiness (daily, shop lead, due 10:00 AM)

- **Items:** each car on the Top 5.
- **Activity evidence:** the car has an open next action with an owner that is not past due. A critical action counts only once a result is recorded or it is still in date. Free Top 5 places while cars are in progress are an item too.
- **Outcome (separate):** cars that reached Frontline ready in the last 7 days (status history).
- **Blockers:** parts still outstanding (with expected dates, or none recorded), a critical action reported delayed, a car waiting for readiness approval.
- **Link:** Shop Readiness.

### 4.3 Advertisement verification and removal (weekly verification, due Friday 12:00 PM; removal event-driven, due the same day)

- **Items:** every active listing not verified in the last 7 days; every listing whose car is rented, sold or closed (must come down).
- **Activity evidence:** "Checked today" (a verification event) within 7 days; "Mark removed" for a car that has gone. No checkbox.
- **Outcome (separate):** Frontline ready cars with no active listing (ready, not advertised), and listings still up for a car that has gone.
- **Blockers:** a listing with no link to check.
- **Link:** Listings.

## 5. Home screen

My actions stays the one home for assigned work. It gains a **My standard work** section above the existing questions: one card per responsibility the person owns, with its state, the items still to do (each linked), blockers, the outcome line, **How to do this** (the procedure) and **If you can't** (the backup and the person to tell). Responsibilities where the person is the backup are listed separately as "Backing up", so cover is visible before it is needed. Administrators also see unassigned responsibilities.

## 6. Escalation and exceptions (slice 2)

"I can't complete this" records a reason code (absent, waiting on a supplier, waiting on a decision, source stale, other) and a note. It appears at once on the backup's and the escalation contact's home screens. Acknowledging records who saw it and never clears it; resolving needs a note (the D-APP-48 pattern). A responsibility overdue past a grace period escalates by itself to the escalation contact. Existing account-level escalations (collections) and critical-action results stay where they are and are linked, not copied.

## 7. History and revision

Assignment changes and procedure versions are insert-only from slice 1. Period results (slice 3) are written when a period closes: at the first evaluation after its due time, or by a scheduled command, so completion history survives later changes to the underlying records.

## 8. Training

Each procedure has a printable page (no navigation, large type, version and date in the footer) and an optional video link. Slice 4 records that a person has read a version, and flags people assigned to a responsibility whose procedure changed since they last read it.

## 9. Future AI analysis (permission-controlled)

Data is kept structured so that recurring failures, management burden and improvement opportunities can be analysed later without free-text mining or new collection:

- Period results carry the responsibility key, period, state, item counts and reason codes. They hold no customer names or amounts.
- Exceptions carry a reason code plus a note; the note is classified as internal text.
- Every record names its source table and identifier, so analysis can be traced back.
- Access follows the same roles as the pages. An analysis export (later slice) is administrator-only, de-identified by default, logged, and never sent outside the business without Drew's authorization.

## 10. Implementation slices

| Slice | Content | Migration |
|---|---|---|
| **SW-1** | Registry with the three pilots; assignments (person, backup, escalation contact, due time) and procedure versions, insert-only; evidence-based evaluation; My standard work on My actions; administrator page; printable procedure | `sw01` |
| SW-2 | "I can't complete this" exceptions with acknowledgment and resolution; automatic escalation after a grace period; manager view of all responsibilities by person | yes |
| SW-3 | Period results (completion history), trend by responsibility, reopen of unsupported closures | yes |
| SW-4 | Training: read and acknowledged versions, procedure-changed flags, printable packet per role | yes |
| SW-5 | More responsibilities: daily Frazer export, purchase review, monthly preparation steps, critical-action categories (D-APP-46) | as needed |
| SW-6 | Permission-controlled analysis export for recurring failures and management burden | no |

## 11. Minimum deployable version (D-APP-61, 2026-12-18)

Leader Standard Work and Daily Management is a primary priority alongside financial visibility. Astra-Lean owns the comprehensive design and acceptance criteria; where theirs differ from this section, theirs win and the difference is recorded in the decision register. Releases LSW-1 to LSW-4 are planned in the private `LSW_MVP_PLAN.md`.

**LSW-1 (no migration):**

- **My Day** (`/my-day/`, everyone signed in) lists, in order: Overdue, Due today, Blocking, Vehicle questions, Coming up (seven days), and Done today with the record that closed each item.
  - Every entry links to the page where the work is done. It is built only from the person's own standard work cards and My actions lists, so permissions are inherited.
  - The page is read-only. It is first in both menus; the employee home setting (`EMPLOYEE_HOME`) is unchanged.
- **Management board** (`/standard-work/board`, administrators, read-only): every responsibility evaluated against the records, assigned or not. The per-owner ones appear once per person with open items. Ordered overdue, in progress, not assigned, nothing due, done. Nobody is scored.
- **Three responsibilities checked from records production already has** (provisional criteria, D-APP-61 Q4):
  - **Frazer exports current** (daily 9:00 AM, administrator): each list confirmed within the Frazer helper's 30-hour freshness window, by an upload or a helper run that checked the file.
  - **Purchase review** (daily 4:00 PM, administrator): no purchase pending for 2 days or more. A review recorded today is done evidence; the backlog is the outcome.
  - **Monthly Review questions** (daily 5:00 PM, per owner): each question the person owns due today or earlier has their own event today. Another person's note is not their evidence.

  Administrator-only sources refuse a non-administrator assignment.

## 12. LSW-2: employees design their own standard work (D-APP-61, Drew's decisions of 2026-12-18)

- **My Responsibilities** (`/my-responsibilities/`, everyone): what is assigned to me, labelled **Proposed by management** or **Official**; my answer ("Looks right" for a proposal, "I accept this assignment" for an official one, or concerns); my suggestions with their status and management's answers; unplanned work; days away. Proposing a responsibility and accepting an official assignment are separate acts.
- **Suggestions** (`lsw_proposals`, insert-only revisions and events): thirteen kinds (new responsibility, change, frequency or timing, duration, dependency, resources, eliminate, automate, recurring unplanned work, missing from my schedule, support needed, problem, idea), each optionally tied to a responsibility, with optional frequency, timing, minutes, dependencies and resources. The author sees only their own; administrators see all.
- **Management's answers** (`/standard-work/feedback/`): acknowledge (not a decision), ask a question, approve, not approve (explanation required), defer (reason and return date required). A different administrator decides an administrator's own suggestion. Approval is agreement only: a responsibility becomes official when assigned and accepted.
- **Management standard work:** "Answer employees' suggestions" (administrators, daily, 4 PM): each suggestion gets a decision or a question within 2 workdays. An acknowledgement does not stop the clock. Until it is assigned, it appears on every administrator's My Day. Employees see on My Day what they are waiting on management for, and for how long.
- **Unplanned work** (`lsw_unplanned_work`): what, minutes, kind, optionally why and whether it keeps happening; summed by kind for management. Not scored.
- **Proposed assignments:** `standard_work_assignments.provisional`. A proposal may name someone without an account or the access the work needs; it is saved with warnings rather than refused. An official assignment keeps every check.
- **Workdays, absences:** nothing is due or becomes overdue by the clock on a day that is not a workday (business calendar). Purchase review and suggestion response count workdays. While a person is away, their backup covers (the card moves to the backup's My Day); the board says when nobody covers.
- **Completion logic (item 8):** a note alone never completes a Monthly Review question. It counts when resolved, when the next-action date is moved forward together with a note (documented progress), or when an administrator other than the owner moves the date (approved deferral). A question with a future date needs nothing today.
- **Frazer exports** can be owned by the office (not only an administrator): the work is running the helper; a non-administrator's links go to the procedure page.

## 13. Independent LSW release and the merge revision (D-APP-62/63)

LSW ships on its own from production's version (`main`, schema `mp01`) on `feature/lsw-release`, without the rest of the
development line.

- **One migration, `lsw00` (from `mp01`),** creates exactly what `sw01` and `lsw01` create: the two standard work tables,
  the six LSW tables and `standard_work_assignments.provisional`. Downgrade refuses while any of them holds rows.
- **Each object is created only if missing,** in `lsw00`, `sw01` and `lsw01` alike. On the development line, the merge
  revision `lswm1` (from `lsw01` and `lsw00`) joins the two, so a production database that ran `lsw00` later upgrades
  through the development line unchanged, keeping its records. `tests/test_lsw_release.py` checks the files; the PostgreSQL
  rehearsal compares the resulting schemas (69 columns, 27 indexes) and runs the release on a restored production backup.
- **Dormant responsibilities:** a responsibility lists the modules its rule reads (`requires`). Where they are absent
  (collections, shop readiness, advertisement checks before their modules ship), it is not listed, evaluated or assignable.
  Frazer exports, purchase review, Monthly Review questions and answering suggestions need only production's modules.
- **Calendar:** the release uses production's built-in business calendar (weekends and holidays). The saved-calendar
  dependency (`_CAL`) is a development-line feature.

## 14. LSW-3: Help Build Your Workday, the pilot, operating days, reviewed import (D-APP-63, 2026-12-18)

**Help Build Your Workday** (`/my-responsibilities/workday/`, `app/services/workday_service.py`). Everyone answers it,
Drew and Steve included.
- Ten questions, one per page, built for a phone: every morning; throughout the day; before leaving; weekly; monthly;
  unexpected work; what they wait on; what they remind others about; what management could do; what could be eliminated
  or automated.
- An answer is a list of short items, spoken (the keyboard's microphone) or typed. Chips replace typing for roughly how
  long, whether the work is needed / could be eliminated / could be automated (asked before anything is standardized),
  whether management knows they do it, and who they wait on or remind. "Nothing for this one" is an answer.
- Saved item by item: stop and return on any device. The first visit to My Responsibilities opens the start page;
  "Not now" is respected, and a card keeps it one tap away. New Purchase stays one tap away throughout.
- **Send to management** creates one suggestion of kind `workday` (generated proposed standard work: the items by
  question, times, eliminate/automate flags, work management may not know about, planned minutes per working day). A
  later send adds a revision to the same suggestion, so history is kept and the normal 2-workday clock applies. It never
  creates or changes an assignment.

**Consolidated review** (`/standard-work/workday-review`, administrators). Built from everyone's current items:
- who has answered and sent, and the planned and unplanned time each described;
- missing responsibilities (recurring work no responsibility covers) and work management may not know about;
- duplicates (the same work described by two or more people; word overlap, to be checked);
- unclear ownership (unassigned, only proposed, official but not accepted, no backup, duplicates, a wait with no person);
- workload (planned minutes per day: daily, weekly / 5, monthly / 21; flagged above 1.5 × median or 8 hours);
- dependencies between people (who waits on or reminds whom; the most-waited-on person may be a constraint);
- elimination and automation opportunities;
- management-created delays (waits on administrators, late answers to suggestions, waiting requests for support).
It assigns nothing and scores nobody.

**Pilot states** (every responsibility, for the person evaluated): Unassigned · Proposed · Accepted · Blocked · Overdue ·
Completed and verified.
- Overdue, Blocked, Accepted and Completed and verified need an **official** assignment the person has **accepted**.
  Agreeing with a proposal is not acceptance. For per-owner work (Monthly Review questions), each owner accepts their part.
- Until then the work is Proposed (or Unassigned), shown on My Day under "Not yet accepted" with "past due for the
  business" where it applies, and never counted as overdue.
- **Business exceptions** (a late item, whoever owns it) are shown on the board whatever the state.
- Completed and verified means every item is closed by its record (the evidence rules), never a tick.

**The pilot** (`/standard-work/pilot`): an administrator sets a two-week window (one to eight weeks; one at a time, earlier
windows kept). The board and My Day show it with its purpose: to evaluate and improve the operating system, not to score
anyone. The pilot review counts, within the window, suggestions and decisions, late answers, accepted assignments and
concerns, procedure revisions, unplanned work by kind, and the onboarding findings.

**Operating days** (`/standard-work/schedule`): the business's operating days (default Monday to Friday; Saturday or any day
can be added) and, optionally, a person's own working days. Holidays come from the business calendar. On a day the business
is open but the person is not scheduled, the backup covers (as for a day away). The suggestion clock counts operating days.
The accounting close calendar (Monthly Review workday numbers) is separate and unchanged.

**Reviewed import from the preview** (`app/scripts/lsw_import.py`, `app/services/lsw_transfer_service.py`):
`plan` reads the preview's store file and this database and reports exactly what would be written (nothing is written);
`apply` needs the file's SHA-256 from the reviewed plan and the approver's name, writes in one transaction, and records the
import (`lsw_imports`) so a file is never imported twice. Only LSW records; authors and timestamps kept; people matched by
username, and the import refuses if anyone is missing (accounts are never created); proposed assignments only on request
and they stay proposed; official assignments never created; used suggestion numbers renumbered and listed.

**Migration `lsw02`** (from `lswm1`): `lsw_workday_items`, `lsw_workday_marks`, `lsw_schedules`, `lsw_pilots`,
`lsw_imports`. Downgrade refuses while any holds rows.

## 15. Escalation (LSW-3) and two-person procedure approval (LSW-4) (D-APP-63)

**Escalation.** Accepted work that is **blocked**, or **overdue** by 2 hours or more (or with an item already late), goes to
the person the assignment names to tell: it appears on their My Day under "Escalated to you" and on the board as
"Escalated to …". Work nobody has accepted never escalates to a person; it stays a business exception on the board for
management. Derived from the records each time (nothing stored); 2 hours is provisional.

**Two-person procedure approval.** An administrator's revision of a procedure is saved as *pending*. It takes effect only
when a **different** administrator approves it; until then everyone sees the version in force. Rejecting needs a reason
(at least 10 characters), shown on the procedure page. One pending revision per responsibility at a time; version numbers
are never reused. A revision waiting 2 or more operating days becomes an item of the other administrators' management
standard work ("Answer employees' suggestions"). Migration `lsw03` adds the approval columns; revisions saved before it
stay in force, recorded as approved by their author when saved.

## 16. Historical preservation and test safety (D-APP-65, 2026-12-19)

- **XR-01: the history of a measure's definition (Astra-Lean X-matrix readiness, accepted by Drew).** Every time an administrator switches the performing definition, a row is appended to `performing_definition_activations` in the same transaction. The row holds the previous and chosen definition, who chose it, the server time, the effective time and an optional decision reference. The definition row keeps only the current pointer.
  - Re-choosing the definition already in use records nothing, so a retry never counts twice.
  - Migration `xr01` starts the history with one "known_from" row for the definition in use when it runs. Nothing earlier is guessed.
  - `performing_service.governing(db, when)` answers which rule was in force at a past date. It returns unknown before the first recorded activation. `performance().governed` classifies each list under the rule in force then, beside the restated trend.
  - Nothing is asked of anyone: no field, tap or report is added.
- **The test suite refuses production and the preview** (permanent). `tests/db_guard.py` runs before the application is imported, and again after the application has read its settings. The suite exits with an explanation (exit 4) when either of these holds:
  - a database setting names a protected database (`rto_accounting*`, `rto_live*`, prod, preview), or points at the production port 5432;
  - storage points into production or preview storage, or the preview's own settings are loaded in the shell.

  Tests that read the real clock and need an operating day use the `open_every_day` fixture. On a weekend (found on Saturday 19 Dec) they otherwise see a closed day.

## 17. January finance routines in the pilot (D-APP-67, D-APP-70, 2026-12-19)

Drew added three finance responsibilities to the pilot on 2026-12-19. They are catalog entries only. They read records the app already keeps: the Monthly Review source records and the Frazer exports. **No new table and no amounts are entered.**

- **End-of-day cash count** (`cash_count`, daily 5:30 PM, general manager; backup proposed: collections).
  - The count stays on paper: two people count and sign, and the sheet is filed.
  - One tap, **Count done and sheet filed**, records a Monthly Review "Cash counts" source record. It covers today and any **closed** days since the business's previous **operating** day (`cash_count_start`, CQ-013). Closed means not in the saved operating days (Saturday counts when it is set), or a holiday. A person's own day off never closes a trading day, and a count never reaches back before the 1st of the month. Only the assigned person, their backup or an administrator can press it.
  - **A missed workday is never covered later.** It stays a gap on the board and in the Monthly Review.
  - Nothing is due before 1 Jan 2027.
- **Weekly money check** (`weekly_money_check`, Monday 12:00 PM, administrator).
  - Done when "Bank statements" source records cover every day of the previous week.
  - The first check is Mon 11 Jan 2027 and covers 1–10 Jan.
  - The match itself is prepared outside the app (J2) until the finance release.
- **Month-end capture** (`month_end_capture`, monthly, due 5:30 PM on the month's **last operating day**, general manager).
  - Done when all three Frazer exports were confirmed after closing on the last operating day (from 3:00 PM, provisional, until trading resumes at the start of the next operating day) and that day's cash count is recorded. With Saturdays open, January 2027 ends on Sat 30 Jan and December's window closes at the start of Sat 2 Jan (CQ-015, SAT-01). An export taken after trading resumed never counts; it says so and needs a person's review. The check stays shown until the next accounting workday. The accounting close deadlines (BD1–BD10) are unchanged.
  - If missing, it is late on the next workday. After that it is a recorded miss, not a permanent overdue.
  - **When an export was taken (CQ-007, CQ-009): one rule, `extraction_verdict()`.** Arrival time never counts. The evidence is the cutoff stated on the upload, or in the newest Frazer Intake note that states one (a correction supersedes the original; the original is never changed), or the file time recorded by an Update RTO Records run (stored, identical duplicate or carried). It counts only when it is:
    - one complete, real date and time: `YYYY-MM-DD HH:MM`, optionally with seconds, a `T`, and `Central`/`CT`, `Z` or an offset such as `-06:00` (converted). Without a zone, a typed time is Central and a helper time is UTC. Nothing is truncated or guessed; trailing text, other formats, impossible dates or offsets and Central times inside a daylight-saving change are not evidence;
    - no later than the file was received, and not in the future;
    - on the declared export date, when one was declared;
    - inside the closing window.

    Anything else leaves the export open and says why. One valid piece of evidence is enough.
  - The 31 Dec 2026 capture is checked on Mon 4 Jan 2027. That count was on paper before the release. An administrator records it in the Monthly Review (December, Cash counts, covering 31 Dec), and the item then shows done.
  - The paper sheets (lot walk, unpaid bills, deals, floor plan) are checked by their verifiers, not by the app.
