# Phase 35 — Field reporting: the weekly, monthly and activity reports gain a handset leg

## Status: ☑ done

## Goal
Asked for (2026-09-03) from eHA's *Reporting Component_WORKING.xlsx*: the three narrative
reports the workbook defines — **Weekly**, **Monthly Narrative**, **Activity** — are
filled by field officers *on the phone*, weekly and monthly, about the activities in the
Action Plan and the Transition Road Map or about any activity nobody planned. ADD-REP §1
had made those templates web-only Studio documents built from facts; this phase gives
them a field leg without giving up the Studio: a field report lands **as a Reports Studio
instance** (`source = field`, state `in_review`), where a reviewer compares the worker's
own words with the platform's facts, edits, comments and approves exactly as with a
web-authored report. The phone tools are ordinary one-shot documents (phase 33's price),
and the workflow layer learns one new thing — that some tools are reviewed on a surface
of their own.

Two more phases complete the feature: **36** the review surface, filters, comments and
Word/zip exports; **37** the AI synthesis and enhancement. This one is first so the
phone → web loop can be exercised on a real handset early.

## Requirement IDs
**W-REP-008** (new — field-report ingest and Studio ownership), **M-REP-005/006/007**
(new — the three capture tools), **FR-M-052/053** (new); sync contract **§7.1** revised,
**§7.12** (new); rendering contract §4 / §9 / §10 revised; ADD-REP v1.3 §1 wording.
Discovered work: the addendum's "web-only" was the spec, not the field's practice.

## Depends on
Phases 5 (forms engine), 6 (sync), 17b (rendering contract), 19–20 (ReportInstance,
templates, facts builders), 33 (MOB-18 field leg — the `date_range` precedent),
34 (MON-03 on the handset — the plan rows an activity report points at are already local).

## Tasks
- [x] `rep01_weekly`, `rep02_monthly`, `rep05_activity` documents (category `reporting`);
      `date_range` appearance `week` (Monday..Sunday as full dates) and `date` appearance
      `month`; option list `report_activity_source`; golden corpus 18 → 21; `display.py`
      renders a `date_range` as one readable range
- [x] `ReportInstance.source / community / submission_id / submitted_by / field_grids /
      enhancement / superseded_by_id`, `ReportComment`, `ExportJob.meta`,
      `ReportState.SUPERSEDED`, `ReportSource`, `ReportTemplate.PROJECT_SYNTHESIS`
      (+ spec), migration 0005 with the `scope.community` backfill
- [x] Workflow: `_INGEST_HANDLERS` / `register_ingest_handler`, `_SURFACE_OWNED` /
      `register_surface_owner`, `advance_owned_submission`, `_finalize_transition`,
      `submission_state`; the queue hides owned tools and `review()` refuses them
- [x] Templates: `TemplateSpec.scope_any_of` and `FieldGrid`; the workbook's free-text
      sections on WEEKLY / MONTHLY / ACTIVITY; `gesi.matrix`; `header.lga/ward/source`
- [x] Facts: `ActivityFactsBuilder` v2 — a MON-01 row, a MON-03 row
      (`MonitoringFactsService.transition_row`) or an unplanned title; the attendance
      cross-tab `matrix`; `scope_options` offers roadmap rows
- [x] `reporting/ingest.py` — payload → sections / overrides / field grids / scope per
      tool, superseded reports retired, deferred communities linked on
      `community.materialized`, facts build on commit; registered from `ready()`
- [x] Golden mapping fixtures `tests/golden/field_reports/<tool>.{payload,expected}.json`
- [x] `seed_demo_reporting` files three field reports as `field@commr.local` through
      `create_submission` and approves the weekly one
- [x] Mobile: `ToolDef`s REP-01/02/05 (not DIP-gated), `Appearance.week` +
      `AppWeekField`, `date`+`month` → `AppMonthField`, `_DateRangeField` finally
      branching on appearance
- [x] Mobile: `ReportingAugmentation` (period prefill, prepared-by prefill, the plan-row
      picker card writing `activity_source_id` and the header) and `GesiTotalRule`
- [x] Mobile: corpus re-vendored (21 documents), bundled seed regenerated, three slice
      tests, `BUILD_PLAN.md` phase 19
- [x] Docs: sync contract §7.1 + §7.12, rendering contract §4/§9/§10, ADD-REP v1.3
      (W-REP-008, M-REP-005..007), FRD-M FR-M-052/053

## Acceptance
- [x] A pushed `rep01_weekly` / `rep02_monthly` / `rep05_activity` is accepted, its
      submission stays `synced`, and a `ReportInstance(source=field, state=in_review)`
      exists with the worker's prose marked `field_authored`, header figures as justified
      overrides, grids in `field_grids`, and facts version 1 built after the commit
- [x] Weekly and monthly accept no community; an activity report without one, or naming a
      plan row the server does not hold, is **rejected as one record** (`VALIDATION_ERROR`
      / `NOT_FOUND`) — the batch commits, no row is left behind
- [x] An activity report anchors to a MON-01 row, a MON-03 row or nothing, and the facts
      header says which (`header.source`) with the community's LGA and ward
- [x] The generic review queue never lists a field report; `review()` refuses one with
      `INVALID_TRANSITION`; `advance_owned_submission` refuses a tool nobody owns
- [x] A `supersedes` correction retires the old report to `superseded` and links the pair
- [x] A community the server had not seen links to the report when it materializes and
      the facts rebuild
- [x] **A worker's "412 households" that no fact supports is a flag on the section, not a
      rejection on push** — the review gate is the Studio's approval, as for typed text
- [x] `make test` (1405 → 1432), `make lint`, `make lint-imports` (17 kept),
      `make coverage`; `flutter test` (814 → 833), `flutter analyze` clean, ARB parity,
      corpus re-vendored (21 documents), bundled seed regenerated

## Notes / decisions log

### The field report is a Studio instance from the first second, not after approval
Two shapes were possible. (a) Review the raw submission in the generic queue and
materialize a `ReportInstance` on approval — the MOB-08/MOB-18 shape. (b) Create the
instance on ingest and let the Studio be the review. (a) would have put the "compare with
facts, edit, comment" step *after* approval, which inverts what a review is for. (b) means
the submission's state is only ever a mirror of the report's, and one place has to say
so: `workflow._SURFACE_OWNED`. The queue hides owned tools and `review()` refuses them,
so a reviewer cannot approve a field report twice from two screens.

### `advance_owned_submission` has no `authorize()`, on purpose
The surface that calls it has already authorized its own verb (`approve_reports`), and
asking the report approver for `review_submissions` too would make them need a permission
for a queue they never see. What keeps this from being a generic bypass is the ownership
check: a tool not registered as owned is refused (`FORBIDDEN`), so a `mob02_screening`
can never be approved through it. W-SYS-002 is satisfied at the calling service; the audit
row names the surface and the report.

### An ingest handler is not a delta handler
`_DELTA_HANDLERS` auto-approve — live documents have no draft/current split. A field
report is exactly the opposite: a proposal awaiting a verdict. So a third registry, with a
third failure shape: a refusal rolls back the record's savepoint and comes back as an
ordinary `rejected` result, never a 500 (the 2026-07-30 stalled-outbox lesson).

### The facts build is dispatched on commit
`push_batch` wraps the whole batch in one transaction. A `.delay()` inside it races the
worker, which would dequeue a report id the database does not yet hold. Every ingest test
therefore uses `django_capture_on_commit_callbacks(execute=True)`; without it a report
reads as never built, which is a test-harness fact, not a product one.

### Field-grid numerals do not ground prose numerals
A justified override joins the allowed set of the numeric post-check (phase 19). The
worker's own grid rows do not: they are unreviewed assertions, so a prose figure that only
a field grid supports is flagged, and the reviewer justifies it deliberately or fixes it.

### `week` stores dates, not `YYYY-Www`
One ISO week, picked in one tap, stored as its Monday and Sunday. The payload is therefore
indistinguishable from a plain `date_range`, so the server, the facts builders and the
payload display need no week parsing; only the control changed. A `text` with a week
pattern (typing an ISO week on a keypad) and "any day of the week, snapped server-side"
(two workers, two days, no shared bound) were both rejected.

### No `photo` widget in v1
The handset renders `photo` as a deferred tile and the sync envelope carries no media.
Evidence is *named* in the field (`mov`, `photos_materials`) and the files attach on the
web through the existing evidence picker. REP-02 v2 will want the media gate
(`FUTURE_VOICE_NOTES.md` gates 2–3); it is not this phase's problem to half-solve.

### A deferred community is accepted, not refused
An activity report needs a community; a handset may name one the server has not seen yet
(§7.9). Rejecting would cost the worker a re-file for something that resolves itself, so
the report is created with `scope.community_pending` and linked — with a facts rebuild —
when `community.materialized` fires. The weekly and monthly reports never needed one.

### Found by running it
`Submission.captured_at` is still the raw string the batch carried while the ingest
handler runs inside the savepoint; `_captured_at` accepts both shapes. On the handset,
`FormSchemaDoc.hasComputedFields` scanned top-level fields only, so a `computed` inside a
`group` (REP-05's GESI total) never got its rule — fixed to recurse.

### Left deliberately
**No "return to the field" verb.** A reviewer who disagrees edits the report and says so
in a comment (phase 36). Mapping that to `redo_requested` on the submission is a small
addition once eHA says the field should see it. **Geo-only-scoped users** without a
project assignment will not see community-less weekly/monthly reports through
`scope_queryset` — documented, revisit if such a role appears. **The correction window**
closes on the first reviewer edit or comment (phase 36), the §7.6 policy; eHA to confirm.
