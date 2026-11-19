# Phase 31 — The Implementation Plan tool, finished

## Status: ☑ done

## Goal
Asked for (2026-08-28) as "the implementation plan tool on the mobile, as part of the
monitoring tools, so field workers can update a community's action plan like the web".

**It already existed.** MON-01 shipped in mobile Phase 9.1 and has been a tile in the
Monitoring section since: a hand-built list screen, a row-update sheet, a drift mirror
fed by the `tracker_rows` inbox slot, row-scoped deltas in the ordinary outbox, the
stale-`row_version` re-apply flow, a "Mine" filter and two test suites. The server half
shipped in phase 16.

So this phase is what verifying that claim turned up: five real gaps, and a rename so
the tool reads as the thing it tracks.

## Requirement IDs
**W-MON-01-050** (new), W-MON-001 (revised), W-SYS-013 (revised), W-SYS-002,
W-MON-05-010; **FR-M-040** (corrected), FR-W-060 (revised); M-MON01-010/020/030,
M-DATA-002 (corrected); sync contract §6, §7.2, **§7.10** (new). Discovered work.

## Depends on
Phases 2 (refdata), 5 (forms engine), 16/17 (monitoring), 29 (plan row identity),
30 (reference data propagation).

## Tasks
- [x] `refdata.unknown_option_codes` — the option-code policy in one place, where it had
      grown two hand-written copies; `option_snapshot` moved down from forms_engine and
      finally **given a caller** (`push_batch`), which it never had
- [x] `monitoring.enums.TRACKER_OPTION_LISTS` + `rows._option_code_errors`, checked
      inside `apply_row_patch` and `append_row` — on the **diff**, not the payload
- [x] `workflow` passes a handler's `errors` list through instead of nesting it, so
      `errors[].code` and `errors[].error_code` both survive to the device
- [x] `_status_rollup` keyed by code, ordered by the option list; the dashboard sweep
      reads the vocabulary once; `StatusRollup` is `Record<string, number>` and
      `SummaryChips` renders what it is given
- [x] `row_history` scope-gated on both trackers, `row_id` validated, page capped
- [x] `DisseminationChecklistService.create` routes `rows` through `new_row` + the check
- [x] `label_ha` for `plan_activity_status`; `seed_option_lists` fills a blank Hausa
      label on re-seed; the admin UI gained a Hausa column
- [x] Mobile: renamed to **Implementation Plan**, `trackerTitle` collapsed into
      `toolTracker`, statuses read from the option mirror, openable from a community,
      row history read live
- [x] Docs: sync contract §6/§7.2/§7.10, FR-M-040, M-DATA-002, W-SYS-013, W-MON-001,
      W-MON-01-050, FR-W-060

## Acceptance
- [x] An unknown `status` is refused from the web PATCH, the row-add drawer and the sync
      delta, with `UNKNOWN_OPTION_CODE` on the wire and the row untouched
- [x] A row already storing a legacy code can still be edited, and that code written back
- [x] An option an admin adds is counted by the roll-up chips instead of vanishing
- [x] A ward-scoped user cannot read another ward's row history; a user with no
      permissions at all still can, within scope
- [x] A rejected delta stores no submission and is accepted after the option is added
- [x] The handset offers a status added after the release, in the admin's order, with a
      Hausa label; a retired one still reads and is not silently overwritten
- [x] A community opens its own activities, with a count, on either of its two ids
- [x] `make test` (1369), `make lint`, `make lint-imports` (17 kept), `make coverage`;
      `flutter test` (772), `flutter analyze` clean

## Notes / decisions log

### Validate the diff, not the payload

The load-bearing detail, and the one thing here that could have broken the mobile leg it
was meant to protect. `apply_row_patch` already computes which keys actually change; the
check runs on that set only.

A row seeded before the vocabulary settled — or written by an older client — holds a
code the list may no longer have. Validating the submitted payload would make that row
uneditable from the very handset the server handed it to, and it would fail on `status`,
the field the device most wants to change. Checking only changed values makes *what a
device can be handed is what it can write back* hold mechanically rather than by
trusting the client to send changed fields only, which nothing enforces.
`test_writing_back_the_code_you_were_handed_is_not_a_refusal` is named after the rule so
that nobody simplifies it away.

### Door validation alone would not have fixed the reported harm

`_status_rollup` seeded three counters and did `if status in counts`. So the fix stops at
the door and the *display* still lies: an admin adds a status, every write door accepts
it, and the chips on the community hub add up to fewer rows than the tracker holds. The
shape was pinned in TypeScript too.

Two coherent endings, and this took the harder one: the roll-up is now keyed by whatever
codes the rows hold, so `plan_activity_status` stays editable. Closing the list would
have been cheaper and would have retracted a W-SYS-013 promise for a presentation
limitation.

Phase 30's `closed` audit missed this class because it looked at lists read by
*derivation* logic (quadrants, scoring weights, GESI) and not at lists read by *roll-up*
logic. Same mechanism, different reader. **`progress_status` (`_advocacy_progress`) and
`readiness_status` (`_readiness_donut`) have the identical defect and are not fixed
here** — they are mobilization's, with their own colour and ordering assumptions. Phase
32.

### `mon01_row_update`'s document is not the place for the binding

