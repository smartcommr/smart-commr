# Phase 39 — Attendance anchored to its activity; REP-03 gains a field leg

## Status: ☑ done

## Goal
Asked for (2026-09-09) from the field's own practice. Three things, and they are one
thing:

1. **An attendance sheet says which activity it is a sheet *for*.** MON-04 v1 carried
   a free-text `activity_title` and nothing else, so every downstream question about
   "the attendance for this activity" was answered by inference — same community,
   overlapping dates, similar words. The session header now asks the question REP-05
   has asked since phase 35, with the same three answers and the same option list:
   an Action Plan row, a Transition Road Map row, or an activity nobody planned.
2. **That attendance reaches the Activity Report, and prints as a table.** An
   anchored session is pre-selected in the MOV picker and its attendees print as a
   seven-column table in the Word and PDF exports. "Attendance session: Community
   dialogue — 2026-08-04" verifies nothing; the people who were there is the evidence.
3. **The payment sheet reaches the handset, and is validated against that
   attendance.** REP-03 was web-only and correct by construction: finance picked a
   committed session and the sheet was prefilled from its attendees. A worker at the
   venue has the opposite problem, so the server does the checking — **every payee
   must be on the attendance for that activity, and there may not be more payees than
   attendees.**

The photographed-sheet path (§7.7) and the Tier-B transcription pipeline already
existed; all they were missing was the anchor. It now travels with the photograph.

