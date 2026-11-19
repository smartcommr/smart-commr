# Phase 10 — Plan Tools I: RepeatableGrid + MOB-08, MOB-14, MOB-15

## Status: ☑ complete

## Goal
The spreadsheet-grid UX pattern (reused by five later tools) and the first prefill chain (MOB-14 → MOB-15).

## Requirement IDs
W-MOB08-010..030, W-MOB14-010, W-MOB15-010/020, W-BE-012 (advocacy half), W-UI-004.

## Depends on
Phases 4, 5 (row schemas), 3 (org auto-fields).

## Tasks
- [x] Models: `ActionPlan`, `ResourceMobilizationPlan`, `AdvocacyPlan` — community FK + header columns per §3 field specs; rows as schema-validated JSONB arrays (hybrid model, SRD §5.2)
- [x] Row JSON schemas authored (`mobilization/plan_schemas.py`) for the three grids
- [x] `PrefillService` (advocacy half): `GET /api/v1/plans/advocacy/prefill?community={id}` — distinct objectives/stakeholders from the community's FINAL MOB-14 (W-MOB15-010); resources seam from MOB-07
- [x] MOB-08 status roll-up (planned/ongoing/completed) surfaced on the plan tab (W-MOB08-030); transition-prefill seam for Phase 11 covered by `ResourceService.resources_for_prefill` / MOB-08 rows
- [x] FE: **`RepeatableGrid`** component (W-UI-004) — keyboard nav (Arrow/Enter/Tab), add/duplicate/delete/reorder rows, per-column typed cells + validation display, draft autosave every 10 s; built for 12–15-column grids (reused by MOB-16/17/18/19 + DIP)
- [x] FE: Plans tab with three sub-tabs — MOB-08 grid + status chips; MOB-14 grid; MOB-15 grid with auto-suggest pickers (prefill) + progress chip (W-MOB15-020)
- [x] `make openapi` regenerated

## Acceptance
- [x] pytest: row-schema validation errors map to (row, column) addresses (`test_plans.py`)
- [x] pytest: advocacy prefill returns distinct values from FINAL MOB-14 only (`test_plans.py`)
- [x] pytest: MOB-08 status roll-up counts (`test_plans.py`)
- [x] Manual (browser): built an action-plan row by keyboard (Tab across columns), required-cell validation ring, **autosave survived a reload**, org auto-fill, advocacy prefill picker (datalist) suggests MOB-14 objectives

## Notes / decisions log
- **Web-owned, not synced:** MOB-08/14/15 are captured directly on the web (no review state machine). Each is one editable grid per community (`OneToOne`), autosaving as **DRAFT**; an explicit **Finalize** validates the rows and marks the plan **FINAL**. "approved-only" for prefill = FINAL plans (the web analogue of the mobile review gate).
- **Row schemas live in `mobilization/plan_schemas.py`** (not forms_engine) — these grids aren't part of the mobile sync/schema stream, so keeping their row shapes self-contained avoids polluting `pull_schemas` and the published-schema immutability machinery. `validate_rows()` returns errors addressed by (row index, column) so the grid highlights the offending cell.
- **PrefillService (W-BE-012, advocacy half):** `advocacy_prefill` returns distinct `objectives`/`stakeholders` from the FINAL MOB-14 rows + resource names from MOB-07; the FE binds objectives/stakeholders as `<datalist>` suggestions on the advocacy grid's Objective/Target-stakeholder columns (editable, per W-MOB15-010).
- **Autosave** is owned by the Plans-tab editor (it holds the API): a 10 s interval saves a draft whenever the grid is dirty; `RepeatableGrid` stays presentational (emits `onChange`). Verified: a typed row survived a full page reload.
- **Permission:** plan editing uses `edit_community_mapping` (field/planning capture, held by Supervisor/Programme Manager) — no new permission.
- **Header auto-fields:** `organization_name` auto-fills from the org profile on MOB-08/MOB-14 (read-only in the UI).
- **RepeatableGrid** supports text/number/date/select/multiselect/textarea cells, keyboard row-nav (Arrow Up/Down + Enter same-column, Tab across), and row add/duplicate/delete/reorder — the reusable spine for Phase 11/12 grids.
- **Plan export (added post-phase, on request):** each plan tool exports to **Excel/CSV** (registered tabular resources `action-plan` / `resource-mobilization-plan` / `advocacy-plan`, reusing the async-job + `ExportMenu` flow) and to a branded **PDF** (`reporting/plan.html`, landscape grid + header fields + status; route `GET /communities/{id}/plans/{kind}/export.pdf`). Enum codes map to labels and multi-selects join to readable strings; the FE flushes a draft save before exporting so the file reflects the latest edits. Exports the plan as viewed (draft or final) — the review/finalize gate still applies only to prefill/dashboards. Verified in the browser (valid `%PDF-1.7` downloaded).
