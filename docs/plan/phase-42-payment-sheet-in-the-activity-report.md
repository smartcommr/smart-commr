# Phase 42 — Both signed sheets in the Activity Report

## Status: ☑ done

## Goal
Asked for (2026-09-15): *"the extracted attendance sheet and payment sheet from an
activity should be included in the activity report on the web"*.

An activity leaves two pieces of signed paper. The register, which says who was there.
And the payment sheet, which says who was paid, how much, and carries their signature
against the amount. Phases 23, 39, 40 and 41 built the capture, the transcription and
the controls for both. Only one of them reaches the report.

**The attendance half landed just before this phase**: a session's photographed register
pages ride the facts document as media ids, resolve to signed thumbnails in the picker
and to embedded data URIs in the exports, and print under the roster table — so a reader
can check the transcription against the handwriting. That work is the pattern this phase
copies wholesale.

**The payment half does not exist.** `PaymentSheet` / `PaymentRow` / `PaymentExtract`
live in `reporting` already, but no facts builder mentions them, no picker offers them
and neither renderer prints them. REP-03 was deliberately kept outside the report
lifecycle as an operational finance record — which is defensible for a *draft* and
indefensible for a **finalized** one: a disbursement record no report can point at
leaves the Activity Report asserting an activity happened while the strongest proof that
it did sits in a tool most of its readers cannot open.

So a finalized payment sheet becomes an ordinary MOV **kind** beside the attendance
session — same picker, same selection storage, same pre-selection on the same activity
anchor, same rendering slot.

## Requirement IDs
**W-REP-015** and **W-REP-015.1** (new, ADD-REP v1.8). Builds on W-REP-010 (v1.5 roster
table), W-REP-006, W-REP-013, W-REP-014 (v1.7 bundles), W-MON-04-040 (the activity
anchor), SAD §7.5 (the review gate).

## Tasks

### Backend — the facts document
- [x] `reporting/facts.py`: `_payment_sheets(...)` — finalized sheets only, anchored by
      `attendance_session_id ∈ anchored_ids` or by `(activity_source, activity_row_id)`;
      returns `payee_rows` from the committed `PaymentRow`s (non-excluded, by position)
      and `sheet_images` as `[{page_number, media_id}]` from `sheet.extract.pages`,
      batched into one query over `PaymentExtractPage`.
- [x] `_evidence(...)` gains `payments`, emitting `kind="payment_sheet"` items.
- [x] `ActivityFactsBuilder` step 4 wires it in; `meta.sources` gains `rep03`;
      `builder_version` → `activity.v4`.

### Backend — selection and rendering
- [x] `_EVIDENCE_KIND_LABELS` gains `payment_sheet`.
- [x] `_printable_payee(row)` beside `_printable_attendee` — one shape both renderers read.
- [x] `_selected_evidence` splices `payee_rows` / `excluded_count` onto the selection.
- [x] `report.html` and `report_render.build_report_docx` print the payee table and its
      caption; the existing photographed-page loops are kind-agnostic and stay unchanged.

### Backend — the audit half of W-REP-006 that is retained
- [x] `evidence_options` records a financial-PII `VIEW` when a payment sheet is offered.
- [x] `export_pdf` / `export_docx` record a financial-PII `EXPORT` when one is cited.
- [x] No audit metadata carries an account number or a phone number.

### Frontend
- [x] `reports/api.ts`: `EvidencePayee`; `EvidenceItem.payee_rows` / `payees` /
      `total_amount` / `excluded_count`.
- [x] `EvidencePicker.tsx`: the `payment_sheet` kind, its caption fragment, and the payee
      table under the existing "Show sheet" expansion in its own scroll container.

### Tests
- [x] A finalized anchored sheet is a candidate and is pre-selected; `draft`,
      `awaiting_attendance` and `rejected` are not offered.
- [x] Word prints the payee table and one picture per payment page; PDF embeds data URIs.
- [x] Excluded rows do not print and the caption counts them.
- [x] A web-entered sheet (no extract) prints its table and no images.
- [x] The audit row exists and contains no account number.
- [x] `("payee_rows" in item) == (item["kind"] == "payment_sheet")`.

## Acceptance
- [x] An Activity Report over an activity with both sheets offers both as MOV, both
      pre-ticked, and prints both — roster, payee table, and every photographed page of
      each — in Word and in PDF.
- [x] A `draft` payment sheet is never offered.
- [x] `make test`, `make lint`, `make lint-imports` pass.

## Notes / decisions log

### The masking rule was suspended deliberately, and it is worth being precise about it
The columns were a product decision and four options were put. The one chosen prints the
payee table **in full and unmasked** — phone, account name, account number and bank
included — to every reader of the report.

Two requirements say the opposite in as many words. W-REP-006: *"account numbers masked
outside the role"*. W-REP-013: *"bank details must not pass in front of reviewers who are
not finance"*. So this is not a gap being filled, it is a control being lifted, and the
SRD was amended (W-REP-015.1) rather than left to disagree with the code.

Three consequences follow mechanically. They are recorded because no later code change
undoes them on its own:

1. **A facts version is a permanent store.** `ReportFacts` is immutable by design
   (`ImmutableFactsError` exists precisely so a stored document cannot be edited under a
   reader). An account number written into facts v3 is in facts v3 for as long as the
   report exists; a v4 that omits it supersedes but does not redact.
2. **The whole facts document already ships to the SPA** through the report detail
   payload, which `FactsPanel` renders. The payee rows therefore reach every reader of
   the report, not only callers of the evidence endpoint. There is no narrower door to
   put them through without changing what `_detail` returns for every template.
3. **`manage_payments` is no longer the boundary for bank details.** `manage_reports`
   now reaches the same data by a second route.

What was kept is the other half of W-REP-006, which the choice does not touch: the
financial-PII **audit class**, now extended to cover report evidence views and report
exports, with no audit row quoting an account number. That last clause has its own test,
because it is the one property here that a careless `metadata={...}` would quietly break.

### Finalized only, and why that is the review gate rather than a preference
A payment sheet has four statuses and three of them are records of something unfinished:
`draft` is being corrected, `awaiting_attendance` has not yet passed W-REP-013's control,
`rejected` failed it. Only `finalized` is the frozen disbursement record. Feeding any of
the other three into a report would be exactly the leak SAD §7.5 exists to prevent, and
the fact that `finalized` is reachable only from `draft` — which in turn is reachable
only by matching against an attendance session — is what makes the anchor below exact
rather than a guess.

### The page-images key was already generic, so the image path cost nothing
`_attach_sheet_images` and `_attach_sheet_urls` iterate `item["sheet_images"]` without
asking what kind of item they are on, and both renderers' picture loops do the same.
Naming the payment pages `sheet_images` too meant the batch signing, the data-URI
embedding, the missing-object tolerance, the `.sheet-page` CSS and the docx
`add_picture` loop all applied to the second sheet without a line of new code. The
alternative — `payment_images` — would have bought nothing and doubled every one of them.
