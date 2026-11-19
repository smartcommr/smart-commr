# Phase 29 — Plan row identity, field-added activities, tracker re-sync

## Status: ☑ done

## Goal
Close the loop between the MOB-08 Action Plan and the MON-01 Implementation
Tracker, and let a field worker add an activity to a plan from a handset.
Discovered work (2026-08-26): the plan → tracker link was one-shot and matched on
free text, MOB-08 did not exist on mobile at all, and two live data-integrity bugs
in the plan write path made the whole thing unbuildable until fixed.

## Requirement IDs
W-MOB08-010 (revised), **W-MOB08-040**, **W-MOB08-050**, **W-BE-016**,
**W-MON-01-040** (new); W-MON-002, W-MON-03-010, W-UI-004, W-SYS-002 (revised);
**M-MOB08-010/020/030**, **FR-M-015** (new); FR-W-030, FR-W-060 (revised);
architecture §7.5, P-ADR-004.

## Depends on
Phases 10/11 (the plan tools), 16/17 (the living trackers), 5 (forms engine +
review workflow). Mobile side: BUILD_PLAN Phase 13.

## Tasks
- [x] `plan_schemas.ensure_row_ids` + `ROW_ID_KEY` — mints a stable `row_id` per
      plan row, first-wins on a duplicate, idempotent. Structural: out of
      `PLAN_COLUMNS` *and* out of `ROW_SCHEMAS` (see Notes)
- [x] `seed_sustainability_rows` mints its own ten; `PlanAdmin.readonly_fields`
      closes the paste-past-the-service hole
- [x] `0013_plan_row_identity` back-fills all seven plan models; `0014_plan_version`
      adds the concurrency token
- [x] `save_plan`: one-way `finalize` + one-way `reopen`, `expected_version` with
      `STALE_PLAN_VERSION` → 409, re-validation when a write leaves a plan FINAL,
      `select_for_update`
- [x] `_community_in_scope` delegates to `CommunityService.in_scope` — the 22-call-site
      W-SYS-002 fix; `monitoring._community` had the same defect and got the same fix
- [x] `plan_row_id` carried through both `*_rows_for_tracker` adapters into
      `source_link`
- [x] `rowlib.record_seeded_rows`; `_merge_plan_rows` (id match → orphan/text
      adoption → append); `ImplementationTrackerService.sync_rows` + route + view;
      MON-03 upgraded to the same matching; three missing scope checks closed
- [x] `mob08_activity`: JSON Schema, render block (`mode: form`), golden fixture,
      `materialize_action_plan_activity` + registration
- [x] FE: `version` + `row_id` echoed on save, 409 re-bases the editor, "Reopen for
      editing", MON-01 "Sync from action plan" (config-driven label)
- [x] Mobile: `ToolDef(MOB-08)`, ARB parity in both languages, corpus re-vendored,
      `mob08_slice_test.dart`
- [x] Docs: SRD-W, SRD-M, FRD-W, FRD-M, sync contract §7.1,
      `monitoring-component-explained.md`
- [x] `make test` (1311 passed), `make lint`, `make lint-imports`, `make openapi`;
      `flutter test` (755 passed), `flutter analyze --fatal-infos`

## Acceptance
- [x] A field worker can add an activity offline; it reviews, approves, and lands in
      the community's Action Plan with its provenance
- [x] "Sync from action plan" brings it into the tracker; a second sync adds nothing
- [x] Renaming a plan activity does not duplicate its tracker row
- [x] A finalized plan survives an autosave; a stale grid save is refused, not applied
- [x] A ward-scoped user cannot read or write another ward's plan

## Notes / decisions log

