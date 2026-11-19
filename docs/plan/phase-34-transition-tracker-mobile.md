# Phase 34 — The Transition Tracker reaches the handset

## Status: ☑ done

## Goal
The second half of what was asked for on 2026-08-31. Phase 33 gave **MOB-18** a field
leg; this gives **MON-03** one, so the Transition Road Map → Transition Tracker pair
works end to end on a handset exactly as MOB-08 → MON-01 does: a field worker adds a
roadmap activity, review approves it, "Sync from roadmap" seeds the tracker, and the
worker then updates that row's status offline.

`BUILD_PLAN.md:2656` priced this half in advance — *"Any future tool that wants to edit
server state rather than propose it should expect MON-01's bill, not this one"* — and
that turned out to be the accurate description. MOB-18 cost a document and a tile.
MON-03 cost a drift migration, a new inbox slot, and the parameterisation of every
tracker file on the handset.

## Requirement IDs
**W-MON-03-030** (new), **M-MON03-010/020/030** (new), **FR-M-043** (new); sync contract
**§7.11** (new), §7.2 / §7.3 / §7.10 / §5 revised; SRD-M §3B revised. Discovered work.

## Depends on
Phases 16 (MON-01 mobile), 17 (MON-03 web), 31 (tracker vocabularies + row history),
33 (MOB-18 field capture).

## Tasks
- [x] `MON03_ROW_UPDATE` document (`mode: "system"`, `sections: []`) + `ROW_UPDATE_TOOLS`
- [x] `_apply_row_delta(submission, *, model, kind)` — the shared body both delta
      handlers became; `_tracker_inbox_payload` likewise
- [x] Inbox: a `transition_rows` slot, its own page bound, a fourth `(items, complete)`
      pair to `_merged_cursor`, and the serializer field
- [x] Mobile: `tracker_rows.trackerKind`, `schemaVersion` 8, the exported schema, the
      generated migration, and a `v7 → v8` case
- [x] Mobile: `TrackerKindConfig`, threaded through the repository, the history
      repository, the screen and the sheet; `registerFactoryParam` in DI
- [x] Mobile: the `MON-03` route branch, the tile, and `transition_rows` consumed
- [x] Corpus re-vendored on the handset and the bundled seed regenerated
- [x] `_month_range` — MON-03's `timeline` carries the roadmap's whole range, found
      by exercising the finished loop on the local stack
- [x] Docs: the contract's four revised sections and its new §7.11, W-MON-03-030, the
      M-MON03 block, FR-M-043, and the four places that said MON-03 was web-only

## Acceptance
- [x] A MON-03 delta applies and auto-approves; a stale one returns `STALE_ROW_VERSION`
      with `current_row`; an unknown status returns `UNKNOWN_OPTION_CODE` at
      `changes/status`; an out-of-scope tracker returns `FORBIDDEN`
- [x] The two delta tools refuse each other's trackers (`NOT_FOUND`)
- [x] Transition rows ride `transition_rows` and **never** `tracker_rows`; the shared
      inbox cursor still quiesces with four streams
- [x] On the handset: a kind-scoped list shows only its own rows, the counts count only
      their own kind, a delta carries `mon03_row_update` against its own tracker uuid,
      and the history sheet reads the transition path
- [x] **A MON-01 row and a MON-03 row in the same mirror never appear in each other's
      list** — the assertion this phase exists to make
- [x] `v7 → v8` preserves every mirrored row, its unsent delta included, and defaults
      `trackerKind` to `implementation`
- [x] `make test` (1392 → 1405), `make lint`, `make lint-imports` (17 kept),
      `make coverage`, `make openapi`; `flutter test` (796 → 810), `flutter analyze`
      clean, ARB parity both ways, corpus re-vendored (18 documents) and the bundled
      seed regenerated (16 documents, `1-cc778927fa6a`)

## Notes / decisions log

### A new inbox key, not a new meaning for an old one

The one decision the whole phase turns on. Transition rows could have been appended to
`tracker_rows` — the server can tell them apart, every item already carries its tracker
id, and adding a `tracker_kind` field would have documented the difference.

It would also have broken every handset already in the field, and broken it *silently*,
which is worse than breaking it loudly. A pre-phase-34 build reads that array with no
filter and no kind discriminator. Transition rows arriving there would mirror into the
same table and then appear inside the Implementation Plan looking entirely correct —
`activity` and `status` exist on both kinds, so nothing on a card would look wrong —
inflate the community activity counts so a card promises work the tool cannot show, and
on edit push a `mon01_row_update` against a `TransitionTracker` uuid. That last one
returns `NOT_FOUND`: a needs-attention reason that is untrue and that the worker has no
way to act on. Phase 16's Refresh, which now drains every page in one press, would
deliver the whole set in one go.

The contract had already ruled on this shape, in §7.8, for the project-assignment key:
*"A **new top-level key, not a new `kind` inside `items`**: a v1 handset ignores a key it
does not know, but switches on the `kind` enum it does."* This is the same rule reaching
its second application, which is the best evidence a rule was worth writing down. The
new slot is §7.11.

Two consequences worth stating, because both were nearly missed:

* The receiving client takes the kind **from the key the row arrived on**, not from the
  `tracker_kind` field the server also sends. That field is informational. Filing by
  slot means a row can only ever be recorded as the kind of the endpoint that carried
  it, and no client bug can produce a mis-filed row.
