# Phase 4 — Projects, Communities (MOB-04 Entity), List-View Kit, Tabular Exports

## Status: done

## Goal
The anchor entity (Community) exists with its hub page, plus the reusable list/detail UX kit and the shared tabular export path every later tool reuses.

## Requirement IDs
W-SYS-020, W-SYS-021, W-SYS-022 (workflow columns stubbed; machine in Phase 5), W-SYS-031, W-MOB04-010..040.

## Depends on
Phases 2 (geo refs), 3 (export base).

## Tasks
- [x] `projects`: `Project` CRUD (name, programme_type, dates, status) — W-SYS-020
- [x] `projects`: `Community` model per MOB-04 field spec (project/state/lga/ward FKs, settlement name/FK, population, accessibility enum, security text, geo point + accuracy, `profile` JSONB for structures/transport/catchment/priority-needs) + `CommunityInfluencer`, `CommunityOrgVolunteer` children
- [x] Duplicate guard: warn when same settlement+ward already mapped in the project (W-MOB04-040) — service returns a warning payload, FE confirms
- [x] Web create/edit gated by `edit_community_mapping` (per MOB-04 design choice)
- [x] `reporting`: `ExportService` v2 — shared `POST /api/v1/exports/{resource}` honouring the active filters; CSV + XLSX (openpyxl); async with download link when > 5,000 rows (W-SYS-031)
- [x] FE shared kit: `DataTable` (row click), `SummaryCards`, `ExportMenu`, geo-cascade picker, `GeoPointInput` (use-my-location) — the W-UI-002 list-view pattern
- [x] FE: `/projects` + `/projects/:id/communities`
- [x] FE: communities list (settlement, ward/LGA, population, accessibility, volunteers — W-MOB04-020)
- [x] FE: `/communities/:id` hub — Profile tab live; Stakeholders / Resources / Needs / Problems / Plans / Activity tabs as empty states (W-SYS-021)
- [x] `make openapi` regenerated

## Acceptance
- [x] pytest: duplicate guard fires on same settlement+ward in project; not across projects
- [x] pytest: community list respects `scope_queryset` geo scoping
- [x] pytest: CSV/XLSX exports honour active filters; async path kicks in > 5k rows (threshold override)
- [x] Manual: create project → add community on web → see it in list + hub; export filtered community list (verified via test client + live HTTP)

## Notes / decisions log
- **Geo references on `Community` (and every later tool submission) are real, indexed FKs — declared as string references (`models.ForeignKey("refdata.State", …)`), NOT soft UUIDs.** Rationale: `projects`/`mobilization`/`reporting` sit *above* `refdata` in the layer order, so a higher→lower dependency is legal; a *string* FK resolves via Django's app registry without a Python `import`, so it does not trip the `refdata.models is private` import-linter contract, yet it gives DB-level referential integrity and efficient `JOIN` / `GROUP BY state|lga|ward` for the Phase 13 dashboards and the tabular/report exports. Use `on_delete=PROTECT` (matches refdata's deactivate-never-delete rule) and index the FK columns. This is exactly SRD §5.2's "relational anchor columns."
  - **Do not copy the `GeoScopeAssignment` soft-UUID pattern here.** That soft reference exists only because `identity` is the *foundational* layer (below `refdata`), so a hard FK there would invert the layering / create an identity↔refdata cycle — and access-control scoping never needs a JOIN to refdata (it filters the target queryset by a small id set). Analytical rows have the opposite direction and the opposite access pattern, so they take real FKs.
  - Community geo filtering still flows through `identity.services.scope_queryset(qs, state_field="state_id", lga_field="lga_id", ward_field="ward_id")` — the FK columns are the fields it filters on (`W-SYS-002`, acceptance test line 28). **[Implemented as recorded.]**
- **New permission `manage_projects`** added to `identity.enums.Permission`, granted to Instance Super Admin + Programme Manager via data migration `identity/0005_grant_manage_projects`. Community create/edit/delete use the existing `edit_community_mapping`.
- **MOB-04 duplicate guard is a warning, not a block.** `create_community`/`update_community` return `error_code="DUPLICATE"` (mapped to HTTP 409) when the same settlement+ward is already mapped in the project; the caller re-submits with `force=True` to proceed. The FE surfaces a "Map anyway" confirmation on the 409.
- **`projects.apps.ready()` registers refdata reference-checkers** so a state/LGA/ward/settlement referenced by any community counts as in-use (deactivate-not-delete) — plus DB-level `PROTECT`.
- **ExportService v2** renders CSV (csv module) and XLSX (openpyxl). It decides sync vs async on a cheap `export_count` **before** materialising rows: ≤ `EXPORT_ASYNC_ROW_THRESHOLD` (default 5000, settings-overridable) renders inline and stores to MinIO; larger runs enqueue a Celery task and the client polls `GET /exports/jobs/{id}`. Resources are registered in `reporting.services` by importing the owning module's service (`communities` → `CommunityService.export_rows/export_count`) — reporting is the top layer, so this is layer-legal.
- **Community content model** (§5.2 hybrid): geo/anchor scalars + population/accessibility/security/geo-point are columns; structures/transport/catchment/priority-needs live in `profile` JSONB; influencers and CBO/FBO orgs are relational child tables (`volunteer_count` on Community).
- FE: community hub (`W-SYS-021`) shows the Profile tab live; the six tool tabs are empty-state placeholders that go live in Phases 5, 7–12. The community-map form uses a state→LGA→ward cascade of `refdata` selects; accessibility is a text field for now (full OptionList-backed EntityPicker is a follow-up). Wards must be imported (Reference Data → Geography CSV) before communities can be mapped — wards are not seeded.
- Coverage: projects.services 91%, reporting.services 87%; full suite 175 tests green (`make test`, `make lint`, `make lint-imports`, `make openapi`, fe typecheck/build).

