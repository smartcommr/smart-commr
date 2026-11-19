# Phase 50 — An activity's gallery and its MOVs, from the plan row

## Status: ☑ done (web)

## Goal
On the web, every activity row of an Action Plan (MOB-08) or Transition Road Map (MOB-18) — and of the trackers that follow them (MON-01/MON-03) — gets a row menu with **View gallery** (the activity's pictures, phase 49) and **View MOVs** (its photographed attendance register and payment sheet). Opening an attendance sheet goes to the AI-transcribed data with its Excel export; a sheet nobody has processed yet asks whether to send it to the AI. Asked for 2026-10-08; the handset was explicitly left out.

## Requirement IDs
W-MON-04-040 (activity anchor), W-REP-013/015 (payment sheet matched to attendance, in the report), W-REP-016 (sheet Excel exports), W-MON04-100 (Tier B digitization), W-SYS-002 (scope at the service), W-REP-006 (payment PII gating), W-UI-006.

## Depends on
29 (plan row ids), 39–43 (anchored sheets, page bundles, Excel exports), 23 (Tier B), 49.

## Tasks
- [x] `MonitoringFactsService.tracker_row_ids_for` — either row id (the plan's, via `source_link.plan_row_id`, or the tracker's) → the tracker row ids evidence is anchored to
- [x] `AttendanceExtractService.for_activity` — the activity's photographed sheets in any state but rejected (pages as media ids, processed flag) plus sessions typed in with no photograph; community-scoped
- [x] `ActivityEvidenceService.gallery` / `.movs` (reporting) — community scope at the service; payment sheets only for `manage_payments`/`manage_reports` (absent, not empty, otherwise) and that view is audited in the financial-PII class
- [x] `GET /api/v1/activities/<community>/<source>/<row>/gallery|movs`
- [x] Shared `RowActionMenu`; mounted on `TrackerGrid` rows (both kinds) and, via a new `rowMenu` prop on `RepeatableGrid`, on the MOB-08 and MOB-18 plan editors (shown even when the grid is read-only)
- [x] `ActivityGalleryPage` (thumbnail grid, captions, link to the report, shared `ImageLightbox` with zoom and arrow keys) and `ActivityMovsPage` (attendance and payment sections, page thumbnails, "View photos")
- [x] Opening a sheet: processed → `SessionDetail` (committed) or `AttendanceExtractReview` (ready / extracting), both with Excel export; unprocessed → "Process with AI?" when Tier B is reachable and the user holds `manage_monitoring` (calls the existing `digitize`), otherwise "type it in"; payments → `PaymentExtractReview` or the sheet page
- [x] Tests: `reporting/tests/test_activity_evidence.py` (8), `monitoring/tests/test_tracker_row_ids_for.py` (3); vitest `row-action-menu.test.tsx`
- [x] Community scope on every photographed-sheet read and action, attendance and payment (see the decisions log)

## Acceptance
- [x] Either row id opens the same gallery; a sheet for another activity is not listed; a field officer without finance roles sees no payment section; out-of-scope community → `FORBIDDEN`
- [x] Playwright `15-activity-evidence-imports-search`: tracker row → View gallery → View MOVs → an unread sheet (handed in through the device endpoints) asks before processing

## Notes / decisions log
- **Found, then fixed (2026-10-09):** every by-id read and action on a photographed attendance sheet (`get`, `digitize`, page add/replace/remove, `save_review`, `commit`, `reject`) and on a photographed payment sheet checked authentication only, and both lists were instance-wide — a signed-in user could open another state's sheet by its id. `_extract_out_of_scope` / `_payment_extract_out_of_scope` now make an out-of-area sheet read as *not found* (the answer a missing one gives), and the lists filter through `CommunityService.in_scope_ids`. A sheet parked with no community has no area to be outside of; a user with no area assigned stays instance-wide, as `scope_queryset` defines. Tests: `monitoring/tests/test_extract_scope.py`, `reporting/tests/test_payment_extract_scope.py`.
- The row menu sits on the plan editor too, not only the trackers, because that is where the request pointed ("each row of activity for this plan"). Evidence is anchored to the tracker row; the service resolves the plan row through `source_link.plan_row_id`, so a plan row whose tracker has not been synced yet opens an empty gallery rather than an error.
