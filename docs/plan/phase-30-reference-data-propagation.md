# Phase 30 — Reference data that actually propagates

## Status: ☑ done

## Goal
An edit to an option list reaches every surface that shows it: the web, the handset,
the exports. Reported (2026-08-27) as "additions or deletions to an option list do not
reflect". It was three independent bugs, on three surfaces, and none of them was a
caching problem — the TanStack cache and the sync transport were both working.

## Requirement IDs
W-SYS-013 (substantially revised), W-BE-016, W-MOB08-050; `rendering-contract-v1` §5.1
(new); architecture §7.1 (the reference stream's high-water mark). Discovered work.

## Depends on
Phases 2 (refdata), 5 (forms engine), 10/11 (plan grids), 29 (plan row identity).

## Tasks
- [x] `seed_form_schemas._unpin_bound_options` strips the `enum` from every
      option-list-bound property, derived from the render bindings rather than by
      deleting 44 literals; `rendering.validate_render` refuses one as a belt to that
      braces
- [x] `forms_engine/bound_options.py` + `_bound_option_errors` — the refdata-backed
      pass, with a `contextvars` snapshot for batch pushes and a narrowed
      `option_item_codes(list_codes)`
- [x] `plan_schemas.PLAN_OPTION_LISTS` + `_option_code_errors` — the same for the plan
      grids, which have no render block to derive a binding from
- [x] `mobilization/serializers.py`: `ChoiceField` → `CharField` for the eight open
      bound fields; `PlanService._label_maps` reads `option_labels`
- [x] `OptionListService.delete_item` retires instead of deleting; item codes are
      immutable; `delete_list` refuses a list a published document binds, through the
      `register_reference_checker("OptionList", …)` seam
- [x] `OptionList.closed` + the twelve fixed vocabularies flagged in the fixture;
      `add_item` / retirement refuse on them
- [x] Column widths: every column holding a bound code widened to 64 (three apps)
- [x] Nine legacy code spellings seeded as **retired** items (migration 0006) and the
      seeded `sustainability_areas` codes aligned to the invariant (0005)
- [x] `useOptionItems` / `useOptionSets` / `useOptionLabels`; the 55 hardcoded web
      vocabularies deleted; admin UI says Retire, and shows a fixed vocabulary as
      labels-only
- [x] Mobile seed re-synced (`_meta.version` → `1.5-refdata-is-validation-truth`) and
      `seed_loader` honours `active`
- [x] `rendering-contract-v1.md` §5.1 + changelog; `make test`, `make lint`,
      `make lint-imports`, `make coverage`, `make openapi`, `flutter test`,
      `flutter analyze` green

## Acceptance
- [x] An option added in the admin UI appears in the web plan grid with no reload and
      on the handset after a sync
- [x] A retired option disappears from both, and rows that stored it still read as words
- [x] A code in no list is refused, from both the web door and the sync door
- [x] Editing a fixed vocabulary's *labels* works; adding to one is refused
- [x] Deleting a reference row can no longer stall the reference stream

## Notes / decisions log

### The three bugs

**1. The web read almost none of the reference data it let you edit.** 55 of the 60
lists were module-level `const` arrays in the bundle — so an edit needed a redeploy,
not a reload. Several had drifted in *codes*, not just labels, and those codes are
what submissions store.

**2. On mobile an addition reached the device and died at render.**
`option_catalog.choicesFor` filtered choices against the published schema's `enum`,
and 26 of 30 bound fields pinned one. The four that did not *did* pick up additions —
which is the diagnostic that matched "it works on some fields". The mirror image was
worse: `choicesFor` **re-appended** enum codes refdata no longer had, so a retired
option came back labelled `humanize(code)` with no `label_ha`.

**3. A hard delete was unrecoverable and took other edits with it.**
`reference_delta` computes its high-water mark as `MAX(updated_at)` over *surviving*
rows. Deleting the row an admin had just edited — the likeliest row to be newest —
moved that mark backwards, so `changed` went False and the server answered *"Reference
data unchanged"* on the very pull where it wasn't, **suppressing every other pending
reference change on the shared cursor**. Nothing could have said otherwise: option
items are not in the tombstone loop, and the client only ever upserts them.
`test_a_hard_delete_would_stall_the_stream_which_is_why_we_retire` deletes a row raw
and asserts the stall, so the reasoning outlives the fix.

### Why the option list, not the schema, is the validation truth

The two halves had different lifetimes — an immutable published document (P-QA-5) and
a runtime-editable vocabulary (W-SYS-013) — so they could not be kept in agreement,
only in disagreement. A test existed for exactly this
(`test_bound_option_lists_name_the_same_codes_as_the_schema_pins`) and could never
have caught it: it compared the schema against the *seed*, so it saw everything except
an admin's edit. It has been replaced by its inverse, plus a positive test, because
removing the enums made it **silently vacuous** rather than red — it `continue`s when
there is no enum. That failure mode is the reason both replacements assert the
invariant directly.

Reconciling published v1 documents in place is legitimate here and the repo already
said why: the MOB-04 v2 comment explains that a *narrowing* enum needs a new version
because it retro-invalidates stored payloads. Removing one only widens.

### Three things this nearly shipped broken

- **A regression of its own making.** Once the plan grids validated against refdata,
  the web dropdowns — still hardcoded at that point — would have sent `sms`, `donor`
  and `door_to_door` and been rejected: the grid refusing its own options. The nine
  legacy spellings now exist as retired items, which was the plan's answer to stored
  data and turned out to be the answer to this too.
- **`readiness_status` quietly lost a rule.** Its enum had no `""`, so it was also
  enforcing non-blankness, which MOB-19 requires. Restored as `minLength: 1` — the
  vocabulary moved to refdata, the *shape* rule stayed in the schema, which is the
  right split.
- **The first enum-strip was shallow**, missed the six bindings inside repeatable
  groups, and then injected an empty `properties` into MOB-09's free-form group scope
  — whose six groups all share `property: "sections"`. `validate_render` caught both
  before anything published.

### `closed`, and why `is_system` was not enough

Twelve lists back server logic that compares against their exact codes, and all but
one fail **silently**: `QuadrantService.derive` files an unrecognised influence level
as Q4 Monitor; a sanitation status with no weight contributes nothing to the deficit;
GESI counts bucket anything that is not `male`/`female` as `unspecified`; a new sector
scores 0.0. `is_system` on an *item* already meant relabel-only, but nothing checked
it when **adding** — and adding is what breaks these. `OptionList.closed` is the
list-level half, and `test_closed_vocabularies` asserts each list against the code
that reads it.

Building that test corrected two claims from the design review and found a real one:
`resource_availability` is read by nothing (the `== "yes"` cited for it is mob07's
unbound `available` widget), while the seeded `sustainability_areas` codes disagreed
with `SUSTAINABILITY_AREA_CODES` on five of ten. Nothing read that list, so nothing
broke — until the grid was pointed at refdata, at which point `save_plan` would have
refused every row and the fixed grid would have shown a permanent "—". The seed was
corrected *to* the invariant (migration 0005), not the reverse.

### Fail closed, except on a list that is not there

`_bound_option_errors` refuses a code a list does not have, but skips a list that is
absent from the instance entirely — following `_render_check`, which made the same
call. A session-wide seed was tried first and abandoned: several suites build their own
vocabularies and collide on `OptionList.code`'s unique constraint. What makes the
lenient case safe is the other end — `validate_render` refuses to publish a document
naming an unknown list, and `delete_list` now refuses to remove one a published
document binds — so "absent" can only mean "never seeded", never "deleted underneath a
live form". `seed_option_lists` gained `--only` so the suites that do need the
vocabularies can seed the nine they use rather than all sixty (5× faster on that
package).

### Immutable codes, and the guard that was never running

`update_item` used to allow a code change while `reference_count(item) == 0`. It always
was 0: no reference checker is registered for `OptionItem`, so the guard was dead code
and every code was renameable — including ones stored in submissions, plan rows and
every handset's option catalogue, all of which a rename silently orphans. Building a
real checker would mean a JSONB scan per item and the list serializer asks for the count
once *per row*, so the rule is structural instead: retire and re-add.

### Left deliberately

The DIP planner's four yes/no school columns keep their inline choices: `yes_no` is
`closed`, so its codes cannot change, and an async read for "Yes"/"No" would only add a
loading dependency to a grid. `SUSTAINABILITY_AREA_LABELS` stays a frontend constant
for the same reason plus a stronger one — it is the key of a fixed grid, and a stored
code matching no option renders as a permanent "—" in a grid whose rows cannot be
added or deleted.

### An unforced cost worth recording

Two files (`plans/columns.ts`, `PlansTab.tsx`) were run through `prettier --write`
mid-change. There is no prettier config in the repo and the codebase writes wide lines,
so prettier's 80-column default reformatted them wholesale — several hundred lines of
noise on top of a much smaller real change. Re-running at `--print-width 200` recovered
most of it, but not all. Don't reach for a formatter a repo has not adopted.
