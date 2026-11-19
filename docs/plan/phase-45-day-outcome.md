# Phase 45 — Was this day achieved? A day outcome, recorded from the field, shown everywhere

## Status: ☐ in progress (backend + web done, tests green; mobile in the Flutter repo, its phase 24)

## Goal
Asked for (2026-09-17): *"can we add a status that tracks if a day has been achieved so
one knows the daily implementation status."* A DIP day had no status of its own; whether it
was implemented could only be inferred from an approved tally (`tally_count > 0`), so "done
but not tallied", "cancelled for insecurity" and "still upcoming" read the same. Decisions
taken with Salim (AskUserQuestion): recorded by the **field user on the handset**, offline,
correctable on the web by anyone with the planner's **edit** permission; values
**Achieved / Partially achieved / Not achieved** + an option-list **reason** (required
unless achieved) + comment; **any user in the plan's scope** may mark any of its days;
shown on My Schedule cards, the planner rail, the campaign dashboard and the DIP Excel.

## Requirement IDs
W-MOB13-060 (new), M-MOB13-030 (new), FR-M-018 (new); reuses W-MON-001's row-delta class.

## Depends on
12 (DIP planner), 16 (row-delta pattern), 44 (field day plans; `captured_by`, `_user_ref`).

## Tasks
- [x] `DIPDayPlan.outcome_status/reason_code/comment/by/at/version` (migration `0017`); docstring amended — an outcome is the status of the plan row, like `plan_activity_status` on MOB-08 rows
- [x] `_apply_day_outcome` shared core (approved plan, `localdate()` day reached, version check → `STALE_ROW_VERSION` + `current_row`, reason required unless achieved, live `day_outcome_reasons` check, audit, plan `updated_at` bump); `apply_day_outcome_delta` registered with `register_delta_handler`; `resolve_day_outcome_anchors`; `DIPService.record_day_outcome` + `PATCH /dip/{id}/days/{day_id}/outcome`
- [x] `_day`, `_day_context`, `dip_export_context` carry `outcome` + derived `implementation_status` (`_derived_day_status`)
- [x] `mob13_day_outcome` v1 published (system mode), golden `documents/mob13_day_outcome.v1.json` (corpus 24 → 25); `day_outcome_reasons` option list (placeholder codes) in the refdata fixture
- [x] monitoring: `plan_vs_actual[].outcome/implementation_status`, `project_summary.days` counts; reporting: "Implementation outcome" block in the DIP workbook
- [x] Web: rail chip, `DayOutcomeCard` on approved plans (stale → refetch), `PlanVsActualTable` Status column, "Days achieved" tile
- [x] Docs: W-MOB13-060, M-MOB13-030, FR-M-018, sync contract §7.16, rendering contract §9, corpus README; `make openapi`
- [ ] Mobile (Flutter, BUILD_PLAN phase 24): `DipDays.pendingOutcomeJson/pendingSubmissionId` (schema v10), pull carry-over, `DayOutcomeRepository` on the tracker pattern, chip + "Record outcome" sheet, seeds re-vendored, tests
- [ ] Discovered work, not done: `fake_device` gains `mob13_day_outcome`; `seed_demo_monitoring` records an outcome or two

## Acceptance
- [x] pytest `mobilization/tests/test_dip_day_outcome.py`: apply bumps version + plan; stale → current row, nothing mutated; refusals (unapproved, future date, reason missing, unknown reason, unknown day); local-date rule; scope gate + any teammate; anchor; web permission + endpoint 409; derived states on every surface; planner replace-all cannot reach an outcome
- [x] pytest `syncapi/tests/test_day_outcome_sync.py`: applies + auto-approves, replay byte-identical, stale shape where the device looks, batch refusals leave no carrier, project filled from the plan, scope refusal
- [x] pytest monitoring `days` counts + `implementation_status`; reporting workbook block
- [x] `make test`, `make lint`, `make lint-imports`; FE `tsc`
- [ ] Manual walkthrough (plan file): handset marks Partially achieved → web shows chip + card → web corrects → handset shows correction → stale re-apply → dashboard tile + Excel

## Notes / decisions log
- **Stored on `DIPDayPlan`, not in monitoring.** The schedule stream and the DIP export are assembled in mobilization, and monitoring already reads a day through `_day_context`; a monitoring-side model would have needed syncapi to stitch two reads and could not move the plan's delta cursor.
- **Row-delta pattern, not the review queue.** Same class as W-MON-001 row updates: applied in the batch, auto-approved, `STALE_ROW_VERSION` + `current_row` verbatim so the Flutter mirror is a near copy of `TrackerRowRepository`. A supervisor corrects instead of reviewing.
- **`localdate()`, never `now().date()`.** TIME_ZONE is Africa/Lagos; UTC would call 00:30 on the campaign day "yesterday" and refuse the worker.
- **`_refuse_out_of_scope` skips a blank project**, so the anchor resolver is required, not belt-and-braces.
- **Web permission** is the planner's edit permission (Salim's call), not the reviewer's.
- **`save_days` cannot reach an outcome** — approved is terminal and outcomes are refused on unapproved plans; pinned by test rather than guarded in code.
