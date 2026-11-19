# Phase 52 — Excel imports, one community per place, and search on every list

## Status: ☑ done (backend + web)

## Goal
Communities, every plan grid (MOB-08/14/15/16/17/18/19) and DIP days can be created in bulk from a downloaded, filled-in Excel template. A community is unique per project on state + LGA + ward + name — for imports *and* for manual and field mapping. Every main list gets a search/filter bar. Asked for 2026-10-08.

## Requirement IDs
W-MOB04-040 (duplicate guard — now blocking), W-SYS-011 (template import precedent), W-SYS-023, W-BE-016, W-MOB13-010/070, W-UI-002 (list kit).

## Depends on
2 (refdata import), 4 (communities, list kit), 10–12 (plans, DIP), 26.

## Tasks
- [x] `common/xlsx_import.py` — `build_workbook` (any number of reference sheets, each arming a dropdown; a "How to fill this in" sheet), `parse_upload`, `match_choice` (label or code), `int_cell` (accepts `1,250`); refdata's importers now use it unchanged
- [x] `common/http.py` — `stream_file`, `import_rows_from_request` (multipart or JSON rows, `?commit=1`)
- [x] `common/search.py` — `search_q` (every word in some field), `list_filters`, `matches`
- [x] **Uniqueness:** `CommunityService.find_duplicate` / `duplicate_refusal` on project + state + LGA + ward + normalized name (trimmed, case-folded, inner spaces collapsed). Blocks create and rename (no `force`); refuses a MOB-04 push (`DUPLICATE`); at approval a duplicate resolves to the existing community and announces it, so records filed against the handset's name for it are anchored there
- [x] `CommunityImportService` (projects): template with the project's wards as "ward / LGA / state" dropdown + accessibility/security lists; per-row errors incl. duplicates against the project **and within the file**; all-or-nothing commit through `create_community`
- [x] `PlanImportService` (mobilization): template per plan from `PLAN_COLUMNS`/`ROW_SCHEMAS`/`PLAN_OPTION_LISTS`; labels or codes; multi-value columns `;`-separated; rows appended through `save_plan` with the version guard; MOB-19 updates the areas it names; a finalized plan must be reopened first
- [x] `DIPDayImportService`: field user by email (dropdown of the project's members), Yes/No flags, `;` lists, counts; one day per person per date counted across the days already on the plan; draft only
- [x] Endpoints: `projects/<id>/communities/import[/template.xlsx]`, `communities/<id>/plans/<kind>/import[/template.xlsx]`, `dip/<id>/days/import[/template.xlsx]`
- [x] Web: `ImportWizard` promoted to `components/import-wizard.tsx` (refdata re-exports it); "Import from Excel" on Communities, the plan editor and the DIP planner; the community form shows a duplicate as an ordinary error
- [x] Search: server-side `search` (+ filters) on users (role, status, project), roles, projects (status, state), communities (state/LGA/ward), DIPs (round, status, geo), payment sheets (activity, venue, payee name — never bank details), report instances, registries (status), integration tokens/webhooks, resources. Shared `SearchFilterBar` (debounced, geo cascade) + URL-synced `useListFilters`
- [x] Tests: `test_community_import.py` (9), `test_communities.py` (+3), `test_mob04_materializer.py` (rewritten duplicate case), `test_plan_import.py` (14), `test_dip_day_import.py` (5), `identity/tests/test_list_search.py` (4)

## Acceptance
- [x] A duplicate community is refused by hand, by import (DB and in-file) and by field push; the same village in another ward or another project is not a duplicate
- [x] Each import's dry run writes nothing and names every bad row; a commit with one bad row writes nothing
- [x] Playwright `15-activity-evidence-imports-search`: community import refuses a mapped place and an in-file duplicate at the dry run; users search narrows and lands in the URL; the hub's tools carry a search bar

## Notes / decisions log
- **The DB constraint landed as `projects.0009`** (2026-10-09): `UniqueConstraint(project, ward, lower(trim(regexp_replace(settlement_name, '\s+', ' ', 'g'))))` — the service's normalization, in SQL. Existing instances may hold duplicates from the warn-and-override years, so the migration **refuses with a list** rather than a bare IntegrityError, and `manage.py find_duplicate_communities` prints the same groups with names. **Run it on every instance before deploying** (the workstation's dev DB had none: 179 communities, 0 groups). Nothing is merged automatically — which record keeps the plans and reports is a person's call. A race the service check cannot see now surfaces as `DUPLICATE`, not "invalid geo reference".
- **Needs and Campaign** got a search bar on 2026-10-09, filtered in the browser (`matchesSearch`, the twin of `common/search.matches`): each list is one community's or one project's whole set and is already loaded.
- Payment-sheet search deliberately does not match account numbers: a search box must not become an account-number lookup (W-REP-006).
