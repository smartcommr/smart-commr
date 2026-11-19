# Phase 49 — Activity pictures: taken in the field, printed in the report

## Status: ☑ done (backend + web Studio card; handset in mobile BUILD_PLAN phase 27)

## Goal
A field officer filing an Activity Report (REP-05) from the handset can attach pictures of the activity itself — the meeting, the venue, the people — and those pictures print in the report's Word and PDF exports. Asked for 2026-10-08.

## Requirement IDs
W-REP-005 (Activity Report), W-REP-010 (Word export), M-REP-007 (field leg). Sync contract **§7.18** (new, additive). P-ADR-008 (media through signed URLs, embedded at export).

## Depends on
35/36 (field Activity Reports in the Studio), 39–42 (activity anchor, sheet pages embedded in exports), media_svc.

## Tasks
- [x] `reporting.ActivityPhoto` (+ migration 0011): media id, community, project, activity anchor (`activity_source`, `activity_row_id`), the report's `submission_id` (soft ref) and the device's `report_client_uuid`, caption, position. `(submission_id, media_id)` unique
- [x] `WorkflowService.submission_for_client` (the caller's own submission by device `client_uuid`) and `submission_lineage` (a corrected record and the versions it replaced)
- [x] `ActivityPhotoService.attach` — `IsAuthenticated` + community scope + `resolve_activity_anchor`, every id an uploaded image, ≤20 per call, idempotent per picture; a picture that outruns its record keeps the client_uuid and is linked on the next read
- [x] `POST /api/v1/activity-photos`; contract §7.18 written
- [x] Exports: `_render_context` carries `activity_photos` (bytes + data URI, a missing object costs its picture only); PDF template prints a two-up "Activity pictures" grid with captions; `build_report_docx` prints the same as a 2-column table at 7.5 cm
- [x] `evidence_options` returns the report's pictures (signed); the Studio shows them read-only in an "Activity pictures" card with a lightbox
- [x] Tests: `reporting/tests/test_activity_photos.py` (11)

## Acceptance
- [x] A REP-05 pushed with pictures prints them under "Activity pictures" in Word and PDF once approved; a report with none prints no section
- [x] A retried upload creates nothing; another user's client_uuid never resolves to this filer's report; out-of-scope community → `FORBIDDEN`; a plan row from another community → `NOT_FOUND`

## Notes / decisions log
- **Not a form answer.** The REP-05 document is unchanged (no new version, no corpus re-vendor). Pictures travel beside the record exactly as §7.7's attendance photograph and §7.14's payment sheet do. Their link to the report is the push record's `client_uuid`, resolved against the *caller's* submissions because a client_uuid is unique per device, not per instance.
- **A corrected report prints one set** — the newest version in its lineage that has any. The handset keeps a correction's pictures under the new draft id, so a re-send is normal; if it sends none, the original's still print.
- **Pictures are approved with the report.** There is no separate review state: they only leave the platform in an export, and only an approved report exports.