- **A finalized plan silently un-published itself on autosave (2026-08-26).** The
  live bug that made this phase necessary before it could be useful. `save_plan` set
  `status = FINAL if finalize else DRAFT`, and `PlansTab` autosaves the whole grid
  every ten seconds with `finalize: false` — so touching a finalized Action Plan
  reverted it to DRAFT within ten seconds. Everything downstream filters on FINAL
  (MON-01 seeding, MOB-18 prefill, `reporting.facts.planned_activities`), so the
  plan simply went quiet and nothing said so. The `PlanStatus` docstring shows the
  *mechanism* was intended ("web plans autosave as DRAFT"); the consequence for an
  already-FINAL plan was not, and no test covered it — `test_plans.py` only ever went
  draft → finalize, never finalize → edit.

  Fixed as **one-way flags** rather than a tri-state `finalize`: no nullable boolean,
  no `None`-vs-`False` ambiguity in DRF, and — the real reason — the frontend already
  deployed became harmless the moment the backend landed, with no coordinated deploy.
  Paired with a new rule: a write that leaves a plan FINAL must re-validate, or
  "preserve the status" is its own hole where a FINAL plan holds rows that never
  passed the gate.

  The e2e spec had been living off the old behaviour without anyone noticing. It
  clicked "Add row" — which appends a *blank* row — then filled row 0 and saved, so
  the plan it left behind held an invalid row and was only ever accepted because the
  draft save had un-published it first. Under the new rule it fails with a 400, which
  is the spec being wrong rather than the rule: it now fills the row it added, which
  is what a user does anyway. Worth stating because the suite runs against the
  persistent dev database in file order on one worker — so a spec that leaves the
  demo plan DRAFT quietly removes the FINAL precondition the MON-01 seeding and
  MOB-18 prefill in the later specs are there to exercise. Re-running the suite twice
  back to back is the cheap check for that, and is how this was confirmed.

  A hard lock on FINAL (refuse all writes until reopen) was considered and rejected:
  reopening flips to DRAFT, which pulls the community out of the tracker seed and the
  prefill for the whole editing session, so a report built mid-reopen silently
  undercounts. Preserve-plus-re-validate buys the same integrity with no dark window.

- **The grid is written wholesale, so a stale editor erased whatever it never saw.**
  `plan.rows = rows`, no merge and no token, while `PlanEditor` hydrates once behind
  a `loaded.current` guard and never re-reads. A field worker's approved activity
  would have been erased by the next autosave from an editor who loaded before it.
  Both halves are now closed: a plan-level `version` refused with
  `STALE_PLAN_VERSION`, and the materializer bumps that version — the interlock that
  turns a silent erasure into a 409. Neither is new scope: FR-W-030 has specified
  "version token per document; on conflict … merges manually" since v1.1, and
  line 279 already called autosave "draft state, not published". This closes two
  divergences rather than adding two features.

- **`row_id` is deliberately in neither registry.** Out of `PLAN_COLUMNS` because
  exports and the PDF iterate that registry, so staying out keeps a UUID off every
  donor-facing spreadsheet with no extra code. Out of `ROW_SCHEMAS` because every row
  schema is already `additionalProperties: True` — declaring it buys nothing and
  costs something real: a declared `row_id` that failed its type would address the
  error to `column: "row_id"`, and the grid highlights by matching a column key. That
  error is invisible on screen *and* blocks finalize, which is the worst failure mode
  available. A comment beside `ROW_SCHEMAS` records that if a row schema is ever
  tightened to `additionalProperties: False`, both structural keys must join its
  `properties` in the same change.

- **Duplicating a row was a live identity collision.** `repeatable-grid.tsx`
  implements "Duplicate row" as `{ ...rows[r] }`, which copies `row_id` verbatim and
  inserts the copy after the original — so `ensure_row_ids` re-mints the **later**
  occurrence. First-wins, so the original keeps whatever tracker row links to it and
  the copy is treated as the new activity it is. The rest of the grid was already
  safe: `setCell` spreads the row and `moveRow` swaps whole objects, so ids survive
  editing and reordering; only `addRow` drops it, which is correct.

- **An orphaned link is re-adopted, not duplicated.** Found by a test failure rather
  than by reading: a client that re-sends the grid without echoing `row_id` makes the
  plan mint fresh identity, orphaning the tracker's link. `_merge_plan_rows`
  therefore treats a tracker row as linked only if the id it points at is *still in
  the plan*; an id that is not — deleted row, or re-minted identity — is an orphan,
  and an orphan is adoptable by text. Without that rule the sync appends a second row
  for work already tracked, which is exactly the duplicate the ids exist to prevent.
  Text matches are also consumed from a list, so two plan rows sharing an activity
  name cannot both adopt the same tracker row and lose one silently.

- **Adoption changes only `source_link`, and that is on purpose.** No `row_version`
  bump and no `TrackerRowChange`: `source_link` is structural and absent from
  `EDITABLE_COLUMNS`, so bumping the version would invalidate every device's cached
  copy of the row for a change no human made and no column displays. The
  tracker-level audit records it instead.

