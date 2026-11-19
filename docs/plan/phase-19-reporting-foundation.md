# Phase 19 — Reporting foundation: facts infrastructure, ReportInstance lifecycle, Reports Studio, REP-01 Weekly

## Status: ☑ complete

## Goal
The facts-document infrastructure the whole Reporting component (and the AI tier) stands on — versioned immutable facts, the ReportInstance lifecycle, the numeric post-check, the Reports Studio — proven end-to-end on the simplest template, REP-01 Weekly. Everything in this phase works with AI absent; prose sections are empty rich text (ADD-REP §1.1: "instances without the AI tier: identical flow").

## Requirement IDs
W-REP-001, W-REP-002, W-REP-003, W-REP-004 (weekly gate), W-REP-005, REP-01 field spec, FR-W-070 (sans AI arms).

## Depends on
Phases 17 and 18 (facts sources: MON-01 rows, attendance GESI, MON-02 feedback, tally actuals).

## Tasks
- [x] Models in `reporting`: `ReportInstance` (template enum, project FK, period, scope JSONB, state drafting → in_review → approved, body `sections` JSONB — per section `{text, ai_drafted: false, model_tag, flags[], justifications[]}`, `prefill_overrides` JSONB, `approvals` JSONB, current_facts_version), `ReportFacts` (report FK, version unique-per-report, builder_version, built_at, `document` JSONB) — **immutable**: a `save()` guard forbids mutating persisted rows; regeneration writes version n+1
- [x] `reporting/facts.py`: `FACTS_BUILDERS` registry — one versioned deterministic builder per template over **approved records only**, reading down through `monitoring`/`mobilization` services per the ADD-REP §1.2 mapping table; `WeeklyFactsBuilder` v1 (locations covered, MON-01 activities updated in period, MOB-08/DIP targets vs approved tally/attendance achieved, MON-02 feedback/challenges, evidence links)
- [x] Facts build runs async (Celery) with progress (FR-W-070 step 1); facts-diff endpoint computes the JSON diff between versions for the "visible diff" UI; regeneration re-evaluates prose flags
- [x] **Numeric post-check** (W-REP-003): pure checker extracting numerals from prose (normalizing thousands separators / percent forms) against the numeral set of the current facts document; per-section flags persist; approval blocked while any flag is unresolved — resolve by edit or justify-and-override (audited)
- [x] Prefill-value edits (W-REP-005): `prefill_overrides` retains `{path, deterministic_value, edited_value, justification, actor, at}`; justification required for targets/achieved/GESI figures
- [x] Template registry (`reporting/templates_registry.py`): declared sections, prefill mapping, approval gate per template — phases 20/22 extend it without touching the lifecycle
- [x] Permissions `MANAGE_REPORTS`, `APPROVE_REPORTS` + grant migrations
- [x] Endpoints (ADD-REP): `CRUD /api/v1/reports/{template}`, `POST /api/v1/reports/{template}/{id}/facts` (regenerate), `GET …/facts-diff`, `POST …/approve`; approval stamps facts version + approver (P-QA-7 provenance)
- [x] FE `features/reports/`: **Reports Studio** — template gallery → instance list per template with state chips (drafting / in review / approved) → editor with facts panel side-by-side; prefilled elements editable-with-justification; prose sections as empty rich text (no AI affordances); inline numeric flags with resolve/justify UX; community-hub **Reports tab**
- [x] PDF export with org letterhead + logo via the existing WeasyPrint machinery; approved reports only
- [x] `make openapi` regenerated

## Acceptance
- [x] pytest: facts builder is deterministic (same inputs ⇒ same document) and reads approved records only; unapproved data provably absent
- [x] pytest: `ReportFacts` immutable — mutation attempt raises; regeneration creates version n+1 with a computable diff
- [x] pytest: a numeral in prose absent from facts flags the section and blocks approval; edit or justified override (audited) unblocks
- [x] pytest: prefill edit without justification rejected; deterministic value retained alongside the edit
- [x] pytest: approved weekly report carries facts version + approver; state machine rejects illegal transitions
- [x] Manual: create a weekly report for a period with approved phase-17/18 data → facts assemble async → edit → resolve a flag → approve → PDF with letterhead

## Notes / decisions log
- Weekly cadence/scope assumed **per project per week** (ADD-REP Open Item 2) — the facts builder's scope key; confirm with eHA before other templates inherit it. A `scope.community` narrowing is supported (the community-hub Reports tab uses it) and narrows every community-derived figure.
- The post-check runs mechanically on `ai_drafted` sections (none yet in this phase) and informationally on all prose — phase 22 flips nothing here, it only starts producing sections with `ai_drafted: true`.
- **Prefilled values are not stored on the instance.** They are read from the current `ReportFacts` through a dotted path at serialization time, and an edit is recorded against that same path in `prefill_overrides`. The deterministic value is therefore retained by construction (W-REP-005) rather than by remembering to copy it, and a facts regeneration automatically re-resolves every un-edited element.
- **A justified prefill override joins the allowed numeral set** for the post-check: once an edit is justified and audited it IS the report's figure, so quoting it in prose must not read as ungrounded. Decided 2026-07-26 (W-REP-003 ∩ W-REP-005).
- **The facts builder runs with the report author's scope, not the clicking user's.** Geo scope is an input to a builder, so using the current user would make the same report assemble different documents depending on who pressed regenerate.
- **"MON-01 activities in the period" was widened** beyond the workbook's literal "updated in period": a row also counts when its own start/end dates overlap the period (field data is typed up days later), and an undated row counts when its tracker was created in the period. A row dated outside the window is still excluded unless it was actually edited inside it. Lives in `monitoring.MonitoringFactsService.tracker_activities`.
- Period edits rebuild the facts automatically — the document is period-keyed, so leaving the old one attached would silently misreport.
- `monitoring.MonitoringFactsService` is the new period-windowed read seam for the facts builders (the `execution_days_for_project` precedent: raw payloads for an already-authorized caller). Phase 20's templates read the same seam; DIP-day targets come from `mobilization.DIPService.execution_days_for_project`, filtered to the period in the builder.
- Approval gates are declared per template in `templates_registry` and recorded one at a time; the instance flips to `approved` only when every gate is stamped. Weekly declares a single gate, so phase 20's Monthly sign-off block and Handover dual acknowledgement need no lifecycle change.
- PDF export is **approved-only** — a PDF leaves the platform, so only reviewed numbers may (§7.5).
- Tests pin the facts build to run inline (`modules/reporting/tests/conftest.py`); with a real broker + worker in the dev stack, an enqueued build races the assertions on facts version numbers.