## Requirement IDs
**W-MON-04-040** (new — the activity anchor on MON-04, carried by all three capture
paths), **W-REP-013** (new — REP-03's field leg, held on attendance), **M-REP-008**
(new — the payment-sheet capture tool), **FR-M-054** (new); MON-04 v1 → **v2**;
`activity.v2` → **`activity.v3`**; W-REP-006 amended (a field sheet is checked before
it can be finalized); W-REP-010 amended (a cited attendance sheet prints its
attendees); sync contract **§7.1** revised, **§7.7** revised, **§7.13** (new);
rendering corpus 21 → 23; ADD-REP v1.5.

## Depends on
Phases 17 (attendance models), 20–21 (REP-03, the evidence picker), 23 (the Tier-B
paper path), 35 (`register_ingest_handler` / `register_surface_owner`, the plan-row
picker on the handset), 38 (the roll-ups the activity report feeds).

## Tasks
- [x] `monitoring`: `ActivitySource` enum; `activity_source` + `activity_row_id` on
      `AttendanceSession` and `AttendanceExtract` (migration 0006, default `unplanned`
      as the backfill); `resolve_activity_anchor`; `MonitoringFactsService.activity_row`
      / `.transition_row_options` / `.activity_row_options`; `AttendanceService.activity_rows`
      / `.sessions_for_activity`; `attendance_facts(session_ids=)`; `name_key` /
      `phone_key` beside `dedup_key`
- [x] `monitoring`: `ingest_attendance_anchor` registered as an ingest handler (no
      surface owner) so a foreign plan row is refused at push; the materializer and
      `park`/`request`/`commit` copy the anchor; `_announce_session` publishes
      `attendance.session_committed`; serializers + `GET …/attendance-sessions/activity-rows`
- [x] `forms_engine`: `_activity_session_fields()` shared by MON-04 v2 and REP-03;
      `MON04_ATTENDANCE_V2` + `MON04_RENDER_V2` (only the `session` section forks);
      `REP03_PAYMENT` v1; golden fixtures `mon04_attendance.v2.json`,
      `rep03_payment.v1.json` (v1 byte-identical)
- [x] `reporting`: `ActivityFactsBuilder` → `activity.v3` (anchored sessions beat the
      window; `meta.anchor.mode`); `_evidence(anchored_ids=, with_rosters=)`;
      `_seed_anchored_evidence`; `_printable_attendee`; the MOV attendee table in
      `report_render.py` and `report.html`
- [x] `workflow`: `advance_owned_submission` accepts `REJECTED` (a reason required);
      the `_INGEST_HANDLERS` comment covers both kinds of handler
- [x] `reporting`: `PaymentSheetStatus` += `awaiting_attendance` / `rejected`;
      `PaymentSheetSource`; `PaymentSheet.attendance_session_id` nullable-unique,
      `source`, `submission_id`, the anchor pair, `validation` (migration 0006)
- [x] `reporting`: `payment_checks` (payload rules), `payment_matching` (the subset and
      ceiling rules), `payment_ingest` (the three routes + the event subscriber);
      `PaymentService._validate_against_session` / `revalidate` / `_sheets_awaiting` /
      the state gates; `POST /api/v1/payments/<id>/revalidate`
- [x] Web: the shared `ActivityAnchorFields` picker on both attendance forms, the
      anchor in the session list and detail; the anchored badge and the expandable
      attendee table in the evidence picker; `meta.anchor` in the facts panel; the
      payment list's two new tabs and source badge; the sheet page's validation panel
      and "Re-check against attendance"
- [x] `ai_gateway.vision`: page-corner detection and a perspective warp ahead of the
      CLAHE pass, refused unless the candidate sits on a darker surface;
      `notes["page_detected"]`; `test_page_detection.py`
- [x] Mobile (phase 20.1): gallery selection beside the camera, and a review step —
      preview, rotate, crop, "sharpen for reading" — before a sheet is queued
- [x] Mobile: MON-04 moves to **Reporting** (`ToolDef.categoryOverride`); REP-03 added;
      `PlanRowCard` lifted out of `ReportingAugmentation` and shared by all three tools;
      `MonitoringAugmentation` gains the anchor; the paper path carries it;
      `PaymentAugmentation` + `AttendanceSourceRepository` (prefill from the attendance
      this device captured); corpus re-vendored (23), bundled seed regenerated
- [x] Docs: this file, overview row 39, sync contract §7.1/§7.7/§7.13, ADD-REP v1.5,
      SRD-M M-MON04-010 + M-REP-008, SRD-W W-MON-04-040 + W-REP-013, FRD-M FR-M-054,
      the corpus README
- [x] `make test` (1504 → 1606), `make lint`, `make lint-imports` (17 kept),
      `make coverage` (86.55 %; monitoring 90.5 %, reporting 89.8 %), `make openapi`,
      `make fe-test` (137 → 155), `make fe-bundle` (177 KB of 300),
      `flutter test` (842 → 859), `flutter analyze` clean, ARB parity

## Acceptance
- [x] A session anchors to a MOB-08 row, a MOB-18 row, or nothing; `unplanned` is the
      default **and** the backfill, and a stray row id on an unplanned session is
      dropped rather than stored
- [x] A plan row that does not resolve, or belongs to **another community**, is refused
      — at **push**, as one `rejected` record with `path: activity_source_id`, leaving
      no row behind; a v1 payload still lands and reads as `unplanned`
- [x] The anchor survives the paper path: parked with the photograph, committed with
      the session, and `POST /api/v1/attendance-sheets` carries it
- [x] `sessions_for_activity` matches a planned activity **by row id, with no date
      window**, and an unplanned one by community + normalized title + overlap
- [x] An anchored session counts toward its Activity Report's GESI block even when it
      falls outside the activity's dates; a session in the window naming another
      activity does not; a planned activity with no anchored session keeps the v2
      inference, and `meta.anchor.mode` says which route was taken
- [x] An anchored session is pre-selected in the MOV picker, credited to "Platform",
      and an author's **deliberately empty** selection survives every regeneration
- [x] An approved Activity Report's Word export prints the cited sheet's attendees as
      a table; the PDF context carries the same rows; only attendance gets a roster
- [x] A field payment sheet whose payees are on the attendance lands as `draft` with
      every row linked; one naming somebody who was not there is **rejected, naming
      the rows**, and nothing is written; more payees than attendees is refused on
      arithmetic alone; an ambiguous name is refused rather than guessed; one attendee
      can back only one payee row
- [x] A sheet filed before its attendance is **held**, and the session's commit flips
      it to `draft` — or to `rejected` with the reasons on the sheet and the verdict in
      the worker's `/sync/inbox` outcomes
- [x] Two held sheets coexist (nullable-unique); a session that already has a sheet is
      refused; a replayed batch never files a second disbursement record
- [x] A field sheet never reaches the generic review queue and `review()` refuses it;
      the officer who filed it cannot read it; no audit row quotes an account number
- [x] `finalize` refuses a held or rejected sheet; finance's first edit claims the
      record and finalizing approves it; `revalidate` is finance-only and recovers a
      rejected sheet to `draft` while its submission stays `rejected`
- [x] A broken subscriber never stops a session committing
- [x] Walked end to end against the running dev stack (real Postgres, the seeded demo
      project, `field@commr.local` filing and `demo@commr.local` committing): an
      anchored session, `sessions_for_activity` finding it with its roster, a matching
      sheet landing as `draft` with rows linked, a payee who was not there refused as
      `PAYEE_NOT_ON_ATTENDANCE` at `payees/1/full_name` with nothing written, the
      ceiling refused on arithmetic, an ambiguous name refused, a held sheet flipping
      to `draft` when its session committed, and a held sheet that the attendance did
      not cover reaching the device as `PAYEES_NOT_ON_ATTENDANCE` with the name in the
      reason. Two message-grammar defects were found this way and fixed ("1 attendees",
      and one unmatched payee reading "X are not on the attendance sheet")

## Notes / decisions log

### Four decisions taken with eHA's brief in hand (2026-09-09)
Asked and answered before the build, because each one changes the shape rather than
the details:

1. **A sheet filed before its attendance is held, not refused.** The two uploads race
   each other — a paper sheet still in Tier-B review, another device's capture — and
   making a worker re-file over the order they happened to complete in is punishing
   them for it. So `awaiting_attendance`, validated automatically when the session
   commits. The cost is a state finance can see and act on; the alternative was a
   re-file for something that resolves itself in minutes.
2. **A payee who was not there is a rejection, naming the rows.** Not a flag for
   finance to resolve: a sheet paying somebody who never attended is the failure this
   whole leg exists to prevent, and the only person who can say what really happened
   is the worker who was there.
3. **Name + phone first, then a unique name.** The phone is the attendance sheet's own
   tie-breaker (`dedup_key`), and a payee often carries no phone at all. A name
   matching two unclaimed attendees is refused as ambiguous rather than guessed —
   paying the wrong Musa Yusuf is not a mistake a retry fixes.
4. **The handset prefills payees from the attendance it captured.** The names then
   match byte-for-byte, which is the difference between a sheet that passes and one
   rejected over a spelling.

### `rep03_payment` is surface-owned, not materialized
A materializer runs only from `_finalize_transition` on APPROVED — i.e. after a
supervisor approves the record in the generic queue. That cannot express any of the
three routes: it cannot hold, it cannot refuse post-push, and it would put bank
details in front of reviewers who are not finance. So REP-03 registers an **ingest
handler** (the refusal is the record's own `rejected` result inside its savepoint) and
a **surface owner** — the payments tool — which hides it from the queue, makes
`review()` refuse it, and gives finance `advance_owned_submission` for the verdicts.
The §7.12 field-report pattern, with finance's tool as the surface instead of the
Studio.

### MON-04's anchor check is an ingest handler with no surface owner
The two registries are independent and this is the first use that separates them.
MON-04 is still reviewed in the generic queue; the handler exists only because a
materializer cannot reject anything — it runs after approval and returns `None`, so a
session naming a row this server does not hold would be filed against nothing.
Refusing at push costs the worker one correction while they can still make it.

### `attendance.session_committed` is published synchronously, inside the transaction
`common/events.py` says subscribers should enqueue. This one does not, deliberately: a
held payment sheet flipping to `draft` must land with the session or not at all, and
`publish()` already swallows subscriber failures, so a broken subscriber cannot take
the session down with it. The subscriber wraps its own body in a savepoint so a
partial flip cannot survive. Revisit if a second subscriber wants real work done.

### Rejection became a surface verb, and it needs a reason
`advance_owned_submission` previously allowed `under_review` and `approved` only,
because a surface's verdicts were a person's. A held payment sheet's verdict is a
**rule's** — the attendance arrived and does not cover the payees, with nobody in the
room — so `rejected` joins them, and a bare rejection is refused: the worker reads the
reason in their outcomes and re-files. `redo_requested` stays the queue's alone; it
asks for a conversation a surface has no way to hold.

### A recovered sheet reopens; its record does not
`revalidate` on a `rejected` sheet that now matches returns it to `draft`, but the
submission stays `rejected` — that state is terminal in the machine, and reopening it
would promise the worker a second verdict that is not coming.
`validation.recovered_from_rejection` records the asymmetry, and the sheet page says
so in words.

### The roster travels on the facts document
The Word and PDF renderers have no requester, and going back to `monitoring` at render
time would make the printed table depend on who pressed Export. So
`attendance_facts` carries `attendee_rows` on each session and the facts document
holds them, built once with the author's scope. `_printable_attendee` normalizes the
shape (including `sex_label`) so the two exports cannot print two versions of one
sheet. A cited session that has fallen out of the candidate set prints its line
without a table — the same graceful degradation the label snapshot already gives.

### Pre-selection fires once, and never over a person
`_seed_anchored_evidence` writes the evidence override **only when the author has
never chosen** — `_evidence_selection` returns `None` for that and `[]` for a
deliberate none, and the distinction is what makes "cite nothing" survive a
regeneration. It is credited to "Platform" rather than impersonating the author.

### Only the session section of MON-04 forks
`_with_section` derives v2 from v1, so the attendee card list is byte-for-byte v1's by
construction rather than by promise. `mon04_attendance.v1.json` is unchanged and still
published: a record captured under it still validates against it (P-QA-5), and its own
slice tests stay where they are.

### A field sheet keeps the name the worker typed
REP-03's field spec says name and designation come from the session, and for a
web-built sheet they do. A field sheet stores them **as filed** and links the attendee
by `attendee_id` instead: the sheet is a record of what somebody handed in, and quietly
rewriting a name would make it disagree with the paper it was copied from.

### Attendance moved to Reporting on the handset, keeping its code
The tile is under **Reporting** beside the activity report that cites it and the
payment sheet checked against it. `ToolDef.categoryOverride` exists for this: the
workbook code stays `MON-04` because the code is the tool's identity on the wire
(`mon04_attendance`), and renaming it to tidy a grid would break a contract.

### Left deliberately
**No subset check on the handset.** The device holds its own captures; the sheet is
checked against the server's committed session, which may hold rows another device
filed. A handset refusing a payee it cannot see locally would block correct sheets.
**No second-person payment approval** (ADD-REP Open Item 3 is still open); the state
would drop between `draft` and `finalized` as it always would have.
**No "return to the field" verb** for a rejected sheet — the worker re-files, as with a
rejected report (phase 35's note).
**A deferred community is refused for a payment sheet**, unlike a field report: a sheet
must be matched against attendance, which cannot exist for a community the server does
not hold. The refusal names the fix.
**`activity_row_id` stays a soft UUID** — a tracker row lives inside a JSONB array and
has no table to point at, the same reason MOB-08's rows are referenced by id everywhere.

### Found by reviewing it, not by a test
**An ingest handler was one `TypeError` from 500-ing a whole batch.**
`ingest_payment_sheet` passes the payload's `activity_start`/`activity_end` into
`sessions_for_activity`, which compares them against a session's own dates — and a
JSON body carries **strings**, so `date > str` raises. Only one path reached it (an
*unplanned* sheet whose attendance was already committed: a planned sheet matches on
the row id with no window, and a held sheet has no session to compare against), which
is why every test passed. Inside an ingest handler a `TypeError` is not one rejected
record, it is a 500 for the batch — the stalled-outbox shape of 2026-07-30. Fixed by
coercing in `_as_date` at the seam rather than at three call sites, with the test that
would have caught it (`test_an_unplanned_sheet_matches_a_session_that_is_already_there`).

### The page is found on the server, because the phone could not do it cleanly
Asked for after the phase landed (2026-09-09): let a worker pick a sheet already on
the phone, and let them preview and improve it before it goes. The preview, the
rotate, the crop and the "sharpen for reading" toggle are the handset's (mobile phase
20.1). **Automatic page detection is not**, and the reason is a licence rather than a
capability. Every on-device scanner wraps a native edge detector; the mature one wraps
Google's ML Kit, a proprietary binary that would change what an organization inherits
when it builds the app — and the mobile repo's own licence gate says in its docstring
that it cannot see inside a plugin's native half. The Apache-2.0 alternatives were two
years stale or effectively unused.

OpenCV is already here, already in `requirements-ai.txt`, already audited, and already
doing the neighbouring work. So `vision.preprocess` gained page-corner detection and a
perspective warp ahead of the CLAHE pass, and `notes["page_detected"]` records whether
it fired. Two things it buys: the vision encoder stops spending context on the desk
(phase 23 measured 3411 tokens for image and prompt before a single cell, and its
first live run died on truncated JSON), and a photograph taken over the top of a page
stops being a trapezoid — which `deskew` cannot fix, because rotation is not
perspective.

**The detector is conservative in one direction on purpose.** A missed page costs
accuracy; a *wrongly* detected page costs data, because the strongest rectangle on an
attendance sheet is the sheet's own printed table, and cropping to it discards every
row written outside it. A synthetic full-frame sheet did exactly that on the first
attempt — it cropped to the table and lost the signatory printed below the last ruled
line. Area thresholds cannot separate the two cases (a page on a desk can be 40 % of
the frame and a table on a full-frame page 70 %), so what refuses it is a property:
**a page sits on a darker surface, a table is drawn on the page.** The candidate's
interior is compared against a band just outside it, and a boundary with no contrast
across it is not a page edge. `test_page_detection.py` pins the refusals, and the
CLAHE pass now runs *after* detection for the same reason — equalizing tile by tile
lifts the desk to roughly the sheet's brightness and takes the boundary with it.

### The OpenCV path had never been tested in CI
Found while writing the detection tests: `requirements-dev.txt` — the file CI
installs — carried no OpenCV, so every test of the OpenCV branch skipped there. The
deskew shipped in phase 23 has therefore never been exercised by CI, and page
detection would not have been either. `requirements-dev.txt` now pulls
`requirements-ai.txt`, **for tests only**: the tier stays opt-in and out of
`requirements.txt`, because an instance that never enables it must not pay for it
(P-ADR-006). A 60 MB wheel in a CI cache is the wrong thing to save when the
alternative is an unrun guard against losing attendee rows. `make licences` still
clean (OpenCV is Apache-2.0).

### Two ways to make the test suite lie, both hit in one session
Neither is a product fault and both cost real time, so they are written down:

**Two `pytest` runs at once drop each other's database.** Half an hour went into an
apparently catastrophic `1539 errors` that was two concurrent `pytest modules`
invocations racing over `test_smart_commr`. Worth knowing before diagnosing a suite
that passes file-by-file and fails wholesale.

**`manage.py shell` runs in autocommit, so `transaction.savepoint()` rolls back
nothing.** The phase's end-to-end smoke script wrapped each case in a bare savepoint
and announced "the dev database is untouched"; it had in fact committed three
attendance sessions, two payment sheets and two submissions into the dev data. Found
by the next case failing on a leftover (`SESSION_ALREADY_PAID` where a matching
refusal was expected), cleaned up by hand, and the script rewritten to use an explicit
`atomic()` block that raises its way out. Anything meaning to leave a database alone
needs a real transaction, not a savepoint in autocommit.

**Editing a file while `make coverage` runs corrupts its report.** A run reported
`monitoring/services.py` at 52 % (523 of 1489 statements missed) and the total at
83.23 %, under the gate. The file measures 87–90 % on a stable tree: the run had
recorded line numbers against a version of the file that no longer existed by the
time the report was written. The tell is arithmetic — *more* tests had produced
*more* missed statements, which cannot happen — and the fix is to re-run without
touching the tree, not to go hunting for untested branches. Confirmed against a
stashed-baseline run (86 %) before believing either number.
