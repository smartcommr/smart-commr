# SMART CoMM-R Platform — Build Plan Overview

This repo digitizes eHealth Africa's CoMM-R framework. Phases 1–14 decomposed the Mobilization component (Web SRD v1.0); phases 15–25 complete the product to the v1.2 requirement set: the Monitoring component (SRD v1.1), the Reporting component (ADD-REP v1.2), the optional AI tiers, and the DHIS2 Integration seam. Each phase is demo-able with tests green.

**Requirement source of truth:** `docs/srd/srd_web.md` (v1.1 — IDs `W-SYS-…`, `W-MOBnn-…`, `W-MON-…`, `W-BE-…`, `W-UI-…`, `W-NFR-…`) plus `docs/srd/srd_addendum_reporting.md` (v1.2 — `W-REP-…`, `M-REP-…`), governed by `docs/srd/architecture.md` (ADRs `P-ADR-…`/`I-ADR-…`, quality scenarios `P-QA-…`/`I-QA-…`). Functional flows: `docs/srd/frd_web.md` / `docs/srd/frd_mobile.md` (`FR-W-…`, `FR-M-…`). The mobile sync contract this backend serves is `docs/srd/srd_mobile.md` §5 + `docs/sync-contract-v1.md`.

**Scope boundary:** the DHIS2 Integration Middleware is a separate subsystem (own FastAPI repo, SAD §6.5–6.6). This repo builds only the platform-side seam (phase 24): scoped tokens, approved-only public read API, signed webhooks, form-definition replication receive.

## Architecture recap

The backend is a Django 5 modular monolith: apps live in `modules/` and are imported by short label (`modules/` is on `sys.path`); business logic lives exclusively in each module's `services.py`, which is the module's public interface — cross-module `models` imports are forbidden and enforced by import-linter (W-BE-001). All primary keys are UUIDv7 with `created_at/updated_at/created_by` on every row (W-BE-002). Endpoints are thin `APIView`s returning the `{status, message, data, error_code}` envelope via `APIResponse.from_service()`.

PostgreSQL 16 is the only store (P-ADR-010): relational anchor columns + schema-validated JSONB payloads for form/grid content. Media goes to MinIO via ≤15-min signed URLs (P-ADR-008). Mobile-captured tools arrive through the sync API (idempotent ≤200-record batches, three cursored pull streams — architecture §7.1) and pass the review state machine (`captured → … → approved`, §7.5); **only approved records feed dashboards, exports, and prefill**.

The frontend is React 18 + TypeScript (Vite), served by Django from `frontend/dist`; API types are generated from the DRF OpenAPI schema (`make openapi`) — never hand-written. Design tokens per W-UI-001.

## Execution protocol (for every build session)

1. Read this file; find the first phase whose Status is not ☑; read its phase file **and the SRD sections its Requirement IDs cite**.
2. Implement tasks in order, ticking `- [ ]` checkboxes as commits land; cite requirement IDs in commit messages (e.g. `feat(refdata): option-list CRUD (W-SYS-013)`).
3. A phase is done only when every Acceptance checkbox is ticked and `make test`, `make lint`, `make lint-imports` are green — then flip its Status here **and** in the phase file, in the same commit as the last change.
4. Discovered work is recorded in the current phase's *Notes / decisions log* or as a new checkbox in a later phase file — never done silently.

## Phase table

