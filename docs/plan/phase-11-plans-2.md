# Phase 11 — Plan Tools II: MOB-16, MOB-17, MOB-18, MOB-19

## Status: ☑ done

## Goal
Complete the web plan suite on the RepeatableGrid pattern.

## Requirement IDs
MOB-16/17 field specs, W-MOB18-010, W-MOB19-010, W-BE-012 (transition half).

## Depends on
Phase 10.

## Tasks
- [x] Models: `DeploymentPlan` (MOB-16), `CommsPlan` (MOB-17) — header + JSONB rows per field specs, row schemas in `mobilization/plan_schemas.py`
- [x] `TransitionRoadmap` (MOB-18): activities auto-suggest from the community's approved MOB-08 rows via `GET /api/v1/plans/transition/prefill?community={id}` (W-BE-012); timeline as month-range values (`timeline_start`/`timeline_end`, `YYYY-MM`)
- [x] `SustainabilityPlan` (MOB-19): fixed 10 sustainability areas (all rows always present, readiness required per row); project_title + closure date header
- [x] FE: four plan routes on RepeatableGrid under the hub Plans tab (all seven plans now share `PlanEditor`)
- [x] FE: Transition detail — mini Gantt strip per row (W-MOB18-010)
- [x] FE: Sustainability detail — readiness Yes/Partly/No donut (W-MOB19-010)
- [x] FE: Plans tab index (Overview) with per-plan status chips across all seven plan tools
- [x] `make openapi` regenerated

## Acceptance
- [x] pytest: transition prefill returns approved MOB-08 activities only (`test_transition_prefill_returns_final_action_activities_only`)
- [x] pytest: sustainability fixed-10-rows invariant (create seeds all 10; row deletion rejected) (`test_sustainability_seeds_ten_fixed_rows_on_create`, `test_sustainability_row_deletion_rejected`)
- [x] pytest: donut aggregation counts (`test_sustainability_readiness_donut_counts`)
- [x] Manual: full plan suite exports — export paths (tabular XLSX/CSV rows + code→label mapping + PDF context) verified programmatically for all four new kinds; live browser walkthrough still recommended before demo

## Notes / decisions log
- The four new plans reuse the Phase-10 `PlanService` grid pattern (relational header columns + schema-validated JSONB rows, DRAFT autosave / explicit FINAL). No new service class was needed — `_MODELS`/`_HEADER`/`_HAS_ORG`/`_DATE_FIELDS` were extended and the URL→service kind maps grew in both `mobilization` and `reporting` endpoints.
- Row schemas live in `mobilization/plan_schemas.py` (validated with jsonschema per-row, addressed by (row, column)), **not** in `forms_engine` — consistent with the Phase-10 web-owned plans which are captured directly on web rather than synced. The phase-file mention of "forms_engine" was superseded by the Phase-10 decision to keep web-plan row schemas local.
- MOB-18 timeline stored as two `YYYY-MM` month strings (`timeline_start`/`timeline_end`) rather than a single range object — cleaner for the RepeatableGrid `month` cell type (added) and directly drives the detail Gantt strip's shared month scale.
- MOB-19 fixed-10 invariant enforced in `PlanService.save_plan` on **every** save (draft and finalize): the set of `area` codes must equal the ten canonical codes, so both deletion and addition are rejected. Readiness-per-row is enforced via the row schema `required` (advisory on draft, blocking on finalize). New Sustainability plans are seeded with the ten blank area rows on first `get_plan`. FE renders it with a new `fixedRows` grid mode (cells editable; no add/delete/reorder).
- Transition prefill treats a **FINAL** Action Plan as the "approved MOB-08" source (the web analogue of the review gate), mirroring the MOB-14→MOB-15 advocacy prefill.
