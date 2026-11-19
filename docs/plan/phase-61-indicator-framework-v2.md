# Phase 61 — CoMM-R Indicator Framework v2: campaign indicators, settlement-level values, eHA MLoS

## Status: ☑ done (platform side)

## Goal
eHA revised the *CoMM-R Indicator Framework* sheet (received 2026-11-05):
- five campaign indicators (children immunized, non-compliance children, child absent identified, revisited and resolved, pending child absent) now take numbers 21–25, so Monitoring moves to 26–28 and Reporting to 29–30;
- most indicators disaggregate to **Ward / Settlement**;
- #16 asks for Male/Female.

The same day eHA supplied its **Master List of Settlements** (MLoS v13.1, 20 northern states), to load into the geo seed.

Decisions taken with Salim:
- **codes:** follow the new sheet numbering and bump `catalogue_version` to 2. Safe because no middleware has mapped version 1 yet;
- **geo level:** publish each value per settlement;
- **#21:** count both house-to-house and out-of-house immunizations, sent as two categories (`in_house`, `out_of_house`).

## Requirement IDs
W-REP-007 (campaign aggregates feeding DHIS2), W-SYS-011/012 (geo hierarchy, permanent codes), W-SYS-002, W-BE-001, arch §7.5 (approved-only), I-ADR-008.

## Depends on
58, 60.

## Tasks
- [x] Catalogue v2: renumber to the sheet (1–30, no holes); `CMR-IND-21…25` from monitoring campaign facts; `in_house`/`out_of_house` category set; `_GEO` now includes Ward / Settlement; #16 note
- [x] `monitoring.IndicatorFact` campaign facts and `MonitoringIndicatorService.approved_campaign_facts(date_from, date_to, requester=None)`:
  - house-to-house and out-of-house immunizations from `_tally_totals`;
  - absent / non-compliant / resolved / pending children from `_household_rows_for_days` + `_revisit_by_kind`, in children;
  - placed by `DIPService.day_org_units`; scoped by `_scoped_campaign` when a requester pulls
- [x] Snapshot per settlement: `_indicator_org_unit` keys a value on the registry settlement code, else `<ward code>/<normalized name>` (the Community uniqueness rule), else the ward or LGA code. Community and campaign facts resolve through `refdata.settlement_codes_by_name`, so a typed name matching the registry lands on the permanent code
- [x] `CommunityService.geo_codes` gains ward and settlement fields; `settlement_places(requester)`; `ProjectService.names_by_ids`
- [x] Metadata `org_units`: `wards` (`refdata.ward_index_codes`) and `settlements` (the caller's communities, keyed as values are); pull filter `ward_code`
- [x] eHA MLoS in the geo seed:
  - `scripts/vendor_mlos.py` → `refdata/fixtures/nigeria_mlos_settlements.csv.gz` (296,905 settlements, 4,825 wards);
  - `seed_geo` loads wards with eHA ward codes and settlements as `MLOS-<id>`;
  - existing wards and settlements are matched by name and kept, code included;
  - a 13-entry LGA alias table covers MLoS spellings; `--skip-settlements` for the demo seed and CI e2e
- [x] Docs: `dhis2-indicator-push.md` (catalogue v2 table and version history, org-unit fields, worked example, mapping guide); developer guide (org-unit keys, metadata wards and settlements, v2 note); contract §4a/§4b; `deployment.md` seed line
- [x] Tests: campaign facts (values, merging, window, scope), v2 numbering, settlement keys (typed, registered, LGA fallback), metadata org units, `ward_code` filter, refdata helpers, MLoS seed (matching, aliases, idempotency, the real fixture resolving every LGA)

## Acceptance
- [x] 30 indicators numbered as eHA's sheet; `catalogue_version` 2
- [x] Indicators 21–25 count children from approved tallies and REP-06 only; a household filed twice counts once
- [x] Values are keyed per settlement; a typed settlement that exists in the registry resolves to its permanent code
- [x] `seed_geo` loads the MLoS idempotently without renaming wards and settlements already in use
- [x] `make test`, `make lint`, `make lint-imports`

## Notes / decisions log
- **The MLoS `eha_guid` is not a settlement key.** 823 groups of distinct settlements in the same ward share one, so settlements are coded on the MLoS row `id` (`MLOS-<id>`).
- **Existing wards are not re-coded.** On norm-dev, communities sit in hand-made wards (`NG020032-RURUM`, …) whose names differ from the MLoS ("Rurum Sabon Gari"). Those wards stay; their settlements keep the `<ward>/<name>` key until an operator links them to the registry. A link-up tool (match community → MLoS settlement, dry run first) is a candidate follow-up.
- **The full settlement registry is not in the metadata.** At ~300k rows the metadata would grow to tens of MB; it lists the settlements the caller's communities are in, and the middleware meets campaign-day settlements as they arrive.
- **Licence of the MLoS** is eHA's to state. The fixture is vendored at eHA's request; record its licence in `make licences` / the fixture note once eHA confirms it.
- **#16 Male/Female** stays partial (phase 59: advocacy rows carry no sex).