Tempting, and wrong: `iter_bound` walks `render.sections`, so binding the columns there
means giving a `mode: "system"` document non-empty sections — publishing a document that
claims to render a form it must never render, when all four of its properties are hidden
by contract. It would also duplicate the ten editable columns into a second source of
truth beside `EDITABLE_COLUMNS`, need a document version to narrow later, and still
cover only the sync door: the web PATCH, `append_row` and the other two tracker kinds
have no document at all. A declared table in `enums.py` beside `EDITABLE_COLUMNS` is the
`PLAN_OPTION_LISTS` pattern, which exists for exactly this case.

`communication_method` and `target_audience` are deliberately **not** bound, though a
`communication_channels` list exists: the web offers free text there and rows already
store prose. Binding them would refuse the next edit of every row typed before the
binding existed — the regression phase 30 nearly shipped with the plan grids.

### Two keys, and why both spellings have to survive

The handset reads `errors[].code` for a vocabulary miss and `errors[].error_code` for a
stale row version, because the two failures have different fixes: pull reference data
and re-push, versus show the refreshed row. `workflow`'s `_DeltaRejected` handler
flattened `data` into a single dict keyed `error_code`, which would have nested the new
list as `errors[0].errors` — invisible to both branches. It passes a list through now,
and one test asserts the two spellings side by side so a future tidy-up cannot merge
them.

A rejected delta rolls back through the existing savepoint, so no carrier submission is
stored and the same `client_uuid` can be pushed again once the device catches up. That
came free; it is asserted rather than assumed.

### Three things found while reading, and what happened to each

- **`row_history` had no scope check** on either tracker — `_authenticated` only, where
  every sibling checks scope, so a community uuid plus a row uuid was an instance-wide
  read of who edited what. Phase 29 swept 22 of these; these two survived because
  nothing on the web called them out of scope. Fixed, with **no** permission check added:
  the handset reads this and a Field Worker holds none, so scope is the honest line and a
  test pins its absence.
- **`?row_id=<junk>` was a 500.** `TrackerRowChange.row_id` is a `UUIDField` and there is
  no DRF exception handler. Always reachable; it mattered now because the handset was
  about to start calling that endpoint.
- **`DisseminationChecklistService.create` wrote `data["rows"]` straight to the model** —
  no filter, no `new_row`, no validation, so a client could create rows with no `row_id`
  that `find_row` can never match, making them unpatchable and unhistoried. The web only
  ever posts `rows: []`, which is why nothing had noticed.

`option_snapshot` turned out to have **no caller anywhere** — phase 30 shipped the
optimisation and never entered it, so every record in a 200-delta batch re-read the same
vocabulary. It moved down to refdata (where the tracker rows and plan grids can also
reach it) and `push_batch` now enters it.

### The Hausa constraint, and the one place it is *not* fixed in refdata

Four of ~364 seeded option codes carry `label_ha`, and `plan_activity_status` carried
none — while the tracker had real reviewed Hausa in its ARB. Sourcing labels naively
from reference data would have traded a live bug for a Hausa regression on the screen
field workers use most.

Fixed in refdata rather than bridged in Dart: a Dart-side fallback map would re-create
the duplication W-SYS-013 just deleted and make the handset and the web disagree about
labels for a subset of codes. The three translations moved into the fixture,
`seed_option_lists` now fills a **blank** `label_ha` on re-seed (blank-to-filled is the
only direction that cannot undo an admin's own edit), and the admin UI gained the Hausa
column it never had — without which every option anyone adds is English-only on a
bilingual handset.

297 option labels still have no Hausa. That is a translation backlog, not a code gap, and
the review packet tracks it.

### The handset, and a bug the tests could not see

`TrackerRowRepository._communityNames()` keyed on `communities.id`, but that column is
`mine?.id ?? serverId` while a tracker row's `communityId` always comes from the inbox
and is therefore always the *server* id. So for every community the handset mapped
itself, the card rendered with **no community name** and sorted under the empty string.
`PullService._projectForCommunity` already used the both-ids predicate for the same
reason, two hundred lines away. Found by planning the community filter, not by a test —
and now covered by one.

The Hausa layout walk earned its keep again: the new filter bar (a settlement chip, the
Mine chip and the hint on one `Row`) overflowed at 360 dp in Hausa, and the walk caught
it before the change left the machine. Three growable things on one line is one more
than a narrow screen has room for; it is a `Wrap` with the hint below now.

### Row history: online-only, and the argument that decided it

Requested, and built as a live read rather than a mirror. An inbox slot was rejected on
three grounds, in the order they matter: `TrackerRowChange` is append-only and never
pruned, so a history stream can never quiesce on a **shared** cursor whose merge pins to
the truncated stream and replays the others — `outcomes` included, the one thing a device
cannot re-derive; it would mirror a fleet-wide record of other people's names permanently
onto a handset that gets stolen in a market; and keeping it out of drift keeps
`schemaVersion` at 7, so no migration, no exported schema, no generated migration test.

The cost is honest and it is in the copy: with no reachable server the sheet says *when*
the history will appear, never that the worker is offline (M-UI-006). The case that
matters is tested — the Save button behind it still queues its delta.

### Left deliberately

The renaming stopped at the label. The file is still `my_activities_screen.dart` and the
feature is still `lib/features/tracker/`: the screen is the same one, and renaming either
costs every reader who greps the phase-9 notes for it.

`trackerTitle` and `toolTracker` held the same string, so the rename collapsed them.
Worth noting the CI parity gate is **one-directional** (`en ⊆ ha`) — a key deleted from
English and left in Hausa passes green as dead weight, so both files were checked by
hand.