### Post-release — the duplicate guard latched, and exports went to the wrong origin (2026-08-06)

Two reports from user testing, both in the Projects section, both "the button does nothing".

- **"Map Community" (W-MOB04-040).** The duplicate warning was rendered *instead of* `DialogFooter`, and
  `confirmDup` was cleared only by `close()`. So one collision took the submit button off the screen for
  good: editing the ward or the settlement name did not bring it back, and "Map anyway" was the only way
  forward — a guard whose purpose is to make a duplicate deliberate became the easiest route to one. Every
  field edit now retracts the verdict (it was a verdict on the *old* values), and the warning sits
  alongside the footer. Also: the mutation had no `onError`, so a fetch that never reached a response
  failed in total silence; and an LGA with no seeded wards left the primary button permanently disabled
  with nothing on screen to explain it, which is the normal state of a fresh instance since wards arrive
  by import.
- **CSV/XLSX export (W-SYS-031).** `features/projects/api.ts` hand-rolled the download instead of using
  `downloadBinary` — with `headers: getAccessToken() ? {} : {}`, a ternary whose branches were identical,
  and no `res.ok` check, so a 403 from an expired signature was written to disk *as* the .csv. Worse,
  `ExportMenu.run()` was `try/finally` with no `catch`, so every failure became an unhandled rejection:
  the spinner blinked and nothing happened, for both menu items, because both share that function.
- The download was cross-origin by construction: the job carries a presigned MinIO URL, so it needed the
  media host, its CORS headers and our `connect-src` all to agree — the same fragile surface as the
  organization photo. There was **no route serving a finished job's bytes**, so `downloadBinary` could not
  be used at all. Added `GET /api/v1/exports/jobs/<id>/download` (reusing `_stream`, plus a key-based
  reader in `media_svc` — `ExportJob.download_key` is a bare key with no `MediaObject`). Exports are now
  same-origin and immune to the media host entirely.
  - The download **re-checks the resource permission**: `get_job` gates on authentication alone, so
    without it any signed-in user could read any permission-gated export's contents by id (W-SYS-002).
  - A job still rendering now returns `NOT_READY` (409) and the UI says "still being prepared" rather than
    "did not complete" — told it failed, a user starts the whole export again.

### Requirement amendment — a project no longer carries a stage or a DACR phase (2026-08-08)

Owner decision, prompted by the project-creation form asking two questions nothing
answered. **This changes W-SYS-020**, so it is recorded here rather than left to be
discovered as a divergence between the SRD and the code.

**What was removed.** `Project.stage` (Mobilization → Monitoring → Reporting) and
`Project.dacr_phase` (Entry / Planning / Implementation / Transition), their
`TextChoices`, their API fields, and every UI surface: two create-form selects, two
list columns, two hub badges and one overview detail row.

**Why it was safe.** Both were write-and-echo only. Nothing filtered, aggregated,
gated or reported on either: no queryset touched them, no export header included
them, no facts builder or report template read them, and `modules/workflow` — which
architecture.md §304 reserves "DACR phase transitions" for — never referenced them.
Neither appears in the two frozen external contracts (`sync-contract-v1.md`,
`integration-contract-v1.md`): the Project model is not streamed to devices and the
DHIS2 seam keys projects by UUID, so no client outside this repo is affected.

**The requirement.** W-SYS-020 listed "DACR phase" among Project CRUD's fields, and
being unmarked it was Must priority (srd_web.md §conventions). It is amended in the
same commit, along with the §5.2 data-model row and FR-W-020's main-flow step 1.
DACR phases are still a real part of CoMM-R (architecture.md's glossary; the tool
catalogue's per-schema `"phase"` binding) — what is gone is the claim that a
*project* tracks one. `architecture.md` is deliberately untouched for that reason.

**`stage` never had a requirement.** It appears in no SRD, FRD, plan or contract; it
arrived in `21b3856` (2026-07-20) justified only by a commit message citing "eHA's
process". Worth flagging in case that process is real: if eHA does track a lifecycle
stage, it needs a requirement first, not a column that appears without one.

**Data.** `0004_remove_project_stage_and_dacr_phase` drops the columns. The reverse
re-creates them at their defaults, not their values — this is not a round trip, so
take a backup before migrating an instance whose values matter.

**Added while here**: `test_serialized_project_carries_exactly_the_documented_fields`
pins `ProjectService._serialize`'s key set. That payload is not private —
`reporting.services` embeds the whole dict as the mobilization dashboard's `project`
object — so removing a field here silently changes another module's API response.
Until now the only thing that noticed was the frontend compiler, after the fact.
