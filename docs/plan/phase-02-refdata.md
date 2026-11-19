# Phase 2 — Reference Data

## Status: done

## Goal
All vocabularies and the geo hierarchy exist, seeded, admin-editable — every later dropdown resolves. Completes geo-scoped RBAC.

## Requirement IDs
W-SYS-010, W-SYS-011, W-SYS-012, W-SYS-013, W-SYS-014; W-SYS-002 (geo scoping completion).

## Depends on
Phase 1.

## Tasks
- [x] Models: `Country`, `State`, `LGA`, `Ward`, `Settlement` (cascade FKs, `code`, `name_en`, `name_ha`, `active`, `sort_order`) — deactivate-never-delete once referenced (W-SYS-011)
- [x] Models: `RegulatoryAuthority`, `ExternalOrganization`, `HealthFacility` registries (own attribute columns)
- [x] Models: `OptionList` (code unique+immutable, name, `allows_other_text`, `is_system`) and `OptionItem` (list FK, code immutable-once-referenced — API-enforced, `label_en`, `label_ha`, `sort_order`, `active`, `is_system` relabel-only) per W-SYS-013
- [x] Service rules: referenced-count computation; deactivate-when-referenced; hard-delete only never-used; `is_system` cannot deactivate; item-code immutability once any submission references it
- [x] **Author `refdata/fixtures/commr_option_lists_seed.json` from SRD Appendix A** (54 lists incl. `allows_other_text` and `is_system` flags — sanitation ladder, impact/influence/interest, school_status, sustainability_areas are `is_system`); `management/commands/seed_option_lists.py`, idempotent
- [x] Nigeria geo seed: vendored states+LGAs dataset (provenance/licence in the fixture header); `management/commands/seed_geo.py`, idempotent (`make seed-geo`)
- [x] CSV import service for geo hierarchy with dry-run validation report (W-SYS-011)
- [x] Complete `GeoScopeAssignment` (soft geo refs); add a `scope_queryset(user, qs)` helper in `identity.services` used by every list service from now on
- [x] Regulatory-authority seed values from Appendix A (CAC, SEC, FRC, NRS, CBN, NDIC, PenCom, SMoJ)
- [x] FE: `/settings/reference-data` — vocabulary list → item table (inline add/edit, drag reorder, activate toggle, bilingual label columns, referenced count) + registry tabs (geo, authorities, organizations, facilities) per W-SYS-014
- [x] FE: CSV import wizard with dry-run diff report
- [x] `make openapi` regenerated
- [x] Derive a `code` when an entry is created without one, across all four create paths (W-SYS-012)
- [x] Accept `.xlsx` on the geo import; audit the file's sha256 (W-SYS-011, FR-W-011)
- [x] `GET /api/v1/refdata/import/<target>/template.xlsx` — fill-in-me workbook with a valid-parent-code sheet + dropdown
- [x] FE: import wizard takes a file (`.xlsx`/`.csv`) and offers the template + an error-report download
- [x] Spreadsheet import + template for the three flat registries, including a health facility's optional `lga_code` (W-SYS-010)

## Acceptance
- [x] Seeds idempotent: 36 states + FCT, 774 LGAs; all Appendix-A lists load; re-run changes nothing
- [x] pytest: cascade integrity (ward requires LGA requires state); code immutability once referenced; `is_system` relabel-only; deactivate-not-delete when referenced
- [x] pytest: CSV dry-run reports errors without writing; commit path writes
- [x] pytest: `scope_queryset` filters lists by user's geo assignment
- [x] Manual: add a ward via UI; import a settlements CSV; drag-reorder option items

