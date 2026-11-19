# Phase 60 — Middleware reference API: indicator metadata, filtered pull, developer guide

## Status: ☑ done

## Goal
Let the DHIS2 middleware set itself up and pull data on its own schedule, not just wait for the push. Asked 2026-10-28:
- an endpoint the middleware can call for the list of indicators and the option lists, for setup and reference on its own side;
- a pull endpoint for the computed indicators;
- documentation that can be handed to the middleware developer.

The pull itself existed since phase 58 (`aggregates/indicators`). This phase adds filters to it rather than a second path.

## Requirement IDs
W-REP-007 (aggregates feeding the DHIS2 mapping), W-SYS-002 (permission at the service layer), W-BE-001 (module boundaries), arch §7.5 (approved-only), I-ADR-002/008 (one-way; mapping lives in the middleware), contract v1 §8 (additive only).

## Depends on
58.

## Tasks
- [x] `refdata.services.option_lists_detail(codes)` (name, ordered items, `active`, one read) and `lga_index()` (active states and LGAs by code)
- [x] `reporting.indicators.category_set()`: each indicator's category vocabulary (`total`, `sex` + `unknown`, the fixed `functional`/`existing` pair, or an option list). `UNKNOWN_SEX` constant
- [x] `IndicatorService.metadata(requester)`: catalogue + `category_options` per indicator, `category_sets`, `option_lists`, `org_units`, the caller's `projects`, and a sha256 `fingerprint`. Gated by `view_dashboards`
- [x] `IndicatorService.approved_snapshot(…, filters)`: `indicator`, `project`, `state_code`, `lga_code`. A filtered document is `complete: false` and echoes `filters`. An unknown code is `VALIDATION_ERROR`
- [x] `GET /api/v1/public/indicators/metadata` (`aggregates:read`, `PublicReadService.indicator_metadata`); pull view passes the new filters
- [x] Docs: `docs/dhis2-middleware-developer-guide.md` (hand-off); contract §1.1, §4a filters, new §4b, §8; `dhis2-indicator-push.md` cross-links; integration README
- [x] Tests: refdata helpers, metadata contents, fingerprint stability, gating, project scope, the filtered pull, and both public endpoints over HTTP

## Acceptance
- [x] Metadata lists all 25 indicators with the exact category codes their values can carry, retired option codes flagged inactive
- [x] The fingerprint is stable across reads and moves when an option item is added
- [x] Metadata projects and pulled values are cut to the token principal's projects
- [x] Each pull filter narrows `values`, and a filtered pull is never `complete: true`
- [x] No token → 401; wrong scope → 403; `aggregates:read` → 200
- [x] `make test`, `make lint`, `make lint-imports`, `make fe-test`

## Notes / decisions log
- **No new scope.** Metadata rides `aggregates:read`, so the token `bootstrap_middleware` already issues keeps working.
- **Filters, not a second path.** `aggregates/indicators` stays the single pull. Filtering happens after the computation, except `project`, which narrows the communities first. The push is untouched and always `complete: true`.
- **401/429 are DRF's `{"detail": …}`,** not the envelope (authentication and throttling run before the view). The guide says so rather than pretending otherwise.
