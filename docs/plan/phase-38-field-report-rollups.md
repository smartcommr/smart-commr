# Phase 38 — Weekly and Monthly reports rolled up from the field's Activity Reports

## Status: ☑ done

## Goal
The field files **Activity Reports** (REP-05); the platform writes the **Weekly**
(REP-01) and the **Monthly** (REP-02) from them. Decided 2026-09-06: the Activity
Report is the first card on the project report page; a weekly is *generated* over the
week's approved activity reports for the whole project, a state, an LGA, chosen
communities or one field officer; a monthly takes its figures from the month's approved
activity reports and carries the month's approved weekly reports as narrative context.
The two mobile Weekly/Monthly tools stay, and every list labels a report's source so a
weekly *filed from the field* is never confused with one *generated*. "Enhance with
AI" and every other AI affordance are untouched.

## Requirement IDs
**W-REP-012** (new — roll-up generation: scope model, approved-only digest, source
preview, staleness signal, source labelling), **FR-W-076** (new — generate a weekly or
monthly roll-up); REP-01 / REP-02 prefill sources revised (ADD-REP v1.4); Open Item 2
closed.

## Depends on
Phases 35–37.

## Tasks
- [x] `GALLERY_ORDER` + `TemplateSpec.rollup`; `gallery()` emits `rollup`; the Activity
      Report is the first card, then Weekly, Monthly, Synthesis, Handover
- [x] `facts.py`: `approved_reports_qs` / `digest_reports` / `resolve_scope_communities`
      shared by the roll-ups and the synthesis (its behaviour and `project_synthesis.v1`
      unchanged); `_rollup_core` — digest, sums, locations, coverage
- [x] `WeeklyFactsBuilder` → `weekly.v2` (activity reports + MON-02; DIP/tally block
      removed); WEEKLY spec: `sources.report_count`, `activities.*`, `budget.*`,
      `participants.*`, the `activities.rows` grid, reworded briefs
- [x] `MonthlyFactsBuilder` → `monthly.v2` (activities grid and indicator rows from the
      activity reports; `weekly_reports[]`; `basic_info.location` from the scope)
- [x] `_normalize_rollup_scope` — `communities[]` / `community` / `state` / `lga` /
      `submitted_by`, mutually exclusive geography, resolved through the owning seams,
      `scope.label` written once with names; `_community_scope_q` for the hub and pool
- [x] `_sources_current` (staleness) on `_detail`; `source_preview` service, view and
      `reports/<template>/source-preview` route
- [x] Export: `scope_label` row in Word and PDF, "Rolled up from N approved activity
      reports" provenance line, footer names the scope
- [x] Prompts: `weekly` / `monthly` briefs rewritten for the digest → `v2`
- [x] Seed: field reports first; the field activity report approved
- [x] Tests: `test_report_facts` (v2, approved-only, every scope, coverage, budget),
      `test_monthly_report` (grids, indicators, weekly context), `test_rollup_sources`
      (order, scope validation, preview, staleness), pool, docx, endpoints; every weekly
      fixture now files an approved activity report (`field_helpers.approved_activity_report`)
- [x] Web: Activity first by default; `NewReportDialog` scope block (mode · state · LGA
      · communities · officer), one-tap week/month, live source preview; source badge
      and scope label in lists and the editor header; facts panel — source-report cards
      with links, coverage, budget, staleness banner; `rollup.ts` + vitest
- [x] `make test` (1484 → 1503), `make lint`, `make lint-imports` (17 kept),
      `make coverage` (86.3 %; reporting 89.5 %), `make openapi`, `make fe-test`
      (137), `make fe-bundle` (177 KB of 300), `make e2e` (see the note below)
- [x] Docs: ADD-REP v1.4 (W-REP-012, FR-W-076, REP-01/02 sources, Open Item 2 closed),
      FRD-W traceability, overview row 38

## Acceptance
- [x] The Studio's first card is the Activity Report; Weekly and Monthly carry `rollup`
- [x] A weekly's facts hold **only approved activity reports in scope** (field or web,
      never synthesis), with the sums over them; an in-review report is absent until
      approved; a community, a list, an LGA, a state and an officer each narrow every
      figure; communities in scope with no report are named
- [x] A monthly's grids come from the month's approved activity reports; its
      `weekly_reports[]` hold the approved weeklies whose scope meets its own
- [x] An out-of-reach community, a state *and* an LGA, or a web author as "officer" are
      refused at creation; the label is written once and printed everywhere
- [x] The source preview counts what create would digest and refuses what create refuses
- [x] `sources_current.new` rises when an activity report is approved after the facts
      were built and falls to zero on regeneration; null once approved
