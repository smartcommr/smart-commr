# Phase 15 — Requirements import v1.1/v1.2 + refdata delta

## Status: ☑ done

## Goal
Make the in-repo requirement set the v1.2 source of truth before any code cites new IDs: import SRD/FRD v1.1 (Monitoring) and the Reporting Addendum v1.2 into `docs/srd/`, land the option-list seed delta, and author the phase 15–25 plan files. No feature code.

## Requirement IDs
Documentation carrier for W-MON-*, W-REP-*, M-MON*, M-REP-*, FR-W-060..071, FR-M-040..051; seed delta under W-SYS-010..012.

## Depends on
Phases 1–13 (phase 14's remaining items are deferred to phase 25 — see Notes).

## Tasks
- [x] Replace `docs/srd/srd_web.md` and `docs/srd/srd_mobile.md` with v1.1 (SRDs are revised, never replaced; IDs stable across revisions)
- [x] Add `docs/srd/frd_web.md`, `docs/srd/frd_mobile.md` (v1.1) and `docs/srd/srd_addendum_reporting.md` (ADD-REP v1.0, elevates the set to v1.2)
- [x] `docs/srd/architecture.md` verified byte-identical to the Holistic SAD v1.0 — no separate import needed
- [x] Update `CLAUDE.md` "read these first" list with the addendum and FRDs
- [x] Update `docs/plan/00-overview.md`: phase table 15–25, parallelization note, v1.2 standing risks/open items
- [x] Author phase files 15–25 in the house format, baking in decisions D1–D5 (see Notes)
- [x] Merge the v1.2 seed delta into `modules/refdata/fixtures/commr_option_lists_seed.json` **preserving the repo's `{"lists":[...]}` shape** (source file `commr_option_lists_seed (1).json` uses `{"_meta","option_lists"}` — transformed, not replaced): `supervision_status`, `supervision_focus_areas`, `vaccine_types` (nOPV2, bOPV), `noncompliance_reason_codes` (placeholder item, `allows_other_text`)
- [x] `seed_option_lists` idempotent with the new lists (test updated: 58 lists / 286 items); `regulatory_authorities_seed` stays a registry, not an option list
- [x] `make test` (371 passed), `make lint` (flake8 clean), `make lint-imports` (12 contracts) green

## Acceptance
- [x] Every requirement ID cited by phase files 16–25 greps against `docs/srd/*.md` (no dangling IDs)
- [x] `seed_option_lists` twice in a row: second run is a no-op; item codes stable (`test_seed_option_lists_is_complete_and_idempotent`)
- [x] Overview table renders phases 15–25 with dependencies and parallelization note

## Notes / decisions log
- **Governing decisions for the stretch** (settled here so build sessions don't re-litigate; details in each phase file):
  - **D1 Living trackers**: tracker rows = JSONB with `row_id`/`row_version`/`source_link` + relational `TrackerRowChange` audit; `apply_row_patch` helper in `monitoring`; `workflow` gains only a generic `register_delta_handler` hook; deltas auto-approve (`AUTO_APPLIED_ROW_DELTA`) — live documents don't queue for review.
  - **D2 Sync contract**: strictly additive v1.1 extension — new tool_codes ride the existing batch push; `mon01_row_update` delta records; inbox gains `tracker_rows: []` via the `dip_schedule`/`_merged_cursor` precedent.
  - **D3 Module placement**: new `monitoring` app above `mobilization`, below `syncapi | reporting`; **TallySheet/NonComplianceRecord live in `monitoring` despite REP-06/07 IDs**; `ReportInstance`/`ReportFacts`/`PaymentSheet` in `reporting`; `ai_gateway` alongside `forms_engine`; `integration` topmost.
  - **D4 Facts documents**: `ReportFacts` immutable + versioned; one deterministic builder per template (`FACTS_BUILDERS` registry), approved-only sources per ADD-REP §1.2; numeric post-check blocks approval until edit or justified override.
  - **D5 AI choke point**: `ai_gateway.capabilities()/draft_section()/extract_table()`; `AI_TIER` env none|a|b; compose `ai` profile; graceful degradation is a tested requirement, not a hope.
- **ADD-REP open items resolved as v1 assumptions** (overview records them too): reason codes = editable placeholder; weekly report = per project per week; payments = single-role approval.
- **Phase 14**: all remaining items (CI, perf, a11y, i18n, Playwright, coverage gate, prod compose) deferred to phase 25 by decision 2026-07-24 — running them once against the finished surface instead of twice.
- `docs/extension-mechanics.md` remains the per-tool integration recipe; phases 16–24 follow it verbatim.