## Notes / decisions log
- **Architectural correction — identity moved to its own import-linter layer** below `refdata | media_svc`. refdata.services must call `identity.services.authorize()` (W-SYS-002), but the scaffold had `identity | refdata | media_svc` as same-layer siblings, which import-linter forbids from importing each other. Since `authorize()` is consumed by every module (architecture §6.2), identity is foundational and belongs just above `audit`. Updated `pyproject.toml` layers and the `CLAUDE.md` layering diagram.
- **`GeoScopeAssignment` uses soft UUID references** (`state_id`/`lga_id`/`ward_id`/`project_id`), not FKs — a hard FK to refdata would make identity depend on refdata and create an identity↔refdata cycle. `identity.services.scope_queryset(user, qs, *, state_field=…, lga_field=…, ward_field=…, project_field=…)` resolves them against a caller-supplied queryset; `assign_geo_scope(...)` creates rows. Semantics: anonymous → empty; superuser or unscoped user → unfiltered; else rows matching any assignment at the broadest level held.
- **Geo dataset**: Open Admin Data — Nigeria Administrative Divisions (openadmindata.org), **CC-BY-4.0**, retrieved 2026-07-20. Exactly 37 level-1 (36 states + FCT) and 774 LGAs; codes are the source's stable ids (NG001, NG001001). Vendored to `fixtures/nigeria_geo_seed.json` with an attribution header. Wards/settlements are **not** seeded — they load via the CSV import path.
- **Option-list seed**: 54 lists / 267 items authored from Appendix A. `is_system` lists (relabel-only, cannot deactivate): `sanitation_status`, `school_status`, `impact_level`, `influence_level`, `interest_level`, `sustainability_areas`. **Scoring-critical item codes** (e.g. sanitation `improved/basic/limited/unimproved/open_defecation`, school_status classes) are pinned in the seed but **must be reconciled with the Phase 8 golden fixtures** before ScoringService lands — they are the immutable contract.
- **Reference counting is pluggable**: `refdata.services.register_reference_checker(model_name, fn)` lets higher modules (communities in Phase 4, submissions in Phase 5+) report references without refdata importing them. Intra-refdata parent→child relations count today; option-item submission references count once registered. So in Phase 2 every option item shows `referenced_count = 0` and is freely editable — the immutability guard is proven in tests by registering a checker.
- **Rules enforced in services**: geo FKs are `on_delete=PROTECT` (DB backstop); delete is blocked when `reference_count > 0` (deactivate instead) or when `is_system`; option-item `code` is immutable for system items and once referenced; CSV import is all-or-nothing (dry-run, or a commit with any error, writes nothing).
- **Access**: reference-data reads are available to any authenticated session (dropdowns are platform-wide) and are geo-scoped via `scope_queryset`; all writes require `manage_reference_data`.
- **FE reorder** uses native HTML5 drag-and-drop on the option-item rows, persisting via the `/reorder` endpoint.
- Coverage: `refdata.services` 90%; full suite 132 tests green (`make test`, `make lint`, `make lint-imports`, `make openapi`, fe typecheck/build).

### Post-phase correction — `code` is derived, not demanded (2026-08-04)

Adding a ward from the Geography tab failed with *"This field cannot be blank."* `code` is a
non-blank column on `ReferenceEntry`, the inline add form sends a name only, and
`GeoService._create_child` coerced the missing code to `""` before calling `full_clean()`. It was the
**only** create path in the module that ran `full_clean()` — its three siblings
(`RegistryService.create_entry`, `OptionListService.add_item`, `GeoImportService.import_rows`) used a
plain `objects.create()` and so **persisted blank codes silently**. A code-less ward therefore imported
fine while the same ward failed from the form, and a blank *option-item* code was worse than the error,
because submissions store item codes rather than labels (W-SYS-013).