### Closing review (2026-07-27)

Found while running the phase's own completion gates; all three now pass (548 tests, flake8, 13/13 import contracts).

- **The facts build was enqueued inside the service's own transaction.** `create_report` / `update_report` were `@transaction.atomic` and dispatched `build_report_facts.delay()` before commit, so a real broker could hand a worker a report the database had not committed — the build fails `NOT_FOUND` and the instance sits `pending` forever behind a progress bar that never resolves. Inline test builds hid it completely. Both now commit first and dispatch after (`update_report` splits into `_apply_update`, keeping the `select_for_update` lock inside the transaction and the dispatch outside). Pinned by `test_the_facts_build_is_dispatched_only_after_the_write_commits`, which asserts no savepoint of the service's own is open at dispatch time.
- **A module may not import `identity.models`** (W-BE-001) — the seeded-role assertion for the grant migration broke the contract from `reporting`. It belongs to the granting module anyway: moved to `modules/identity/tests/test_permission_grants.py`. `_login` now uses the existing `identity.tests.factories.user_with_permissions` helper instead of assembling `UserRole` rows by hand.
- **The PDF printed list figures as a Python repr.** `Locations covered` came out as `['Demo Settlement 1', 'Demo Settlement 2']`, brackets and escaped quotes included, in the one artefact that leaves the platform. The API deliberately hands the editor raw JSON values so it can render its own controls; `export_pdf` now maps them through `_printable_prefill` first. Found by clicking the flow through in the browser — no service test would have caught it, since the bytes were a valid PDF either way. Pinned by `test_pdf_prints_list_figures_as_prose_not_a_python_repr`.
- **A lost facts-build message stranded the report with no way out.** `Regenerate` is disabled while `facts_state` is `pending`/`building`, so a queued build that never landed left the instance at "Queued" forever with the only control that could retry it greyed out — hit for real during the walkthrough, where a worker running code older than the task discarded the message as unregistered. Nothing raises in that case, so `facts_error` stays empty and the progress bar reads as healthy. A build is now stamped with `queued_at` at enqueue (`started_at` only appears once a worker picks it up, so it cannot detect this), and `_facts_build_stalled` derives staleness **on read** past `REPORT_FACTS_BUILD_TIMEOUT_SECONDS` (default 300): it becomes true on its own and stops being true the moment a real build reports progress, so no sweeper is needed. The Studio then shows "assembly never completed" and re-enables `Regenerate`. Note this is a distinct cause from the transaction race above — that fix removed one way a build fails to arrive, this one covers the class.
- **Community-scoped GESI figures were zeroed rather than narrowed.** `_narrow_attendance` had no per-community sex/special-need splits to work from, so a community-scoped weekly report — the community-hub Reports tab's only mode — read `0 female participants` whenever the truth was non-zero, in exactly the prefilled values W-REP-005 makes justification-required. `monitoring.MonitoringFactsService.attendance_facts` now carries each session's own `by_sex`/`special_need` alongside the project totals, and the builder re-aggregates them. Covered by `test_community_scope_narrows_every_community_derived_figure`, which also pins determinism under a scope — previously no test exercised `scope.community` at all.

### Post-release — evidence attachment was invisible, and the activity field opened disabled (2026-08-06)

- **"Attach a photo or file" (REP-01 evidence picker).** Not a stub — the input, the three-step upload and
  the citation mutation were all wired and tested. The problem was that nothing on screen changed: the row
  list was built purely from server state, so an uploaded file (which lives in local `selection` until
  saved) appeared nowhere. With no candidates in the period the user saw the empty-state paragraph and
  *literally nothing happened*. Pending uploads now render, marked "not saved yet".
  - Worse, they were silently discarded: the re-sync `useEffect` reset `selection` unconditionally, and
    `ReportEditorPage` polls every 1.5s while facts build, keyed on `facts_version` — so a rebuild landing
    mid-edit threw away a just-attached file and left its bytes orphaned in the bucket. It no longer
    clobbers unsaved work.
  - The input had no `accept` against a narrow server allow-list, so a `.docx`, a `.csv` or an iPhone HEIC
    could all be chosen and then refused. HEIC is the sharp edge: it *is* a photo, and it is what an
    iPhone produces by default.
  - When `can_edit` is false the whole block rendered as nothing. It now says why — and distinguishes
    "approved, so locked" from "you lack permission", since one flag covers both.
- **Activity field on New Activity Report.** Hard-disabled until a project is chosen, and
  `ReportsStudioPage` never handed the dialog the `projectFilter` the user had already set — so the field
  opened greyed out for someone who had just picked a project. Now seeded via `initialProject` (distinct
  from `fixedProject`, which hides the field).
  - An empty list is the review gate working: activities come from MON-01 trackers, seeded only from an
    **approved** MOB-08 Action Plan. "No tracker activities on this project" was true and useless; the copy
    now names the prerequisite. No backend change — there is no bug there.