- **Seeded and synced rows had no history at all.** `append_row` writes a
  `TrackerRowChange` for every manual row; seeding and syncing did not, so a row that
  arrived from a plan showed an empty provenance drawer — which reads as a bug to
  whoever is auditing it. `rowlib.record_seeded_rows` (one `bulk_create`, the same
  from-`None` diff shape) now covers creation-seeding and both syncs. `source` is a
  bare `CharField`, so `plan_seed` / `plan_sync` needed no migration.

- **W-SYS-002: the scope check was an existence check, in 22 places.**
  `mobilization._community_in_scope` was `CommunityService.get_community(...)["success"]`
  — authentication plus existence, no scoping — which is precisely the substitution
  `CommunityService.in_scope`'s own docstring warns about ("an existence check
  wearing a scope check's clothes"). Someone had already fixed `monitoring`'s delta
  handler to use the right helper and never went back; `monitoring._community` still
  had the same defect, and `TransitionTrackerService.sync_rows` plus both `add_row`
  methods had no community check at all, so `MANAGE_MONITORING` plus a uuid returned
  every row of a tracker the caller could not see. A ward-scoped user could read and
  write plans, stakeholders and resources for every community on the instance. All
  fixed here because the plan write path is what this phase opens to handsets. No
  test asserted the loose behaviour, and 322 existing mobilization/monitoring tests
  passed unchanged after the fix.

- **Mobile cost almost no Dart, and that was the design goal.** Routing the activity
  through the review gate is what made it an *ordinary capture*: a `ToolDef`, two ARB
  keys and a slice test. No drift table, no repository, no screen, no migration, no
  second push channel — the app's "a new tool is a published document, not a code
  change" property (P-ADR-004) held. Contrast MON-01's row deltas, which needed a
  mirror table with a pending-delta column and a hand-built screen precisely because
  they bypass review.

- **What was already built, and stayed untouched.** The brief asked for a MON-01
  mobile leg "preloading the action plan while the field team provides status
  updates". That exists end to end and shipped in phase 16/17 plus mobile Phase 9:
  `tracker_rows` on the inbox stream, `mon01_row_update` deltas applied and
  auto-approved under a scope check, and `lib/features/tracker/` on the handset. It
  preloads *tracker rows* rather than plan rows, which is the right shape — the
  tracker is the working surface, the plan is its source. Nothing here disturbs it.

- **Open items.** The eHA question in `monitoring-component-explained.md` — is MOB-08
  the intended "Monitoring Plan" source? — is now load-bearing and worth re-raising.
  And a correction to a field-captured activity currently appends a second row rather
  than replacing the first: `_apply_supersede` gives a corrected capture a new
  `client_uuid` and a new submission, so the superseded one never materializes. If
  eHA wants replacement, that is a follow-up keyed on `provenance.client_uuid`
  chains, not something to build on a guess.

- **Known edge case, at parity.** A worker who maps a community and adds an activity
  in the same offline visit sends both together; the activity is accepted with a
  deferred anchor (W-SYS-026). `backfill_deferred_communities` sets the anchor but
  does not re-run materialization, so approving the activity *before* the community
  loses it. Scoped reviewers are protected by accident — `list_queue` filters on
  `community__state_id`, which excludes NULL anchors — but a superuser can approve
  early. Every existing mobilization materializer has the same exposure, so this
  ships at parity rather than as a new hole. Making the back-fill re-trigger
  materialization would fix the whole class and is worth its own phase.

- **The trackers now follow their plans (2026-09-22, discovered work).** Reported
  from the field: REP-05's "Action plan" picker on the handset was empty for a
  community whose plan existed. The picker lists MON-01 rows (and "Transition
  roadmap" lists MON-03 rows), and the W-MON-01-040 / W-MON-03-010 syncs were
  buttons. So a field activity approved onto a FINAL plan stopped one click short of
  every handset, and a plan finalized before anyone pressed Create reached none of
  them. Authorship was never the filter: the inbox sends every in-scope row. Now
  `save_plan` (whenever it leaves an Action Plan or Transition Road Map FINAL) and
  `_append_field_activity` (onto a FINAL one) publish `plan.approved` with the plan's
  `kind`. Monitoring subscribes and runs that tracker's `follow_approved_plan`, the
  same create-or-merge the buttons do, inside a savepoint so a failure cannot poison
  the approval. That call skips `MANAGE_MONITORING` because the approval was the
  authorized act, and the reviewer who approves a field activity does not hold that
  permission. It still reads the plan under the approver's scope. Drafts still reach
  nothing: approved only, per architecture §7.5. Instances that predate this need a
  one-off `python manage.py sync_plan_trackers` (idempotent, `--dry-run` first).