- `refdata.services.derive_code(name, *, prefix, taken, max_len)` now mints one: `slugify(name).upper()`,
  joined to the parent's code, `-2`/`-3` on collision, truncated on a `-` boundary at 64 chars. All four
  create paths route through it. Geo nodes pass the parent code, so a ward reads
  `NG001001-AJINGI-TEST-WARD` — **globally** unique (the DHIS2 middleware keys org units on these codes,
  see the overview's middleware note) and visibly locally-minted, so it can never be mistaken for an id
  from the vendored openadmindata dataset. Registries and option items have no parent, so the slug stands alone.
- `blank=True` on the model would have been the wrong fix: `uniq_ward_code_per_lga` on `(lga, code)`
  turns the *second* blank-code ward under one LGA into an `IntegrityError` at COMMIT.
- In the import, derivation happens **after** the duplicate check — a code the admin actually typed stays
  a row error, never gets silently renamed to `-2`. Only a blank cell derives.
- Also fixed there: a non-numeric `sort_order` cell raised `ValueError` out of a bare `int()` and 500'd
  instead of becoming a row error.

### Geo import takes a spreadsheet, and ships its own template (2026-08-04)

Wards and settlements are never seeded (see the geo-dataset note above), so this import is the only way
in — and its `lga_code` column is the one thing an admin cannot guess. The wizard was also a paste-into-a-
textarea with a hand-rolled `split(",")`; the backend's multipart branch existed but nothing called it,
and it only understood CSV.

- `refdata/import_parse.py` — `parse_upload()` returns `(rows, {filename, file_sha256})` for `.xlsx`
  (openpyxl, first worksheet) or CSV. Every cell comes back a trimmed string and int-valued floats are
  normalised, because Excel types an all-digit `lga_code` as a float and `NG001001` would otherwise
  arrive as `1001.0` and match no parent. Legacy `.xls` and corrupt uploads are `VALIDATION_ERROR`s, not 500s.
- `refdata/import_template.py` + `GeoImportService.build_template()` +
  `GET /api/v1/refdata/import/<target>/template.xlsx?parent=<uuid>` — two sheets: the styled/frozen
  import columns, and every valid parent code with an Excel data-validation dropdown pointing at it.
  `?parent=` scopes that sheet to the state/LGA on screen rather than all 774 LGAs. Gated on
  `manage_reference_data`. (openpyxl gotcha: its `showDropDown` flag is inverted — setting it True
  *hides* the arrow.) `reporting`'s `_render`/`_stream` helpers could not be reused — it is a higher
  import-linter layer — so refdata has small local copies.
- The import's audit record now carries `filename` + `file_sha256`, closing FR-W-011's "audited with
  file hash" postcondition. The FE gained the template download and a client-built error-report CSV,
  closing its "admin may download the error report" branch.
- **Still open in FR-W-011, deliberately**: the single-file four-level `state,lga,ward,settlement`
  import (only the ward/settlement tail is importable, keyed on the parent's code) and
  upsert/**update** semantics — the import remains create-only.

### The same import path for the flat registries (2026-08-04)

`RegistryImportService` mirrors the geo twin for the three registries (W-SYS-010). The shapes differ
in two ways that drove the design:

- Registries are **flat**, so `code` is unique registry-wide rather than per-parent, and the derived
  code has no parent to prefix with — `Corporate Affairs Commission` → `CORPORATE-AFFAIRS-COMMISSION`.
- Each kind carries **its own attribute columns**: `acronym` for authorities and organizations,
  `facility_type` plus an optional `lga_code` for health facilities. That LGA is the only
  cross-reference: blank leaves a facility unassigned, but a code resolving to nothing is a row error.
- `import_template.build_workbook` is now spec-driven (columns + optional reference sheet + dropdown
  column) and shared by both importers. It had to stop assuming the dropdown belongs on column A —
  a facility's `lga_code` is the **fifth** column, so the validation range is computed from the
  column's position.
- The FE wizard moved to `features/refdata/ImportWizard.tsx` and is shared by the Geography and
  Registries tabs, parameterised by title/hint/download/upload. The Registries hint names the columns
  for whichever kind is selected.

Also added while here: `_fits()` rejects an over-long value as a **row error**. Bulk imports write with
`objects.create()` and so skip `full_clean()` — without it a 201-character name is a database
`DataError` and an HTTP 500 rather than a line in the report. Both importers use it.

- Coverage after: `refdata.services` 90%, `import_template` 100%, `import_parse` 91%; 115 refdata tests
  and 983 suite-wide green, `make lint`/`lint-imports`/`coverage`/`openapi` and fe typecheck/build/test/bundle clean.

### Post-release — the rows the blank-code fix left behind (2026-08-06)

User testing on a deployed instance: *"I added the 0–5 years age category, but every attempt to add
another returns a Network Error, even after refreshing."* Two findings, one already fixed and one not.

- **The 500 was the pre-`b9c1ec8` blank code**, exactly as that note predicted for wards: the first
  label-only item in a list persisted `("age_category", "")`, and the second violated
  `uniq_option_item_code` with an unhandled `IntegrityError`. The tester's build predates the fix. The
  reason it read as a *network* problem is separate and now fixed in the SPA — see phase 25's note.
- **The rows already saved are not self-healing**, and a blank-coded item is unreferenceable because
  submissions store codes, not labels. `0003_backfill_blank_reference_codes` mints them through the same
  `derive_code`, covering `OptionItem` plus every geo/registry model, since each has a unique constraint
  over `code` and so could hold one blank row apiece. Irreversible on purpose: the prior state is the
  broken one. Note there can only ever be *one* blank per constraint scope — that constraint is the bug.
- **`sort_order` never appended.** `OptionItemInputSerializer.sort_order` carried `default=0`, and a DRF
  default lands in `validated_data` whether or not the client sent the field, so
  `data.get("sort_order", ol.items.count())` could not reach its fallback: every new item pinned to 0 and
  the list re-sorted alphabetically. Defaults dropped from both input serializers, and the fallback is now
  `Max(sort_order) + 1` rather than `count()`, which repeats a position once anything has been deleted.
- **`derive_code` deleted en dashes rather than folding them.** `slugify` ASCII-folds, so "0–5 years"
  minted `05-YEARS` while "0-5 years" minted `0-5-YEARS` — two permanent codes for one band, chosen by an
  invisible character, on identifiers the DHIS2 middleware keys against. Dashes are normalised first now.
- Regression tests: adding a *run* of label-only items (every prior test added at most one, which is why
  nothing caught this), and the two dash spellings agreeing.

### Post-release — a derived item code has to look like its seeded siblings (2026-08-11)

Reported alongside the frozen option-item table (phase 25's note): the Code column read as two
vocabularies. Every one of Appendix A's 290 seeded item codes is `hard_to_reach` — 286 exactly, the
other four bare numeric ranges like `1-5` — while an admin's own addition came out `HARD-TO-REACH`,
because `derive_code` had one style and it was geography's.

- **Geography's style is not wrong, it is just not the vocabularies'.** The vendored openadmindata
  dataset ships `NG001`/`NG020032`, the seeded authorities are `CAC`/`PENCOM`, and the DHIS2 middleware
  keys org units on these — a locally-minted `NG020032-RURUM` is *meant* to read as an extension of that
  dataset. So `derive_code` now takes a `style`, `UPPER_HYPHEN` (the default) or `LOWER_SNAKE`, and only
  `OptionListService.add_item` passes the latter. Geo, both importers and the flat registries are
  untouched, and a test asserts that rather than assuming it.
- **The default had to stay `UPPER_HYPHEN` for a second reason**: `0003_backfill_blank_reference_codes`
  calls `derive_code` and its output is already in deployed databases. A style change reached through the
  default would have made the same migration mint different codes on a fresh install than on an existing
  one.
- **Codes already minted are not rewritten.** They are the contract: devices have cached them through the
  reference stream and submissions may reference them, so a retroactive rename is a data-loss bug wearing
  a tidy-up's clothes. Legacy `OPEN-DEFECATION` rows keep their spelling; the user guide says so, and
  says the escape hatch for an unreferenced one is delete-and-re-add.
- Also note the collision suffix follows the style's separator (`open_defecation_2`, not `-2`), and the
  unsluggable-name fallback is `item` rather than `ITEM`.
