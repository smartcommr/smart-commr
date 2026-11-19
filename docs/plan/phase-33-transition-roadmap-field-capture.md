# Phase 33 — The Transition Road Map gains a field leg

## Status: ☑ done

## Goal
Asked for (2026-08-31) as "the same for the transition roadmap plan and the transition
tracker" — MOB-08 → MON-01's mobile leg, one CoMM-R component over. This is the first
half: **MOB-18**, a field worker adding one activity to a community's Transition Road
Map. MON-03's tracker leg is phase 34, deliberately separate, because the two cost
wildly different amounts and `BUILD_PLAN.md:2656` already priced the difference:
*"Any future tool that wants to edit server state rather than propose it should expect
MON-01's bill, not this one."*

MOB-18 is the cheap half, and this phase is mostly the proof of that: a document, a
materializer, a tile, and one widget the contract has been holding open since v1.

## Requirement IDs
**W-MOB18-020** (new), **M-MOB18-010/020/030** (new), **FR-M-016** (new);
`rendering-contract-v1` §4 + §10 (`date_range` populated); sync contract §7.1
inventory. Discovered work.

## Depends on
Phases 5 (forms engine), 10/11 (plan tools), 17 (MON-03 web), 29 (plan row identity).

## Tasks
- [x] `date_range` populated: `WIDGET_APPEARANCES` gains `month`; the widget was
      already declared `("object",)` and already in the generated matrix
- [x] `MOB18_ACTIVITY` + `MOB18_ACTIVITY_RENDER`, published and corpus-pinned
- [x] `_append_field_activity` — the shared body MOB-08's materializer became, with
      `materialize_transition_roadmap_activity` beside it
- [x] Mobile: `date_range` answerable, `AppMonthField` + `_DateRangeField`,
      `AppDates.monthYear/monthName/parseMonth/formatMonth`
- [x] Mobile: `ToolDef(MOB-18)` + one ARB key; corpus re-vendored; bundled seed
      regenerated (15 documents, `1-a97ead810d8a`)
- [x] Docs: W-MOB18-020, the M-MOB18 block, FR-M-016, the contract §4/§9/§10 rows

## Acceptance
- [x] A published MOB-18 document a handset can push, and a form that renders from it
- [x] An approved capture is appended to the roadmap with provenance; a FINAL roadmap
      stays FINAL; a community with no roadmap gets a DRAFT one; a replay updates in
      place; the plan version bumps so a stale web editor is refused
- [x] The one `timeline` object lands as the grid's two month columns, and a missing
      timeline lands as two blanks rather than a crash
- [x] The roadmap row reaches MON-03 through "Sync from roadmap"
- [x] `make test` (1379 → 1392), `make lint`, `make lint-imports` (17 kept),
      `make coverage`; `flutter test` (788 → 796), `flutter analyze` clean

## Notes / decisions log

### The timeline is one answer, and that decided the widget

MOB-18's row carries `timeline_start` and `timeline_end` as `YYYY-MM`, and the web grid
renders two `month` inputs. The obvious mobile shape was two text fields — that is what
MOB-08 does with its own free-text timeline, and it would have cost nothing.

It was rejected because **a range whose end precedes its start is one bad answer, not
two**. Two fields are each individually valid and jointly wrong, and nothing in the
document can express the relationship. Only a control holding both halves can say so,
which is exactly what `date_range` — one property, type `object`, reserved since v1 and
used by nothing — was put in the contract for.

Reserved is not the same as unimplemented, and it turned out to be closer than expected:
`rendering.py:40` already declared the widget, the generated `widget_matrix.json` already
carried it, and the Flutter parser already mapped it (the matrix-drift test had forced
that years of phases ago). What was missing was one appearance, one line in
`isAnswerable`, and a control. **The contract id stays `rendering-v1`**: populating a
reserved slot is the opposite of repurposing one, and §10's "do not repurpose" list
loses an entry rather than gaining a caveat.

The degradation story was already correct and is the reason this is additive rather than
breaking: an older renderer treats `date_range` as not-answerable and shows the deferred
tile it shows for `photo` — an honest "not on this build", never a crash and never a
silent drop. The answer is optional in MOB-18, so nothing is blocked in the meantime.

### `AppMonthField` is a sibling of `AppDateField`, not a mode of it

`showDatePicker` makes a worker choose a day, and a `YYYY-MM` column then throws it
away. A control that asks for something it discards is the failure this codebase keeps
writing comments about, so the month picker asks for a year and a month: a stepper and
twelve tiles, everything ≥48 dp, one thumb.

Two columns rather than three, found on the second attempt: the tiles carry full month
names and Hausa's are longer than English's, so three across clipped at 360 dp. The
Hausa layout walk gained `/tool/mob-18` for exactly that reason, and the accessibility
sweep with it.

`AppDates` gained `monthYear`, `monthName`, `parseMonth` and `formatMonth` rather than
letting a `DateFormat.yMMMM(locale)` appear at a call site. That is the module's whole
reason for existing — `intl` has no `ha` locale and throws rather than falling back —
and a month formatter outside it would have been the next Hausa crash.

### The two materializers became one body

`materialize_action_plan_activity` and its transition twin differ in the model they
write, the columns they map and the tool they stamp. Everything else — the
publication-status rule, the DRAFT-if-absent rule, idempotency on
`provenance.submission` under `select_for_update`, the version bump that turns a stale
web editor's autosave into a 409 — is identical, and every one of those is the answer to
something that was got wrong once.

So they share `_append_field_activity` and each supplies a `row_values` closure. Sixty
duplicated lines would have been sixty lines where a fix could land in one and not the
other; a shared body means the next such property is written once. The cost is one
indirection, and the test in `monitoring/tests/test_tracker_plan_sync.py` covers both
halves precisely because the shared body makes a transition-only regression otherwise
invisible.

### The split lives in the materializer, on purpose

The capture carries `timeline: {start, end}`; the plan row carries `timeline_start` and
`timeline_end`. The two shapes meet in exactly one place.

It belongs there rather than in the document: a published document is a contract with
the renderer, not a description of the table the answer eventually reaches. Putting two
string properties in the document to match the grid would have made the *renderer*
carry the grid's shape — and lost the range check with it.

### What the snapshot tests are for

Two tests failed the moment the document was registered, and both were supposed to:
`test_seeded_documents_match_golden_fixtures` and `test_widget_matrix_fixture_matches_code`.
That is the corpus discipline working — a schema change must consciously update its
fixture. Worth recording that the matrix fixture is written with `sort_keys=True` while
the documents are written in insertion order; regenerating with the wrong one produced a
280-line diff for a three-line change before it was caught.

The Flutter side has the mirror of it: `_appearanceNames` in
`rendering_conformance_test.dart` is *stated*, not derived from the matrix it checks, so
a new appearance fails there until this build acknowledges it. Both gates fired, and
both were cheap to satisfy — which is the argument for having them.

### Left deliberately

`PLAN_OPTION_LISTS` still has no `"transition"` entry, so MOB-18 binds no vocabulary.
That is correct rather than pending: a roadmap row has no coded column. Its tracker's
`status` is bound (`TRACKER_OPTION_LISTS[TRANSITION]`, phase 31) and MON-03 seeds every
row `planned` itself, so there was never anything for a field worker to answer.