- [x] The synthesis digest is byte-for-byte what it was (its tests are the refactor guard)
- [x] `make test`, `make lint`, `make lint-imports`, `make coverage`, `make fe-test`,
      `make fe-bundle` green; e2e: `14-rollups` and the repaired `07` pass — the two
      `13-field-reports` specs fail on this workstation for want of the demo field
      officer (below), not on code

## Notes / decisions log

### Monthly = activity reports for figures, weeklies for narrative (decided 2026-09-06)
The alternative — a monthly digested from the weeklies — compounds derived-from-derived:
a week never generated silently loses its activities, a justified edit in a weekly
becomes a monthly "fact", and a week straddling a month end belongs to both or neither.
Figures come straight from the month's approved activity reports (one provenance hop);
the approved weeklies ride along as `weekly_reports[]` because the human synthesis
already written there is worth having beside the author and the model. Numerals in those
narratives ground the monthly's prose — they are approved reports, and the same is
already true of the synthesis digest.

### Campaign figures left the weekly
DIP days carry no community id, so "households planned vs visited" could not follow a
community, LGA or officer scope; a community weekly printing project-wide households
would have been a wrong number in exactly the place W-REP-005 guards. They live on the
campaign dashboard. Consequence: a weekly's MOV candidates are supervision visits and
media — attendance sessions left with the block (the evidence-picker tests moved to
REP-05, whose facts still offer both kinds).

### GESI is derived from the officer's 2×2
Ingest overrides `gesi.total` and the four matrix cells and never `gesi.by_sex.*`, so a
roll-up sums female = non-disability female + disability female (male likewise) and
special need = the disability row. Reading `by_sex` would have summed the attendance-
derived zeros an unplanned activity carries.

### The scope is labelled once, at creation
`_normalize_rollup_scope` writes `scope.label` with names resolved through `projects`
and `refdata`. Lists, the editor and the letterhead print it; nothing downstream
re-resolves ids it may not be allowed to see. The legacy single `scope.community` is
still written when exactly one community resolves, so the community hub's filter and the
FK denormalisation keep working; the hub and pool filters also match
`scope.communities` (JSON containment on an unindexed column — fine at this scale).

### Geo-scoped users and community-less roll-ups
`scope_queryset` matches a state/LGA/ward assignment only through `community__*`, so a
whole-project, LGA, state or multi-community roll-up is invisible to a geo-only-scoped
user (phase 35 noted the same for field weeklies). When the monthly digests weeklies it
therefore scopes by project only — the monthly itself was geo-checked at creation. A
project-assigned user sees everything on their projects.

### Source is provenance, not eligibility
A roll-up digests approved activity reports whether filed from the handset or typed in
the Studio; the digest entry carries `source` so the reader knows which. The synthesis
keeps `source=field` by definition (phase 37).

### Project reports before Campaign (decided 2026-09-06)
The hub's Reporting section now opens on **Project reports** — the Studio is where the
field's activity reports and the roll-ups generated from them live — with the campaign
dashboard second. The bare section URL lands on the Studio for anyone allowed to see it
and on Campaign for everyone else (`ReportingIndexRedirect`), never on a permission wall.

### Found by running it
**The dev Celery worker runs the code it started with.** `docker-compose` bind-mounts
the tree, but a worker process two days old still holds the old `facts.py`; the first
weekly the e2e created came back stamped `weekly.v1`. Restart `worker` (and `web`) after
pulling this phase — a facts document is only as new as the process that built it.

**`07` opened the export menu and waited for a download.** The spec predates phase 36's
Word/PDF menu and clicked the first button matching `/pdf|export/` — the menu trigger.
Repaired to pick the PDF item; it passes. **The two `13-field-reports` specs need
`seed_demo_reporting`'s field officer** (`field@commr.local`, "Amina Yusuf"), who was
never seeded into this workstation's dev database; they fail there on data, not code,
and are unchanged.

**An activity report authored before phase 35 crashed the editor** ("t.flags is
undefined"): REP-05 gained two sections then, and a row written earlier stores no body
for them, so `_detail` emitted those sections without `flags`. The detail now lays the
stored body over `blank_section_body()` (as the update and draft paths already did), and
the editor tolerates a missing list. Pinned by
`test_a_section_the_template_gained_later_still_reads_as_a_full_body`.

### Left deliberately
No scheduled Monday auto-draft (one Celery beat entry away); no "return to the field"
verb for an activity report needing correction (phase 35); no synthesis over web-authored
reports (phase 37); retiring the mobile Weekly/Monthly tiles awaits eHA; weekly aggregates
are not yet on the public facts seam for DHIS2.
