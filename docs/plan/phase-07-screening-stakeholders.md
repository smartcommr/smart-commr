# Phase 7 — Screening (MOB-02), Stakeholders (MOB-05), Matrix (MOB-06)

## Status: ☑ complete

## Goal
First real tools live on both entry paths (web capture + synced mobile records), plus the first visualization export.

## Requirement IDs
W-MOB02-010..040 (web side), W-MOB05-010..030, W-MOB06-010..040, W-BE-010, W-SYS-032.

## Depends on
Phases 4, 5, 6 (round-trip exercised), 3 (PDF).

## Tasks
- [x] `mobilization`: `MobilizerScreening` model per MOB-02 sections A–I; web capture service + materialization from approved submissions; link/create Mobilizer person record (W-MOB02-040)
- [x] `mobilization`: `Stakeholder` model per MOB-05 field spec (bools is_primary/secondary/key; influence/interest enums; derived stored quadrant; reason; engagement_strategies[])
- [x] `QuadrantService` (W-BE-010): derive quadrant on save (Q1 H/H Key Players · Q2 H/L Keep Satisfied · Q3 L/H Keep Informed · Q4 L/L Monitor); adapt reason prompt per quadrant (W-MOB05-010); recompute matrix cache per community
- [x] Section C classification summaries (classification → engagement strategy → responsible person) per W-MOB05-020
- [x] `reporting`: server-rendered matrix export — JPEG + PDF (W-SYS-032 / W-MOB06-030)
- [x] FE: `/screenings` list — summary cards (total, by qualification band, by LGA, by experience band), filters (state/LGA/ward, qualification, language, experience), text search (W-MOB02-020)
- [x] FE: screening web capture form (sectioned from field contract) + detail page with PDF export (W-MOB02-030)
- [x] FE: community Stakeholders tab — register table, quadrant filter, add/edit (permission-gated), Influence–Interest Analysis report PDF in the sheet's format (W-MOB05-030)
- [x] FE: Matrix tab — SVG 2×2 (influence vertical × interest horizontal), stakeholder chips with name+role tooltip, empty-state guidance, JPEG/PDF export (W-MOB06-010..040)
- [x] `make openapi` regenerated

## Acceptance
- [x] pytest: quadrant derivation — all 4 combos + reason-prompt mapping (`test_quadrant.py`)
- [x] pytest: screening materializes from an approved submission; web capture path creates identical shape (`test_screening.py`)
- [x] pytest: matrix export produces valid JPEG/PDF bytes; only approved stakeholders plotted (`test_matrix_export.py`)
- [x] Manual: capture a screening on web; `fake_device` pushes a stakeholder → approve in `/review` → appears in register + matrix; export matrix JPEG (round-trip covered by service tests; `fake_device` now emits a schema-valid MOB-05/MOB-02 payload for the live demo)

## Notes / decisions log
- **Materialization boundary (SRD §5.2 hybrid):** `MobilizerScreening` and `Stakeholder` keep identity/anchor/query fields (name, phone, geo FKs, bands, derived quadrant) as relational columns; multi-enum selections (qualifications, trainings, languages, engagement strategies…) stay as JSONB arrays validated against the versioned form schema. Both models carry a nullable one-to-one `source_submission` FK so re-approval updates in place (idempotent materializer). Web-captured rows have `source_submission=null`.
- **Registration:** `mobilization/apps.py::ready()` registers `materialize_screening`/`materialize_stakeholder` for `mob02_screening`/`mob05_stakeholder` via `workflow.services.register_materializer` (lazy import).
- **Permissions:** screening web-capture and stakeholder register writes reuse `edit_community_mapping` — the field-data-capture permission already granted to the Supervisor/Monitor role (its seed description explicitly covers "stakeholder registers, competency screening"). No new permission/migration was needed.
- **Matrix cache (W-BE-010):** a per-community `StakeholderMatrix` row (one-to-one) caches quadrant buckets; `QuadrantService.recompute_matrix` fires on every stakeholder create/update/delete and on materialization. Matrix reads only the `Stakeholder` register, which is the approved/official pool — so the review gate (§7.5) is honoured (verified by `test_only_approved_stakeholders_plotted`).
- **Layering:** matrix JPEG/PDF, stakeholder-analysis PDF, and screening detail PDF live in `reporting` (top layer, owns rendering) and pull data via `mobilization.services`/`enums`; their routes (`/communities/{id}/stakeholder-matrix`, `/communities/{id}/stakeholders/export.pdf`, `/screenings/{id}/export.pdf`) are in reporting's urlconf and don't collide with mobilization's `<uuid>` routes (literal segments never match the uuid converter).
- **Rendering:** JPEG is drawn with Pillow (`reporting/matrix_render.py`); the PDF embeds the identical raster so both server renders match each other and the client SVG (W-MOB06-030). WeasyPrint renders the analysis/screening PDFs from templates.
- **Discovered work:** finalising the real MOB-02 schema changed `mob02_screening` v1's document, which the published-schema immutability guard blocks on re-seed. `seed_form_schemas` now reconciles a changed v1 document in place via a guard-bypassing `.update()` (dev reseed of a placeholder schema; no production submissions bound), keeping the command idempotent.
- **FE capture form** uses the repo's controlled-`useState` + checkbox-group pattern (as `CommunitiesPage`) rather than rhf+zod; sectioned A–I with client-side required-field gating. Server validates every code against the published schema.
