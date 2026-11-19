# Phase 9 — Resources (MOB-07), Problem Tree (MOB-11), Problem Analysis (MOB-12)

## Status: ☑ complete

## Goal
The remaining mobile-captured tools are reviewable and browsable on web; the root-cause prefill seam (MOB-11 → MOB-12) works.

## Requirement IDs
W-MOB07-010/020, W-MOB11-010..030, W-MOB12-010.

## Depends on
Phases 5, 6.

## Tasks
- [x] `ResourceMappingEntry` (community FK, completed_by) + child `ResourceItem` rows — materialized from approved submissions
- [x] `ProblemTree` (community FK, core_problem, causes/effects JSONB trees ≤ 2 levels) with depth validation
- [x] `ProblemAnalysisEntry` (community FK, rows JSONB per MOB-12 spec)
- [x] Root-causes auto-offer service: approved ProblemTree causes offered into Problem Analysis rows (W-MOB11-020)
- [x] Resource data feeds Advocacy prefill seam (`ResourceService.resources_for_prefill`, W-MOB07-020 — consumed in Phase 10)
- [x] FE: community Resources tab — list, status/availability filters, CSV export (W-MOB07-010)
- [x] FE: community Problems tab — SVG problem-tree render (effects above, trunk centre, causes below) + PNG/PDF export (W-MOB11-030); analysis table with category/priority filters + expandable rows (W-MOB12-010)
- [x] `make openapi` regenerated

## Acceptance
- [x] pytest: tree depth validation (reject > 2 levels); root-cause auto-offer returns approved-tree causes only (`test_resources_problems.py`)
- [x] pytest: review flow per tool (submission → approve → typed rows materialized) (`test_resources_problems.py`)
- [x] Manual: verified in browser — resources table (filters + CSV export), problem-tree SVG (effects/core/causes + sub-nodes, PNG/PDF), analysis table (filters + expandable rows). `fake_device` emits valid payloads for these tools too.

## Notes / decisions log
- **All three tools are mobile-captured** (per SRD): web owns list/detail/review/export only — no web capture forms. Rows materialize from approved submissions via `materialize_resources` / `materialize_problem_tree` / `materialize_problem_analysis`, registered in `apps.ready()`. Materializers are idempotent (resource child rows are rebuilt; header rows keyed by `source_submission`).
- **Problem-tree depth ≤2 enforced two ways:** the `mob11_problem_tree` form schema forbids grandchildren (`additionalProperties:false` on the child node), so a too-deep tree is rejected at submission validation; `ProblemTreeService.validate_tree()` provides the same guard for any non-sync path, and `_normalize()` defensively flattens anything deeper on materialize.
- **Root-cause auto-offer (W-MOB11-020):** since `ProblemTree` rows only exist post-approval, `ProblemTreeService.root_causes(community)` reads the table directly and returns distinct top-level + sub-cause texts — "approved-only" is satisfied structurally.
- **Resources CSV** reuses the tabular `ExportService` (registered `resources` resource with scoped `export_count`/`export_rows`), so the FE reuses the existing `ExportMenu` (async job + signed-URL download).
- **Problem-tree PNG/PDF** rendered server-side in `reporting/tree_render.py` (Pillow PNG; the PDF embeds the same PNG) so the web SVG and server renders agree (W-MOB11-030); layering-clean (reporting → mobilization.services).
- **Advocacy prefill seam (W-MOB07-020):** `ResourceService.resources_for_prefill(community)` returns distinct resource items; the Advocacy/Resource-Mobilization plan tools consume it in Phase 10/11.
- All mobilization tool schemas are now authored (no permissive skeletons remain in the MOB set).
- **The tree export now *is* the diagram (2026-08-26).** `tree_render.render_png` had drawn an indented bullet list, so "the web SVG and server renders agree" above held for the data but not the picture: what a reviewer saw on screen and what they exported were two different renderings. It now draws the SVG's layout — cause/effect cards with their sub-nodes, the trunk band, connectors, same palette — at print scale, wrapping long labels where the fixed-width SVG card ellipsises them. The tree PDF turned landscape at the same time; on portrait A4 the card text shrank below legibility.
- **Bold text silently died on Linux.** `_font(bold=True)`'s candidate list held macOS paths only, so in the container every bold string fell through to PIL's bitmap default — no em dash, which is why the exported title read `Problem Tree ▯ <community>`. (On macOS it resolved `Helvetica.ttc` index 0, i.e. regular weight, so bold never rendered anywhere.) Both lists now start with the DejaVu files that ship in the image; `font_is_real()` plus a test assert a `FreeTypeFont` resolved, so the fallback cannot come back unnoticed. 
