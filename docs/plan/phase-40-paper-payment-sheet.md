# Phase 40 — The paper payment sheet reaches the platform

## Status: ☑ done

## Goal
Asked for (2026-09-10): *"the payment sheet mobile tool should allow one to capture the
physical payment sheet filled in the attendees just like the attendance sheet."*

REP-03 had two routes to a payment sheet, and neither was the one the paper takes.
Finance could build a sheet from a committed attendance session, and phase 39 let an
officer file one typed on a handset. But the record that actually exists at a venue is
a printed page with names, amounts, account numbers and signatures on it — and until
now that page could only reach the platform by somebody retyping it, on a 5-inch
screen, next to the people waiting to be paid.

So REP-03 gets MON-04's paper path: photograph the sheet, hand it in, and finance
transcribes it beside the image with Tier-B assistance. Mobile's role ends at the
photograph, for the same reason it does on an attendance sheet and a stronger version
of it — a page of bank details is the last thing to type at a venue.

**Two decisions were the user's and were asked before building:**

1. **Tier B reads this sheet too.** The alternative — human transcription only —
   was recommended on the grounds that one misread NUBAN digit pays a stranger, and
   phase 23 measured the placeholder VLM reporting confidence 1.00 on cells it read
   wrong. The user chose AI assistance, so the deterministic validators carry the
   weight instead of confidence, and the row-by-row human review is the backstop.
2. **The photograph replaces the typing.** `payees` stays required on the
   `rep03_payment` form, because — exactly as with MON-04 — the paper path is a
   *second route to the record* rather than a variant of the form. No schema change.

## Requirement IDs
**W-REP-014** (new — the paper leg: extract, transcribe, commit, matched against
attendance), **M-REP-009** (new — the capture tool), **FR-M-055** (new); sync contract
**§7.14** (new); ADD-REP v1.6; SRD-M M-MON04-030 amended; W-REP-006 and W-REP-013
extended to the new route.

## Depends on
Phases 21 (REP-03, masking, the PII audit class), 23 (the Tier-B pipeline this
mirrors), 39 (the activity anchor and the attendance-matching control), mobile 20.1
(the capture screen with gallery, preview, rotate, crop).

## Tasks
- [x] `reporting.enums`: `PaymentExtractState`, `PaymentExtractFlagCode`,
      `PAYMENT_EXTRACT_COLUMNS` (8), `PAYMENT_EXTRACT_HEADER_FIELDS` (both totals),
      `PAYMENT_EXTRACT_REQUIRED`, and `PaymentSheetSource.PAPER`
- [x] `reporting.payment_extracts` — the deterministic validators, including the
      naira-total cross-check and the attendance-subset flag
- [x] `PaymentExtract` model + migration `reporting/0007_payment_extract`
- [x] `PaymentExtractService`: park / list / get / digitize / _collect / save_review /
      commit / reject, with row-level masking for a `manage_reports` reader
- [x] Endpoints: `POST /payment-sheets` (device), `GET /payment-extracts`,
      `GET|PATCH /payment-extracts/{id}`, `…/digitize`, `…/commit`, `…/reject`
- [x] Commit runs W-REP-013's matcher, so the paper route reaches the same three
      outcomes (draft · rejected · held)
- [x] Golden fixture `tests/golden/payment_extraction/simulated_extraction.json` —
      six rows, each pinning one documented failure mode
- [x] Web: `PaymentExtractReview` (image left, rows right, both totals with a running
      sum, per-row and per-flag visits, commit that says why it is disabled) and the
      pending-paper queue above the sheet list
- [x] Mobile: a "Paid on a paper sheet?" card on REP-03; the capture screen
      generalised to `SheetCaptureScreen` with a `parkPath`; the queue and uploader
      routed per sheet kind
- [x] Docs: this file, overview row 40, contract §7.14, ADD-REP v1.6, SRD-M, FRD-M
- [x] `make test` (1606 → 1630), `make lint`, `make lint-imports` (17 kept),
      `make openapi`, `make fe-test` (155 → 158), `flutter test` (874 → 878),
      `flutter analyze` clean, ARB parity, both licence audits clean

## Acceptance
- [x] A field officer with **no** finance permission and **no** AI tier can hand in a
      photographed sheet, and cannot then read it back
- [x] A community outside the officer's area, a plan row from another community, and a
      missing community are each refused; a deferred community is refused with the fix
      named (unlike a field report, a payment sheet needs attendance that can exist)
- [x] The **naira total** flags an amount misread in a row that is otherwise entirely
      valid — the case no format rule can catch. The fixture's `45,000` for `4,500`
      makes the rows sum to ₦63,000 against a stated ₦22,500
- [x] The validators flag a 9-digit NUBAN, a payee absent from the attendance, the
      same person and account twice, and an illegible amount; the row-count flag does
      **not** fire when the count matches
- [x] The subset flags are absent — not "everyone failed" — when the server holds no
      attendance for the activity yet