| # | Phase | File | Status | Depends on |
|---|-------|------|--------|-----------|
| 1 | Identity, RBAC & audit spine | [phase-01-identity.md](phase-01-identity.md) | ☑ | scaffold |
| 2 | Reference data | [phase-02-refdata.md](phase-02-refdata.md) | ☑ | 1 |
| 3 | Media, org onboarding (MOB-03), ToR (MOB-01), PDF foundation | [phase-03-organization.md](phase-03-organization.md) | ☑ | 1, 2 |
| 4 | Projects, communities (MOB-04), list-view kit, tabular exports | [phase-04-projects-communities.md](phase-04-projects-communities.md) | ☑ | 2, 3 |
| 5 | Forms engine + review workflow | [phase-05-forms-workflow.md](phase-05-forms-workflow.md) | ☑ | 1, 2, 4 |
| 6 | Sync API (mobile contract) | [phase-06-sync-api.md](phase-06-sync-api.md) | ☑ | 5 |
| 7 | Screening (MOB-02), stakeholders (MOB-05), matrix (MOB-06) | [phase-07-screening-stakeholders.md](phase-07-screening-stakeholders.md) | ☑ | 4, 5, 6 |
| 8 | Needs pipeline: ScoringService, MOB-09, MOB-10 | [phase-08-needs-scoring.md](phase-08-needs-scoring.md) | ☑ | 5, 6 |
| 9 | Resources (MOB-07), problem tree (MOB-11), problem analysis (MOB-12) | [phase-09-resources-problems.md](phase-09-resources-problems.md) | ☑ | 5, 6 |
| 10 | Plan tools I: RepeatableGrid, MOB-08/14/15 | [phase-10-plans-1.md](phase-10-plans-1.md) | ☑ | 4, 5 |
| 11 | Plan tools II: MOB-16/17/18/19 | [phase-11-plans-2.md](phase-11-plans-2.md) | ☑ | 10 |
| 12 | DIP planner (MOB-13) | [phase-12-dip.md](phase-12-dip.md) | ☑ | 6, 10 |
| 13 | Dashboards, Audit Explorer, donor experience | [phase-13-dashboards.md](phase-13-dashboards.md) | ☑ | 7–12 |
| 14 | Hardening & release | [phase-14-hardening.md](phase-14-hardening.md) | ☑ (closed by 25) | all |
| 15 | Requirements import v1.1/v1.2 + refdata delta | [phase-15-requirements-v12.md](phase-15-requirements-v12.md) | ☑ | 1–13 |
| 16 | Monitoring foundation: living trackers, MON-01, MON-05 | [phase-16-monitoring-foundation.md](phase-16-monitoring-foundation.md) | ☑ | 15 |
| 17 | MON-02, MON-03, MON-04 (digital), hub tab, widgets | [phase-17-monitoring-tools.md](phase-17-monitoring-tools.md) | ☑ | 16 |
| 17b | Forms rendering contract v1 (mobile-blocking, discovered work) | [phase-17b-rendering-contract.md](phase-17b-rendering-contract.md) | ☑ | 17 |
| 18 | Campaign execution: REP-07 tally + REP-06 non-compliance | [phase-18-campaign-execution.md](phase-18-campaign-execution.md) | ☑ | 16 (+12 DIP) |
| 19 | Reporting foundation: facts infra, ReportInstance, Studio, REP-01 | [phase-19-reporting-foundation.md](phase-19-reporting-foundation.md) | ☑ | 17, 18 |
| 20 | Narrative templates: REP-05, REP-02, REP-04 | [phase-20-narrative-templates.md](phase-20-narrative-templates.md) | ☑ | 19 |
| 21 | REP-03 Payment Sheet + official-pool exports | [phase-21-payments.md](phase-21-payments.md) | ☑ | 17, 19 |
| 22 | AI Gateway Tier A: facts-grounded drafting | [phase-22-ai-tier-a.md](phase-22-ai-tier-a.md) | ☑ | 19 |
| 23 | AI Tier B: attendance paper digitization | [phase-23-ai-tier-b.md](phase-23-ai-tier-b.md) | ☑ | 17, 22 |
| 24 | Integration seam (platform side) | [phase-24-integration-seam.md](phase-24-integration-seam.md) | ☑ | 19 |
| 25 | Hardening & release (closes 14) | [phase-25-release.md](phase-25-release.md) | ☑ | all |
| 26 | Project geographic scope & user↔project assignment | [phase-26-project-scoping.md](phase-26-project-scoping.md) | ☑ | 1, 2, 4, 6 |
| 27 | Submission payload display resolution (discovered work) | [phase-27-payload-display.md](phase-27-payload-display.md) | ☑ | 5, 17b |
| 28 | Community hub IA + community profile document (discovered work) | [phase-28-community-hub-ia.md](phase-28-community-hub-ia.md) | ☑ | 4, 7–12, 17, 19, 21 |
| 29 | Plan row identity, field-added activities, tracker re-sync (discovered work) | [phase-29-action-plan-field-capture.md](phase-29-action-plan-field-capture.md) | ☑ | 5, 10, 11, 16, 17 |
| 30 | Reference data that actually propagates (discovered work) | [phase-30-reference-data-propagation.md](phase-30-reference-data-propagation.md) | ☑ | 2, 5, 10, 11, 29 |
| 31 | The Implementation Plan tool finished: tracker vocabularies, roll-ups, row history (discovered work) | [phase-31-tracker-row-vocabulary.md](phase-31-tracker-row-vocabulary.md) | ☑ | 2, 5, 16, 17, 29, 30 |
| 32 | The rest of the roll-ups, the by-id reads, and the bundled form documents (discovered work) | [phase-32-rollups-and-by-id-scope.md](phase-32-rollups-and-by-id-scope.md) | ☑ | 2, 16, 17, 30, 31 |
| 33 | The Transition Road Map gains a field leg; `date_range` populated (discovered work) | [phase-33-transition-roadmap-field-capture.md](phase-33-transition-roadmap-field-capture.md) | ☑ | 5, 10, 11, 17, 29 |
| 34 | The Transition Tracker reaches the handset; a second inbox slot (discovered work) | [phase-34-transition-tracker-mobile.md](phase-34-transition-tracker-mobile.md) | ☑ | 16, 17, 31, 33 |
| 35 | Field reporting: REP-01/02/05 gain a handset leg and land in the Studio (discovered work) | [phase-35-field-reporting-capture.md](phase-35-field-reporting-capture.md) | ☑ | 5, 6, 17b, 19, 20, 33, 34 |
| 36 | Field reporting: the review surface, filters, comments, Word and zip exports | [phase-36-field-reporting-review.md](phase-36-field-reporting-review.md) | ☑ | 35 |
| 37 | Field reporting: AI project synthesis and enhanced narratives | [phase-37-field-reporting-ai.md](phase-37-field-reporting-ai.md) | ☑ | 22, 36 |
| 38 | Weekly and Monthly rolled up from the field's Activity Reports; Activity first | [phase-38-field-report-rollups.md](phase-38-field-report-rollups.md) | ☑ | 35, 36, 37 |
| 39 | Attendance anchored to its activity; REP-03 gains a field leg held on attendance | [phase-39-attendance-anchor-and-payment-field-leg.md](phase-39-attendance-anchor-and-payment-field-leg.md) | ☑ | 17, 20, 21, 23, 35, 38 |
| 40 | The paper payment sheet: photographed at the venue, transcribed by finance | [phase-40-paper-payment-sheet.md](phase-40-paper-payment-sheet.md) | ☑ | 21, 23, 39 |
| 41 | A paper sheet is a page bundle: 160 payees over 16 continuation sheets, one record | [phase-41-multi-page-paper-sheets.md](phase-41-multi-page-paper-sheets.md) | ☑ | 23, 39, 40 |
| 42 | Both signed sheets in the Activity Report: the register and the payment sheet | [phase-42-payment-sheet-in-the-activity-report.md](phase-42-payment-sheet-in-the-activity-report.md) | ☑ | 20, 39, 40, 41 |
| 43 | Both signed sheets as Excel, in eHA's own payment template | [phase-43-sheet-excel-exports.md](phase-43-sheet-excel-exports.md) | ☑ | 17, 21, 40, 41 |
| 44 | The team files its own DIP days from the handset; the planner keeps the header | [phase-44-field-day-plans.md](phase-44-field-day-plans.md) | ☐ | 6, 10, 12, 17 |
| 45 | Was this day achieved? A day outcome, recorded from the field, shown everywhere | [phase-45-day-outcome.md](phase-45-day-outcome.md) | ☐ | 12, 16, 44 |
| 46 | Every DIP day belongs to a field user; the planner assigns it | [phase-46-every-day-has-an-owner.md](phase-46-every-day-has-an-owner.md) | ☑ | 12, 44 |
| 47 | The campaign day, executed as it happens: REP-07 v2, REP-06 as the revisit tool, the tally report + Excel | [phase-47-campaign-day-v2.md](phase-47-campaign-day-v2.md) | ☑ | 12, 18, 43, 44, 46 |
| 48 | Attendance and the payment sheet are Reporting, not Monitoring (web IA) | [phase-48-attendance-and-payments-are-reporting.md](phase-48-attendance-and-payments-are-reporting.md) | ☑ | 21, 28, 39 |
| 49 | Activity pictures: taken in the field, printed in the report (contract §7.18) | [phase-49-activity-pictures.md](phase-49-activity-pictures.md) | ☑ | 35, 36, 42 |
| 50 | An activity's gallery and MOVs, from the plan and tracker rows (web) | [phase-50-activity-gallery-and-movs.md](phase-50-activity-gallery-and-movs.md) | ☑ | 23, 29, 39–43, 49 |
| 51 | Report Studio: accept every AI enhancement at once; back to top | [phase-51-studio-accept-all-and-back-to-top.md](phase-51-studio-accept-all-and-back-to-top.md) | ☑ | 37 |
| 52 | Excel imports (communities, every plan grid, DIP days), one community per place, search on every list | [phase-52-excel-imports-uniqueness-and-search.md](phase-52-excel-imports-uniqueness-and-search.md) | ☑ | 2, 4, 10–12, 26 |
| 53 | Project-scoped RBAC: users see only their assigned projects; super admin exempt; "no permission" redirects home | [phase-53-project-scoped-rbac.md](phase-53-project-scoped-rbac.md) | ☑ | 1, 4, 26 |
| 54 | Reference data edit & delete: geography, registries, vocabularies; complete in-use checks; deletions reach devices | [phase-54-refdata-edit-delete.md](phase-54-refdata-edit-delete.md) | ☑ | 2, 30 |
| 55 | Discipline on the screening: MOB-02 v3, a `disciplines` reference list, web + mobile | [phase-55-screening-discipline.md](phase-55-screening-discipline.md) | ☑ | 2, 5, 30 |
| 56 | Notifications: the module, grouped review-queue and Report Studio notices, the web bell and settings | [phase-56-notifications-in-app.md](phase-56-notifications-in-app.md) | ☑ | 1, 5, 19, 24, 53 |
| 57 | Notification email: immediate + digest, one-click unsubscribe, bundled send-only mail server, deliverability guide | [phase-57-notification-email.md](phase-57-notification-email.md) | ☑ | 56 |
| 58 | CoMM-R indicators to DHIS2: approved-only monthly snapshot, daily + manual push to the bundled middleware, pull API, payload guide | [phase-58-indicator-push.md](phase-58-indicator-push.md) | ☑ | 24, 53, 56 |
| 59 | CoMM-R indicator capture gaps: food sources, advocacy sex and method, water functionality | [phase-59-indicator-capture-gaps.md](phase-59-indicator-capture-gaps.md) | ☐ | 58 |
| 60 | Middleware reference API: indicator metadata endpoint (catalogue, category codes, option lists, org units, projects), filtered indicator pull, developer hand-off guide | [phase-60-middleware-reference-api.md](phase-60-middleware-reference-api.md) | ☑ | 58 |
| 61 | CoMM-R Indicator Framework v2: campaign indicators 21–25, renumbering, values per settlement, eHA Master List of Settlements in the geo seed | [phase-61-indicator-framework-v2.md](phase-61-indicator-framework-v2.md) | ☑ | 58, 60 |

