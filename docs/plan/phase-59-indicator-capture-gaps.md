# Phase 59 — CoMM-R indicator capture gaps

## Status: ☐ not started — needs eHA confirmation of the form changes first

## Goal
Close the indicators phase 58 publishes as `gap` or `partial` because the tools do not capture what the framework defines. Each item is a form change (a new form version, never a mutation of a published one) followed by a catalogue update and a `CATALOGUE_VERSION` bump.

## Depends on
58.

## Tasks
- [ ] **CMR-IND-12 Prevailing food source**: add a `main_food_sources` select_multi bound to the seeded `food_sources` list to MOB-09 (new version, web + mobile); emit as a `distinct` indicator by food-source code
- [ ] **CMR-IND-16 Stakeholders engaged, M/F**: give MOB-15 rows a `sex` (or a link to the MOB-05 stakeholder) so engagements split by sex
- [ ] **CMR-IND-17 Meetings / visits / memos / events**: bind MOB-15 `method_used` to `advocacy_method`, add a `visit` item, and emit by method. Rows already typed as free text need a migration plan (see phase 30's retired-items precedent)
- [ ] **CMR-IND-08 Functional water points**: decide with eHA whether MOB-09 needs a per-source functional flag or count
- [ ] **CMR-IND-20 Volunteers active**: decide whether "active" needs a per-person roster (MOB-01 ToR) or the MOB-04 count suffices
- [ ] **CMR-IND-14 definition**: confirm the name (communities with protection issues) against the sheet's committee-ratio definition