- [x] A missing name or amount is refused outright; the commit is locked until every
      **row** and every flag is visited; editing a cell counts as visiting it;
      deleting a row re-raises the count flag and the lock re-arms
- [x] Committing produces a `PaymentSheet(source=paper)` whose payees are matched
      against the activity's attendance — `draft` when they match, `rejected` with the
      rows named when they do not, **held** when the attendance has not arrived
- [x] With Tier B off, `digitize` answers `SERVICE_UNAVAILABLE` and hand-typing still
      reaches a real payment sheet
- [x] A `manage_reports` reader sees the transcription with account numbers **and what
      the model read** masked; only finance may review, commit or reject
- [x] A rejected photograph produces no sheet and keeps its reason
- [x] No audit row ever quotes an account number or a phone number

## Notes / decisions log

### The two totals are the point, not the confidence
This is the phase's central design claim, so it is worth stating plainly. On an
attendance sheet the model's failure mode is a wrong name, which a reviewer catches or
a supervisor does. Here it is a wrong digit, and there is nothing downstream to catch
it: the money leaves. Phase 23 measured that the placeholder VLM reports **1.00
confidence on cells it reads wrong**, so a confidence threshold protects nothing.

What does protect is arithmetic the model cannot fake. A payment sheet prints a payee
count and a naira total at the foot of the page, and both are read as header fields:

* the **count** catches a row read twice or skipped;
* the **naira total** catches the error nothing else can. `4,500` read as `45,000` is
  a valid whole number, in a row with a valid NUBAN and a name on the attendance —
  every format rule passes it. Only the sum disagrees.

The review screen therefore shows the running sum beside the stated total, and a
disagreement is an error rather than a hint.

### The paper route does not bypass the attendance control
Phase 39 established that a payment sheet's payees must be on the attendance for its
activity. A second route into `PaymentSheet` that skipped that would not be a feature,
it would be a hole. So `commit` builds the sheet and then runs
`PaymentService._validate_against_session` — the same matcher, the same three outcomes
— and a sheet whose attendance has not arrived is **held** rather than committed
unchecked. The subset rule also surfaces during review as a per-row flag, because a
reviewer holding the photograph is exactly the person who can tell a misread name from
somebody who should not be on the sheet.

### `source = paper`, not `field`
A third value rather than reusing `field`. Two reasons, both practical: there is no
`workflow.Submission` behind a photographed sheet to mirror a verdict onto (so
`_advance_field_submission` correctly does nothing), and a reviewer's eye stood between
the page and the record — which is exactly the distinction worth being able to query
when somebody asks how accurate the paper route is.

### Masking covers what the model read, too
A `manage_reports` reader gets the transcription with `account_number` and `phone`
masked — **including `extracted`**, the frozen value the model produced. Masking the
live value and leaving the model's original beside it would be a masking layer with a
hole in the middle of it.

### The validators are duplicated across a module boundary, deliberately
`reporting/payment_extracts.py` repeats roughly forty lines of grid mechanics from
`monitoring/extracts.py` — `flag_id`, `value_of`, `confidence_of`, the flag shape. A
module's non-`services` files are private (W-BE-001), so importing the monitoring
version is not available, and hoisting the shipped Tier-B attendance validators into
`common/` to serve a second caller is a larger change than the duplication saves.
What *is* shared is shared properly: `LOW_CONFIDENCE_THRESHOLD` comes from
`monitoring.enums`, which is public.

### Found by testing it
**A PATCH that did not mention the rows wiped the grid.** `rows` was declared
`required=False, default=list`, so an omitted `rows` arrived as `[]` and the service
could not tell it from "delete every row" — a client correcting only the sheet's stated
total would have deleted who gets paid. The default is gone: absent now means "not
talking about the rows", an explicit `[]` still means what it says, and
`test_a_patch_that_does_not_mention_the_rows_leaves_them_alone` pins both.

**Deleting a row re-arms the lock, which is correct and surprised the test first.**
Removing a duplicate makes the stated count disagree with the rows, raising a fresh
`ROW_COUNT_MISMATCH` nobody has visited — so the commit refuses until the reviewer
looks at it. A test that visited flags *before* the deletion failed, and the fix was to
visit after, not to weaken the rule.

**The empty state was still talking about attendance.** The generalised capture screen
kept MON-04's copy, which promises "a reviewer will type it in" — and for a payment
sheet that reviewer is specifically finance. Caught by a widget test looking for the
wrong words; `emptyBodyOverride` is why the first thing a worker reads is now about the
sheet in their hand.

### Left deliberately
**One photograph per sheet.** A multi-page register still means multiple parked sheets,
as it does for attendance (the user chose this in phase 39 and nothing here changes it).
**No `stated_amount` on the typed field leg** — a worker typing payees is not reading a
printed total off a page, so the cross-check has nothing to compare against there.
**The class names `AttendanceSheetQueue` / `AttendanceSheetUploader` now understate
what they do** (both kinds of sheet ride them). Renaming across eleven files mid-feature
would be churn in a review about something else; the docstrings say so instead.
