# Phase 16 — Monitoring foundation: living-tracker core, MON-01, MON-05

## Status: ☑ done

## Goal
The Monitoring component's genuinely new behaviour class — the LIVING TRACKER (rows individually updatable after creation, no draft/current split) — plus the first two tools that use it: MON-01 Implementation Plan Tracker (web + mobile row deltas) and MON-05 Program Dissemination Checklist (web-only, display-view-is-editor).

## Requirement IDs
W-MON-001, W-MON-002, W-MON-01-010..030, W-MON-05-010/020, M-MON01-010..030, FR-W-060, FR-M-040.

## Depends on
Phase 15.

## Tasks
- [x] New app `modules/monitoring/` per the CLAUDE.md registration checklist (MODULES, API_URLS, import-linter layers, makemigrations) — layered **above `mobilization`, below `syncapi | reporting`**; `monitoring.models is private` contract added to `pyproject.toml`; monitoring added to every peer contract's source list (no Celery tasks yet, so TASK_PACKAGES untouched)
- [x] Models: `ImplementationTracker` (community FK, org/location anchors, `rows` JSONB — each row `{row_id, row_version, source_link, activity, activity_description, objective, start_date, end_date, status, frequency_of_reporting, mov, responsible, comments}`), `DisseminationChecklist` (project anchor + `rows` JSONB per the MON-05 field table), `TrackerRowChange` (soft (kind, id) ref, row_id, row_version, field-diff JSONB, source) — W-MON-001 audit trail
- [x] `monitoring/rows.py`: shared `apply_row_patch(tracker, kind, row_id, row_version, changes, actor)` — version check → field diff over the kind's editable columns → `TrackerRowChange` + audit event → bump `row_version`; stale version returns a conflict result carrying the current row (FR-W-060 alt flow); `row_history` reader for the drawer
- [x] MON-01 prefill: seeds rows from **approved (FINAL)** MOB-08 Action Plan via `mobilization.PlanService.action_plan_rows_for_tracker` (W-MON-002); `source_link` stored for provenance
- [x] Endpoints: `GET/POST /api/v1/communities/{id}/trackers/implementation` + `PATCH …/rows/{row_id}` (row_version in body; 409 conflict body carries `current_row`) + `…/history`; `GET/POST /api/v1/dissemination-checklists` + `PATCH …/rows/{row_id}`
- [x] Permission `MANAGE_MONITORING` in `identity/enums.py` + grant migration `0008_grant_manage_monitoring.py` (Programme Manager / Supervisor)
- [x] Mobile row deltas (D1/D2): `mon01_row_update` schema published in `seed_form_schemas`; `workflow.register_delta_handler(tool_code, fn)` generic hook beside the materializer registry; delta records ride `POST /sync/batch`, apply in-transaction via `apply_row_patch`, auto-approve with `reason_code="AUTO_APPLIED_ROW_DELTA"` (state=approved excludes them from queues); stale version ⇒ carrier rolled back, per-record rejection `STALE_ROW_VERSION` with `errors[0].current_row`
- [x] Inbox stream gains `tracker_rows: []` — MON-01 rows in the device-user's scope (M-MON01-010), composed on read from `monitoring.services`, co-cursored via `_merged_cursor` (the `dip_schedule` precedent); additive v1.1 extension section added to `docs/sync-contract-v1.md`
- [x] FE `features/monitoring/`: MON-01 tracker grid (inline status/comment cells, row-history drawer, stale-conflict refresh, seed-from-Action-Plan empty state, status roll-up chips) + community-hub **Monitoring tab**. MON-05 display-view-is-editor FE deferred to phase 17 (its backend + API are done here; phase 17 "completes" the hub) — see decisions log
- [x] `make openapi` regenerated (FE typed client + build green)

## Acceptance
- [x] pytest: row patch bumps version, writes field-diff audit; stale version returns current row (409 path); editable-column bounds enforced (`test_living_trackers.py`)
- [x] pytest: batch with `mon01_row_update` applies idempotently; byte-identical replay on retransmit; stale ⇒ `STALE_ROW_VERSION` + `current_row`; applied deltas auto-approved and absent from review queues (`syncapi/tests/test_mon01_row_delta.py`)
- [x] pytest: inbox delivers scoped tracker rows; cursor quiesces (no replay/stall)
- [x] pytest: MON-01 prefill uses approved (FINAL) MOB-08 only; `source_link` provenance stored
- [x] `make lint-imports` green (13 contracts); `make test` (382 passed), `make lint` green; FE typecheck + build green

## Notes / decisions log
- **Why deltas bypass review**: living trackers have no draft/current split (W-MON-001) — a row update is an edit to a live document, not a submission awaiting judgment. Auto-approve keeps the sync contract, outbox idempotency, and audit trail intact without inventing new states.
- **Why `apply_row_patch` lives in `monitoring`, not `workflow`**: workflow stays a tool-agnostic state machine; the delta handler registry (`register_delta_handler`) mirrors the existing materializer registry exactly.
- **`TrackerRowChange` uses a soft `(tracker_kind, tracker_id)` reference**, not an FK, so one history table serves all three living trackers (implementation, dissemination, and phase-17 transition) without contenttypes.
- **Stale deltas roll back the carrier submission** rather than persisting a rejected row: schema-invalid records already fail before creation, so a stale row_version does the same (no orphan submission); the rejection still surfaces in the per-record result (never silently dropped, §7.1).
- **MON-05 FE deferred to phase 17.** MON-05's models, service, endpoints, API client, and row mechanism are complete and tested here; only its dedicated display-view-is-editor page is deferred to phase 17, which already "completes the hub Monitoring tab" and adds MON-02/03/04 surfaces in the same FE pass — avoids a throwaway page now.
- Tests: full suite **382 passing**; `make lint`, `make lint-imports` (13 contracts) green; FE `typecheck` + `build` clean.
- **MOB-08 prefill mapping refined (post-phase-17 review against the workbook):** the seed maps only genuine MOB-08 counterparts (activity, objective, responsible, mov, status); MON-01 columns MOB-08 lacks (activity_description, start/end dates, frequency_of_reporting) seed blank-but-editable — the earlier `expected_outcome → activity_description` mapping was dropped as semantically wrong. The "Monitoring Plan" source decision (MOB-08, pending eHA) and the whole-component fit are documented in `docs/monitoring-component-explained.md`.
