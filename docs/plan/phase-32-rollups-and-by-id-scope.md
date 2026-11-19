# Phase 32 — The rest of the roll-ups, and the by-id reads

## Status: ☑ done

## Goal
The discovered work phase 31 recorded rather than swept: two more status roll-ups that
drop what their write door accepts, the by-id reads that check existence where the list
beside them checks scope, and the supervision door that runs no cross-checks. Plus the
handset gap the same session turned up — a built, published form telling a worker it is
unbuilt.

## Requirement IDs
W-SYS-013 (roll-ups), W-SYS-002 (by-id scope), W-MON-02 / M-MON02-010 (the web door),
W-MOB19-010 (`readiness_status` closed), M-SYS-011 (the schema seed). Discovered work
from phases 31 and 30.

## Depends on
Phases 2 (refdata), 16/17 (monitoring), 30, 31.

## Tasks
- [x] `refdata.code_tally` — the counting half beside `option_code_order`, so the four
      roll-ups stop each re-writing the same three lines and the same bug with them
- [x] `_action_rollup` and `_advocacy_progress` keyed by code; `_status_rollup` moved
      onto the shared helper
- [x] `readiness_status` flagged `closed` instead — see below
- [x] `Plan.status_rollup` / `progress.by_status` are `Record<string, number>`;
      `PlanChips` renders what the server counted, labelled through `useOptionLabels`
- [x] `get_visit` and `get_session` scoped through their community
- [x] The supervision **web** door runs `check_supervision`, which only the sync door ran
- [x] Mobile: `assets/seed/form_schemas_seed.json` + `SeedLoader.ensureSchemasSeeded`,
      and a placeholder that tells "not built" apart from "not synced"

## Acceptance
- [x] A status an admin adds is counted by the action-plan and advocacy chips
- [x] A retired status is still counted, and earns no permanent zero bucket
- [x] The readiness donut stays Yes/Partly/No, and its list refuses an addition
- [x] A ward-scoped user cannot read another ward's supervision visit or attendance
      session by id; an in-scope user still can
- [x] A supervision visit assessing none of the 13 areas is refused on both doors
- [x] The Action Plan renders on a device that has never synced, and every registered
      tool with a `schemaCode` has a document in the seed
- [x] `make test` (1379), `make lint`, `make lint-imports`, `make coverage`;
      `flutter test` (779), `flutter analyze` clean

## Notes / decisions log

### Two of the three roll-ups became total; one became closed

Phase 31 asked the question once and answered it once, for `plan_activity_status`. The
same question had to be asked of each remaining list, and the answers differ — which is
why this was not a mechanical sweep.

`progress_status` is a workflow state like the tracker's, so **total**: the vocabulary
stays editable and the chips render whatever comes back.

`readiness_status` is **closed** instead, and that is the one deliberate retraction of
editability here. W-MOB19-010 names Yes/Partly/No; the donut gives each of the three a
meaning through colour — green, amber, red — over a **fixed ten-row grid**. A fourth
value has neither a colour nor a place on that scale, and rendering it grey beside the
three would read as "unclassified", which is not a readiness judgement. This is the same
reasoning that closed `yes_no` and `actionable` in phase 30: a list is closed when the
*requirement* names its values, not when the implementation finds them convenient.
Labels stay editable, so an admin can still call it "Partially".

### A correction to what phase 31 recorded

Phase 31's open-items note said four by-id reads were unscoped: `get_visit`,
`get_session`, `get_tally`, `get_record`. Only the first two are — `get_tally` and
`get_record` already run `_scoped_campaign`, which scopes through the DIP day's plan.
The note repeated a design review's claim without checking it, and the overview entry
has been corrected.

The two real ones are the phase-29 class exactly: the *list* beside them is scoped and
the by-id read is not, so a uuid was a read of any community's data on the instance.
Neither is a harmless read — a supervision visit carries observations and named
follow-ups, and an attendance session carries names, sexes and phone numbers. `view_pii`
gates the *fields*; scope is what keeps the row itself private.

An attendance session with no community is a campaign-day sheet rather than a community
activity, and those are scoped by their DIP day elsewhere — so a null community is not
treated as out of scope here.

### The supervision door disagreed with itself

`register_validator(MON02_SUPERVISION_TOOL, check_supervision)` blocked a handset from
submitting a visit that assesses none of the 13 focus areas (M-MON02-010). The web door
ran nothing, so the two doors disagreed about what a visit *is* — and `_compliance_strip`
then reports an empty visit as 0% compliance rather than as unassessed, which is a
different and worse claim.

One test fixture was creating exactly that visit, and only because the door allowed it.
It now assesses one area, which is what a handset would have sent all along. The
permission test still sends no areas on purpose: permission is refused before the content
check runs, and a caller who may not do this at all must not learn anything about the
payload's validity.

### The handset told a worker a built tool was unbuilt

A tool with a `schemaCode` and no row in `formSchemas` fell through to
`PlaceholderToolScreen`, which says *"This tool arrives in build phase 13."* MOB-08 is
built, published and titled "Action Plan" on the server; the device simply had not pulled
the document. A screen that explains an absence with the wrong reason is worse than one
that says nothing, and this one sends the reader to the roadmap for a problem a sync
fixes.

Two fixes, because the seed removes the state and the placeholder removes the lie when it
is still reached (a tool published after a build shipped):

**The documents ship in the bundle**, generated from the backend's own corpus by
`tool/build_form_schema_seed.py` — 14 documents, 126 KB — and seeded on first launch
beside the option lists, version-gated on a content hash so a regenerated file that
changed nothing cannot leave devices out of step with it.

**`insertOrIgnore`, never upsert**, and that is the whole safety argument. The backend
reconciles a published document in place when a change only widens it — phase 30 removed
the bound `enum`s that way — so a synced v1 can be *newer* than the bundled v1. An upsert
would push the stale asset back over it. A document the device already has, from any
source, wins. Only the highest version of each code is seeded: a device that has never
synced holds no drafts against an older version, so there is nothing for one to bind to.

The two seeds are also isolated from each other. `main` awaits `ensureSeeded()` before the
app can open, so one unreadable asset must not take the launch down or deny the device the
other seed; a failure is written to the diagnostics log rather than swallowed, because a
device that renders no forms should be able to say why.

`test_every_registered_tool_with_a_schemaCode_has_a_document` is the guard that matters:
a tool added to `kTools` whose document nobody regenerated fails in CI rather than on a
handset in a ward.

### A test that deadlocked rather than failed

Seeding inside a `testWidgets` body hung for ten minutes and reported nothing useful.
`rootBundle` goes through a platform channel, and a widget test's fake-async zone never
drains it, so awaiting the load directly deadlocks. `tester.runAsync` is the remedy, and
it is worth knowing before the next person seeds an asset in a widget test — the plain
`test()` in `form_schema_seed_test.dart` never hit it.

### Still open

- `MON-05` has no scope model at all: `DisseminationChecklistService.list` returns every
  checklist on the instance and its writes gate on `MANAGE_MONITORING` with no project
  check. Deliberately not half-fixed here — scoping one by-id read while its list stays
  open would be inconsistent in a way that reads as done.
- 297 option labels still have no Hausa. A translation backlog, tracked by the mobile
  repo's review packet, not a code gap.
