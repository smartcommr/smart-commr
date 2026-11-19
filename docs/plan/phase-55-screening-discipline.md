# Phase 55 — Discipline on the screening (MOB-02 v3)

## Status: ☑ done (backend + web; mobile re-vendored in the Flutter repo, its phase 29)

## Goal
Asked for 2026-10-14: *"Add discipline to screening tool for both the mobile and web, also let the discipline come from reference data, populate it with common disciplines, like engineering, mathematics, biology, physics, MBBS, pharmacy etc."* A qualification says how far someone studied, not what — an HND in Engineering and one in Pharmacy screened as the same answer.

## Requirement IDs
W-MOB02-050 (new), W-MOB02-020 (list filter + summary card), W-MOB02-030 (detail + PDF), W-SYS-013 (codes from an admin-editable list).

## Depends on
2 (refdata), 5 (forms engine), 30 (reference-data propagation).

## Tasks
- [x] `disciplines` option list (30 items, not system, editable in Reference Data): Engineering, Mathematics, Statistics, Physics, Chemistry, Biology, Microbiology, Biochemistry, Computer Science, Medicine and Surgery (MBBS), Pharmacy, Nursing / Midwifery, Public Health, Community Health (CHEW/CHO), Medical Laboratory Science, Environmental Health, Agriculture, Economics, Accounting, Business Administration, Sociology, Psychology, Social Work, Political Science, Geography, Mass Communication, Education, English / Languages, Law, Other
- [x] `mob02_screening` **v3** (new row; v1/v2 untouched): optional `discipline` property, no pinned enum; `MOB02_RENDER_V3` forks only the `qualification` section — `select_one`, `dropdown`, bound to `disciplines`. Corpus 27 → 28 (`mob02_screening.v3.json`)
- [x] `MobilizerScreening.discipline` column (migration `mobilization.0019`), assigned by both the web path and the materializer; list filter `?discipline=`, `summary.by_discipline`, CSV/XLSX "Discipline" column, PDF row — labels from `refdata.option_labels`
- [x] Web: Discipline dropdown in section C of the capture dialog, "By discipline" card, Discipline filter and column, detail row; `make openapi`
- [x] `fake_device` sends a discipline when capturing against v3
- [x] Tests: `test_screening.py::test_discipline_filters_counts_and_exports_as_its_label`, v3 document + validation tests in `test_rendering_contract.py`, `test_coded_columns_fit` binding, seed counts (66 lists / 370 items)
- [x] Mobile (Flutter phase 29): corpus, schema seed and option seed re-vendored; `screening_rules_test.dart` v3 group

## Acceptance
- [x] A screening captured on the web or on a v3 handset stores a discipline from the list; an unlisted code is refused on the sync path
- [x] An admin can add a discipline in Reference Data and it appears in both pickers without a redeploy
- [x] `make test` (affected suites), `make lint`, `make lint-imports` pass; Flutter `analyze` clean and its suite green apart from the pre-existing `build_config_test` version mismatch
- [ ] Manual: capture on the web and on a handset, filter by discipline, export

## Notes / decisions log
- **One discipline, optional.** A single `select_one`: the register filters and counts by it, and a screening captured before v3 simply has none ("Unspecified" in the summary). Not required, so a v3 record without one still validates.
- **A new version, not a reconcile.** v2 has `additionalProperties: false`, so adding the key to v2 in place would still refuse it from every v2 handset; a v3 row lets devices adopt it on their next schema pull while v1/v2 records keep validating (P-QA-5).
- **Deploy:** `migrate`, `seed_option_lists --only disciplines`, `seed_form_schemas`.