Phases 7–9 are parallelizable after 6; phases 11 and 12 after 10. In the v1.1/v1.2 stretch: **17 ∥ 18** after 16; **20 ∥ 21 ∥ 22** after 19; **23 ∥ 24** after their respective dependencies.

## Standing risks / open items

- **Option-list seed** (`refdata/fixtures/commr_option_lists_seed.json`) must be authored from SRD Appendix A (~52 lists) in Phase 2 — item codes are immutable once referenced, so get eHA sign-off on codes early.
- **Nigeria geo seed**: vendor a vetted open states/LGAs dataset (Apache-2.0-compatible) with provenance noted; wards/settlements arrive via the CSV import path.
- **Sync payload shapes**: behaviourally specified only — Phase 6 authors the concrete JSON schemas and freezes a versioned OpenAPI slice as the Flutter team's contract.
- **Scoring edge cases** (conditional indicators in `max_possible`, vulnerable-households >10% rule) are pinned by the Phase 8 golden fixtures; that corpus is shared verbatim with the mobile repo (SRD-M M-NFR-007).
- **First super-admin bootstrap** vs onboarding-gate detection — decide in Phase 3.
- **Materialization boundary** per mobile-captured tool (JSONB payload vs typed rows) — fix in Phase 5 using SRD §5.2's model table.
- Letterhead/branding assets for PDF templates needed from eHA before Phase 3 polish. Leaflet geographic dashboard is [S]hould — cuttable.

