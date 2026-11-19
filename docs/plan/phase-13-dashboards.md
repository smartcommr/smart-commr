# Phase 13 — Dashboards, Audit Explorer, Donor Experience

## Status: ☑ done

## Goal
Aggregate views over approved data close the loop; any dashboard number traces to its contributing records; the donor role works end-to-end.

## Requirement IDs
W-DASH-010..040, W-SYS-004 (verification), W-SYS-041 (Audit Explorer), W-NFR-006.

## Depends on
Phases 7–12 (data sources).

## Tasks
- [x] `reporting`: dashboard aggregate services — **approved records only by default**; manager-only "operational (unreviewed)" toggle, clearly labelled in the response (W-DASH-040) — `DashboardService` composes `CommunityService.dashboard_summary` (projects) + `MobilizationDashboardService.project_summary` (mobilization); source services only scope, reporting owns the gate
- [x] `GET /api/v1/dashboards/mobilization/{project}`: communities mapped/assessed/prioritized, stakeholders by quadrant, plans by status across the plan families, screening totals, resources functional/non-functional, DIP by status (W-DASH-010)
- [x] Provenance drill-down: widget value → contributing approved record ids + entity_type (`GET …/provenance?widget=<dotted leaf key>`) (W-NFR-006 ≤ 5 min path)
- [x] `audit`: Audit Explorer — pure query in `audit.services.AuditService.search`, gated entry point `identity.services.search_audit` (VIEW_AUDIT), endpoint `GET /api/v1/identity/audit` (W-SYS-041)
- [x] FE: `/dashboards` project overview widgets (SummaryCards + accessible meter breakdowns, no chart lib) with the manager operational toggle + provenance drill-down panel; same `DashboardWidgets` embedded in the project-hub Overview tab; community hub Resources tab summary chips (functional vs non-functional — W-DASH-020)
- [x] FE: Audit Explorer screen (admin, `/settings/audit`) — filter by actor/entity/verb/date range, offset pagination, deep-linked from provenance (`?entity_type=…`)
- [ ] FE [S]: Leaflet geographic view (W-DASH-030) — **cut** (time-boxed). The endpoint already returns `geo_points` (id/name/lat/lng/accessibility) so the map is a thin later addition; see decisions log
- [x] Donor e2e: donor role sees dashboards only; PII-free payloads verified structurally (W-SYS-004)
- [x] `make openapi` regenerated

## Acceptance
- [x] pytest: every widget query excludes unapproved records; operational toggle changes counts and is manager-gated (`test_dashboards.py::test_project_summary_counts_approved_only`, `test_operational_toggle_adds_unreviewed_counts`, `test_operational_toggle_is_manager_gated`)
- [x] pytest: donor session receives zero PII fields anywhere; non-dashboard routes 403 (`reporting/tests/test_dashboards.py::test_dashboard_payload_is_pii_free`, `test_donor_denied_on_gated_non_dashboard_services`)
- [x] pytest: drill-down returns the exact contributing record set for a widget value (`test_provenance_returns_contributing_ids`, `test_mapped_count_and_provenance_ids_match`, `mobilization/tests/test_dashboards.py::test_provenance_*`)
- [ ] Manual: click a dashboard number → contributing approved records via Audit Explorer in under 5 minutes (W-NFR-006) — *automated equivalents pass; the FE provenance panel + "Trace in Audit Explorer" deep-link (`?entity_type=…`) implements the path; live browser walkthrough still recommended before demo*