* The drain terminator's definition of "empty" had to grow with the slot. A page
  carrying nothing but transition rows is not a quiet stream, and treating it as one
  stops the drain early and leaves rows on the server with nothing on the handset
  saying anything was missed.

### One screen, parameterised — the web had already answered this

MON-01 and MON-03 are one behaviour class: a server-owned row, edited repeatedly,
offline, as a row-scoped delta. They differ in which plan seeds them and which columns
they carry, and in nothing else. The web settled this first — `TrackerGrid` takes a
`kind` and serves all three trackers — so duplicating the handset's reconcile-on-read,
stale re-apply, community selector, remembered choice and discard wiring to change a
column list would have been the worse half of an already-made decision. Phase 31's
experience is the specific evidence: pairs like that drift within one release.

So `TrackerKindConfig` holds everything that differs — the stored kind, the tool code,
the history path segment, the title, the editable columns, the read-only planning
columns, and the remembered-community key — and one screen, one sheet, one repository
and one mirror table serve both. `TrackerRowView`'s ten named getters became `text(key)`
and `fact(key)`, and three constants that hard-coded MON-01's columns
(`kTrackerEditableColumns`, `kTrackerStatusList`, `kTrackerFieldsAWorkerMayEdit`) went
away rather than gaining a second copy.

The remembered community is deliberately **per kind**. The two tools cover different
work, and inheriting the other's community would open one of them on a list the worker
never asked for.

### The kind predicate lives in exactly one place, and the write path needed it too

One mirror table holding two kinds means every read has to filter, and a read that
forgets does not fail — it quietly shows one tracker's activities in the other's list.
So the predicate is written once, in `_ofThisKind()`, and every read goes through it.

Writing the isolation test found the half that had been missed: `saveDelta` and
`discardPending` looked their row up by `rowId` alone. The transition repository would
happily have edited MON-01's `row-1` and filed the delta under `mon03_row_update`. The
guard is the kind, not existence — which is exactly the distinction a bare id lookup
cannot make — so `_rowOfThisKind(rowId)` and `_updateRow(rowId)` now carry it, and every
by-id touch in the file goes through one of the two. This is the value of writing the
load-bearing test rather than assuming the parameterisation covered it.

`MyActivitiesScreen.rememberedCommunityKey` went the same way: it had become a second
copy of a literal the config already owns, which is precisely the drift the config
exists to prevent.

### A separate `tool_code`, not a `kind` in the payload

`mon01_row_update` and `mon03_row_update` are two codes for one payload shape. The
reason is mechanical rather than stylistic: the handler has to know which model a bare
`tracker` uuid belongs to *before* it can look it up. A `kind` inside the payload would
mean trusting the device to name the model, and the two handlers could no longer refuse
each other's ids — a real guard, since a delta filed under the wrong code names a row
that does not exist. It also keeps §7.8's rule intact in the other direction: a device
already switching on a `tool_code` is never handed a second meaning for it.

### The generalisations were two tokens wide, and that was the argument for making them

`_apply_mon01_row_delta` differed from a transition version in exactly two tokens — the
model class and the kind constant. `inbox_payload` differed in three. Both are now
shared bodies with the kind passed in, and the long scope-symmetry comment lives in the
shared body where it applies to both rather than in one of two copies where it would
have gone stale in one of them.

### Found by running the loop on real data, not by a test

Seeding the local stack to exercise the finished feature end to end turned up a defect
no test on either side was positioned to see: `transition_roadmap_rows_for_tracker`
mapped MON-03's single `timeline` column as `timeline_start or timeline_end`. That was
right when the roadmap's timeline was one month; phase 33 made it a **range**, and from
then on a Sep–Nov handover activity reached the tracker — and the handset — reading
`2026-09`.

Nothing failed. No validation refused it, no exception surfaced, and the value looked
like a perfectly ordinary month. The plan's own dates were simply halved on the screen
of the person doing the work, which is the class of bug that survives a green suite and
is caught by opening the thing and looking at it.

`_month_range` now collapses the two columns, and the parametrized test covers the cases
the one-liner had folded together: a real range, a single month said once rather than
twice, either half alone, neither, and a reversed pair. That last one is rendered **in
the order stored** rather than tidied: `date_range` refuses an end before a start at
capture, so a reversed pair means somebody typed it into the web grid, and a projection
that silently sorts it would hide the only evidence of that.

Existing tracker rows keep the value they were seeded with. "Sync from roadmap" appends
and adopts; it deliberately does not refresh a tracked row's planning columns, because
`timeline` is web-editable (`EDITABLE_COLUMNS[TRANSITION]`) and a refresh would clobber
a manager's correction with the plan's older text. Rows seeded before this fix therefore
still read as one month, and re-deriving them is a data task rather than a code one.

### Left deliberately

**A community's detail screen counts MON-01's activities only.** Its "Activities (N)"
button pushes `/tool/mon-01?community=…`; MON-03 is reached from the tool grid and picks
its community inside the tool. A second count line was rejected as noise on a screen
that already carries five: a worker doing handover work opens the handover tool, and the
community selector inside it is the same shortcut in one tap more. Worth revisiting if
eHA reports otherwise from the pilot.

**The compatibility check that matters is a manual one, and it should be done rather
than assumed.** Point a pre-phase-34 build at this server, press "Get forms and lists
again", and confirm the Implementation Plan shows only implementation rows and the
community counts are unchanged. No unit test on either side can make that assertion —
the whole argument for the new key is about a build that is not in this repo.
