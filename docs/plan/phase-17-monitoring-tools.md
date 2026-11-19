# Phase 17 — MON-02 supervision, MON-03 transition tracker, MON-04 attendance (digital), hub tab & widgets

## Status: ☑ done

## Goal
Complete the Monitoring toolset's non-campaign tools: supervision visits (web + mobile), the transition living tracker with roadmap-vs-actual, attendance capture on its two digital paths (web grid, mobile rows) with relational rows ready to feed Reporting's GESI/payment prefill, plus the finished hub Monitoring tab and dashboard widgets. The paper-digitization path is phase 23; this phase only reserves its seam.

## Requirement IDs
W-MON-02-010..030, W-MON-03-010/020, W-MON-04-010(a,b)/020/030, W-MON04-120, M-MON02-010..030, M-MON04-010..030, FR-W-061, FR-M-041, FR-M-042.

## Depends on
Phase 16. Parallel with phase 18.

## Tasks
- [x] `SupervisionVisit` model: community/project FK, visit_date, supervisors, 13 fixed focus-area rows JSONB (status from `supervision_status`, observations, follow_up), general_comments, prepared_by, reviewed_by block; open follow-ups derived; compliance strip (done/not_done/na counts)
- [x] MON-02 dual path (screenings precedent): web capture form + `mon02_supervision` schema/materializer for mobile one-shot submissions (M-MON02-020 — visits are not living documents)
- [x] Reviewed-by recorded as an audited action via `mark_reviewed` (name, designation, date — never an image); open follow-up actions aggregate to a per-community list (`open_follow_ups`, W-MON-02-020)
- [x] `TransitionTracker` on the phase-16 row core: rows seeded per **approved (FINAL)** MOB-18 roadmap activity via `PlanService.transition_roadmap_rows_for_tracker`; idempotent `sync-rows` (keyed on activity, never duplicates, W-MON-03-010)
- [x] `AttendanceSession` / `AttendanceRow` **relational**: header (activity_title, location, start/end, `source` enum, nullable `extract_id` reserved for phase 23); attendee rows (full_name, sex, special_need, location_community, organization, designation, phone `validate_ng_phone_number`, email, signature_present); normalized name+phone `dedup_key` → possible-duplicate flag (W-MON-04-030)
- [x] MON-04 paths: web direct-entry + `mon04_attendance` schema/materializer for mobile venue capture; committed-session list (`committed_for_community`) as the MOV evidence-picker source (W-MON-04-020)
- [x] Endpoints: supervision-visits (+ detail, review, open-follow-ups), trackers/transition (+ rows PATCH, sync-rows, history), attendance-sessions (+ detail)
- [x] FE: community-hub **Monitoring tab** now sub-tabbed — Implementation (MON-01) · Transition (MON-03, shared TrackerGrid + "sync from roadmap") · Supervision (MON-02: list + 13-area capture form + report view with compliance strip + accordion + "Mark reviewed") · Attendance (MON-04: list + capture form + detail with duplicate flags); **MON-05 Dissemination page** + route + nav (deferred from phase 16, delivered here)
- [x] Dashboard monitoring widgets: `GET /api/v1/dashboards/monitoring/{project}` (reporting composes `monitoring.MonitoringDashboardService`, VIEW_DASHBOARDS-gated, counts-only/donor-safe) rendered as SummaryCards on the dashboards page
- [x] `make openapi` regenerated (FE typed client + build green)

## Acceptance
- [x] pytest: mobile visit + attendance submissions sync → review → approve → materialize typed rows; materializer idempotent (`syncapi/tests/test_mon_materializers.py`, monitoring idempotency unit test)
- [x] pytest: dedup flag on same name+phone within a session; no flag across sessions
- [x] pytest: "sync rows" never duplicates; only approved (FINAL) MOB-18 activities seed
- [x] pytest: monitoring dashboard aggregate reflects visits/open-follow-ups/attendance across scoped communities
- [x] pytest: 395 passing; `make lint`, `make lint-imports` (13); FE typecheck + build green
- [ ] Manual: browser walkthrough of the four sub-tabs + dashboard widgets recommended before demo (automated equivalents pass)

## Notes / decisions log
- Attendance rows are deliberately relational (not JSONB): they are queried for dedup, evidence links, GESI aggregates (phase 20), and payment prefill (phase 21).
- The `extract_id` on `AttendanceSession` ships as a nullable soft UUID (not yet an FK — `AttendanceExtract` lands in phase 23); committed paper sessions must be indistinguishable from digital ones downstream except provenance.
- **MON-03 transition tracker reuses the phase-16 `apply_row_patch` core** with a new `TrackerKind.TRANSITION` + editable-columns entry; the FE `TrackerGrid` is shared by MON-01 and MON-03 (config-driven columns + optional "sync from roadmap").
- **`TrackerRowChange` already supported multiple kinds** via its soft `(tracker_kind, tracker_id)` reference (phase-16 decision), so MON-03 row history needed no schema change.
- **Cross-layer tests placed in the higher module**: the MON-02/04 materializer path (push→review→approve) lives in `syncapi/tests`; materializer idempotency is a `monitoring/tests` unit test using a stub carrier (avoids importing `workflow.models` across the layer boundary — the same rule that moved the phase-16 delta test).
- **Dashboard monitoring aggregate is counts-only** (donor-safe, PII-free), composed by `reporting.DashboardService.monitoring` reading down into `monitoring.MonitoringDashboardService.project_summary`; scoped to the requester's communities. No operational/approved split — trackers are living documents and visits are web-owned/approved-materialized (existence == recorded), matching the plans/DIP dashboard treatment.
- **MON-05 FE delivered here** (deferred from phase 16): a top-level `/dissemination` page + nav gated on `manage_monitoring`, display-view-is-editor with inline row save.
- Deferred/[S]: visit compliance-trend sparkline and side-by-side visit compare (W-MON-02-030 [S]); explicit MOV-attach action from a tracker row (the picker's data source — `committed_for_community` — is in place).
- Tests: full suite **395 passing**; `make lint`, `make lint-imports` (13 contracts) green; FE `typecheck` + `build` clean.