## Notes / decisions log
- **Aggregates live in the owning modules; reporting composes.** No cross-module model imports: `reporting.DashboardService` (top layer) calls `projects.CommunityService.dashboard_summary` (community "mapped" + geo points) and `mobilization.MobilizationDashboardService.project_summary` (everything mobilization owns). Mirrors the existing `_resources()` export fan-out. `make lint-imports` stays 12/12.
- **Access gate lives once, in reporting.** `DashboardService` runs `authorize(VIEW_DASHBOARDS)` and, for the operational toggle, `authorize(REVIEW_SUBMISSIONS)`; the source aggregate methods only geo/project-scope their querysets (documented on each). Field Worker (no perms) → 403; Donor (view_dashboards) → 200 approved-only; Manager → operational toggle.
- **"Approved" is three mechanisms, unified in the response.** Mobile-captured tools (screening, stakeholders, resources, needs, prioritization) materialize only after review, so existence == approved and there is no unreviewed pool to leak. Web plans count `PlanStatus.FINAL`; DIP counts `DIPStatus.APPROVED`. The operational toggle adds DRAFT/SUBMITTED for the status-bearing web tools only — that is where counts demonstrably change.
- **Screening totals are programme-wide, not project-scoped.** `MobilizerScreening` has geo FKs but no project link (competency roster), so `screening_total` is the geo-scoped count, shown on the project overview as a programme figure.
- **Provenance keys are dotted leaf keys** matching the summary shape (`stakeholders.q1_key_players`, `plans.action.final`, `dip.approved`, `communities.mapped`, …). One dispatch maps key → (entity_type, scoped queryset); `.draft`/`.submitted` buckets require the manager gate. The response carries `entity_type` + `record_ids` so the FE deep-links into the Audit Explorer (`?entity_type=…`) — the P-QA-7 ≤5-min trace.
- **Audit Explorer placement (layering).** `audit` is the lowest layer and cannot import `identity`, so a permission-gated endpoint can't live there. The pure, filtered, newest-first query is `AuditService.search` (audit); the gate `search_audit` (VIEW_AUDIT) lives in `identity.services` (identity legally imports audit — `authorize` already records audit events) and backs `GET /api/v1/identity/audit`. New permission `VIEW_AUDIT`, granted to Instance Super Admin via `identity/migrations/0007_grant_view_audit.py` (no model migration — `Role.permissions` is a plain-CharField ArrayField).
- **Dashboards are PII-free by construction.** The payload is pure aggregates + record UUIDs + place names — no person fields — so donor sessions get zero PII without needing `PIISerializerMixin` here. A recursive structural test asserts no PII keys anywhere.
- **Leaflet [S] cut.** Time-boxed; the endpoint already ships `geo_points`, so a later Leaflet layer is additive (needs an npm dep + tile source — W-NFR-008 keeps deps minimal).
- **Discovered / pre-existing:** generated the missing `reporting/migrations/0002_alter_exportjob_export_format.py` (ExportFormat gained JPEG/PDF choices in an earlier phase without a migration) to keep `makemigrations --check` clean. Unrelated to Phase 13 scope. The `DIPSubmitView` spectacular "unable to guess serializer" note is likewise pre-existing (Phase 12).
- Tests: full suite **363 passing**; `make lint`, `make lint-imports` (12 contracts) green; FE `typecheck` + `build` clean; `make openapi` regenerated.

### Enhancement — premium interactive dashboard (post-phase, same session)
- **Charting: Recharts** added to the FE (lazy-loaded — lands in the `DashboardWidgets` chunk, not initial load). Chart palette is the **dataviz reference instance, validated with the skill's script** (adjacent pairlist, both modes: worst CVD ΔE 9.1 light / 8.4 dark; normal-vision 19.6 / 19.3). Categorical hues are pinned per metric (`palette.ts` `METRIC_SLOT`) — colour follows the entity, so a legend toggle never repaints survivors. Chart chrome (axis/grid/tooltip) wears design tokens, never a series colour. Light-mode sub-3:1 hues carry the mandated relief (direct value labels + always-present legend + KPI tiles).
- **Interactivity (W-DASH-010, W-NFR-006):** a single filter row above the charts scopes everything below — date presets (all/30/90/365/YTD) + custom from/to, interval (day/week/month), and the manager operational toggle. Refetch keeps the frame (`keepPreviousData` + reduced opacity, no skeleton flash).
- **Backend date + time-series:** `date_from`/`date_to` (created_at window) thread through `project_summary`, community summary, and provenance so every widget agrees on the slice, and the drilled ids match the number clicked. New `GET …/timeseries?interval=&date_from=&date_to=` returns per-period counts for communities/stakeholders/needs/plans_final/dip_approved/screenings, aligned by `reporting.DashboardService.timeseries` onto one sorted period axis (missing → 0) for multi-line plotting. Gated by VIEW_DASHBOARDS; inherently approved-only.
- **Charts:** activity-over-time multi-line (date-driven, series legend-toggle, cumulative toggle, crosshair tooltip); coverage funnel (sequential HBar mapped→assessed→prioritized); stakeholder 2×2 quadrant grid; plans-finalized-by-family HBar; resources functional/non-functional and DIP-by-status HBars — every mark clicks through to the provenance panel → Audit Explorer.
- Tests: **368 passing** (+5: date-window narrows counts, provenance honours window, timeseries buckets by interval, aligned-series shape, timeseries gate). `make lint`, `make lint-imports` (12), FE `typecheck` + `build`, `make openapi` all green. Live browser eyeball (dataviz step 7) still recommended before demo.