### v1.1/v1.2 stretch (phases 15–25)

- **Non-compliance reason codes** (ADD-REP Open Item 1): **closed in phase 47 (2026-09-19)** — eHA's IPD NC-1 form enumerates them (child absent E1 1–6, non-compliance E2 1–9, who intervened I 1–4); the lists are seeded from it and the placeholder code is retired, not deleted (W-SYS-012 still applies to edits).
- **Weekly report cadence** (Open Item 2): **closed in phase 38 (2026-09-06)** — the cadence is the ISO week and the scope is the project, narrowable to a state, an LGA, chosen communities or one field officer; the weekly is generated from the week's approved Activity Reports (W-REP-012).
- **Payment approval** (Open Item 3): assumed single-role (`manage_payments`) for v1 — shipped in phase 21 as `draft → finalized`, with room for a second-person state between them. Phase 39 added two states either side of that pair for the field leg (`awaiting_attendance`, `rejected`) and did **not** touch the approval question: a second-person state still drops between `draft` and `finalized` exactly as it would have. `manage_payments` is granted to the Instance Super Admin only; eHA's finance officer needs a purpose-made role at runtime (W-SYS-002). Confirm the finance policy with eHA before release.
- **MON-01/03 prefill source** (confirmed assumption, pending eHA): the Monitoring workbook says MON-01 auto-populates from a "Monitoring Plan template in the Mobilization component," but no such distinct tool exists. **MOB-08 Action Planning is the adopted source** (MON-03 ← MOB-18); columns MOB-08 lacks (activity description, dates, frequency of reporting) seed blank-but-editable. Confirm with eHA whether a dedicated M&E/Monitoring Plan tool is intended — if so it slots into the same `PlanService` prefill seam without rework. Full explanation: `docs/monitoring-component-explained.md`.
- **"Edit own until approved" is under-specified in the SRD** (found 2026-07-29 by the Flutter team): **M-MOB05-040** promises "add/edit own records until approved", while **M-DATA-003** only defines a mechanism for edits *after rejection* — the `synced → approved` window was never specified, and nothing implemented it on either side. Closed in phase 25 as sync-contract **§7.6** (`supersedes` on the push record, additive). The window deliberately closes when a supervisor **claims** the record rather than when it is approved, so a reviewer never has a record change under their hands; that is marginally narrower than M-MOB05-040's wording and **needs eHA confirmation**. If they want the literal reading, the change is small and localized (allow `under_review`, release the reviewer's claim).
- **MON-05 has no scope model** (found 2026-08-30, phase 32): `DisseminationChecklistService.list` returns every checklist on the instance, and its writes gate on `MANAGE_MONITORING` with no project check. Phase 32 deliberately did not half-fix it — scoping one by-id read while the list beside it stays open reads as done when it is not. The rest of that note is closed: the two remaining roll-ups and the two genuinely unscoped by-id reads landed in phase 32. (`get_tally` and `get_record` were named there in error — both already run `_scoped_campaign`.)
- **Cross-check golden fixtures** — landed in phase 18 at `modules/monitoring/tests/golden/campaign_crosschecks/` (10 fixtures pinning code + path + message per rule); shared verbatim with the mobile repo (M-REP-002 device/server parity), same discipline as the scoring corpus. `REVISIT_DATE_REQUIRED` is an added rule beyond the workbook's three, and a revisit-vs-absent arithmetic rule was deliberately left uninvented — both for eHA confirmation.
- **AI model selection**: Tier A 7–9B text model and Tier B VLM must pass a licence audit (P-ADR-009) and, for Tier B, the SAD §13.1 pre-build benchmark on 20–30 real sheets before accuracy is quoted anywhere. Phases 22/23 shipped both tiers with `AI_TEXT_MODEL` = `qwen2.5:7b-instruct-q4_K_M` and `AI_VISION_MODEL` = `qwen2.5vl:7b` as **placeholders**; the choice is an env var, so the audit gates enablement, not the code. Phase 23 smoke-tested the VLM live (pipeline works; ~125 s per sheet warm, CPU-only) and added a selection criterion the audit alone would have missed: **`qwen2.5vl:7b` reports confidence 1.00 on every cell, including ones it reads wrong**, so with that model the confidence highlight is inert and the human row review is the only protection. Phase 22's live-drafting acceptance item still waits on the text-model choice.
- **Middleware contract**: frozen in phase 24 as `docs/integration-contract-v1.md` plus the `/api/v1/public/*` slice of `frontend/openapi.json` — the seam contract for the (separate) DHIS2 middleware team, the single most important interface in the programme (SAD §4.2). Two things need eHA/middleware confirmation before that team's mapping catalogue is populated: (a) the **org-unit codes** published on aggregates and submissions are the platform's own `refdata` geo codes, so the Nigeria geo seed's codes must be the ones eHA wants to key DHIS2 crosswalks on; (b) the campaign aggregate is currently the *only* aggregate family exposed (ADD-REP §6's "approved tally aggregates first") — further families are additive paths under `/api/v1/public/aggregates/`. *Phase 58 added the second, `aggregates/indicators` (the CoMM-R Indicator Framework), also pushed daily as the `indicators.snapshot` webhook to the bundled middleware container — `docs/dhis2-indicator-push.md`.*
- **Phase 14 leftovers** were deferred into phase 25 (decided 2026-07-24) and are **all closed** as of 2026-07-30, across three increments: CI + quality gates + performance; Playwright + accessibility; i18n + the deployment drill + the doc freeze.
- **Three display branches ship exercised only by synthetic fixtures** (phase 27): no seeded document uses the `photo`, `voice_note` or `signature` widgets, and the `stakeholder`, `organization` and `health_facility` reference entities are in the contract vocabulary but unused by any tool. The payload display resolver handles all of them and has tests, but nothing in the real corpus exercises those paths — the first document to use one is the first real proof. Worth knowing before pilot rather than after.
- **Fresh-VM deploy (P-QA-3) is the one open owner task.** Phase 25 proved `docker-compose.prod.yml` from clean volumes, executed the backup→destroy→restore drill, and fixed four deployment defects it uncovered — but there is no VM here, so the fresh-host steps and the Let's Encrypt round trip are unrehearsed. TLS itself *was* rehearsed end to end against Caddy's internal CA. `docs/deployment.md` §7 says exactly what was and was not run.
- **The edge is Caddy** (SAD's documented default), chosen over nginx-proxy + acme-companion to avoid putting the Docker socket in an internet-facing container on an instance holding health PII. nginx + certbot remain available behind `--profile nginx-edge`.
- **A deployment needs TWO DNS names** — the app and a media host. Media is PUT/GET directly between browser and MinIO over signed URLs (P-ADR-008), so object storage must be browser-reachable over TLS on a name whose certificate is valid; it must be a subdomain, because SigV4 covers the whole URI and a path rewrite invalidates the signature. `MINIO_PUBLIC_USE_TLS` is separate from `MINIO_USE_TLS` for the same reason. Missed until the deploy guide was written — production had no working media before that.
- **Hausa translation is a first pass, not a translation.** `frontend/src/lib/i18n/messages/ha.json` covers common UI vocabulary and deliberately omits programme terminology; missing keys fall back to English by design. eHA to complete it. Reference-data labels are database-side (`name_ha`) and need no redeploy.
- **Deferred foreign keys** (found 2026-07-30 in phase 25): Django creates Postgres FKs `DEFERRABLE INITIALLY DEFERRED`, so `except IntegrityError:` around a `save()` never fires — the violation lands at `COMMIT`. Any new code that means to catch a bad reference must call `common.db.assert_constraints()` inside a savepoint. Five handlers were silently dead before this was found.
