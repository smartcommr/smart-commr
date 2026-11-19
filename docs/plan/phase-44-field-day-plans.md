# Phase 44 — The team files its own DIP days from the handset; the planner keeps the header

## Status: ☐ in progress (backend + web done, tests green; mobile in the Flutter repo, its phase 23)

## Goal
Asked for (2026-09-16): *"the mobile needs a tool for field users to provide their
daily implementation plan."* Until now MOB-13 was web-owned end to end and the handset
saw only the approved schedule. The field team is the party that knows where it will be
on each campaign day and what it needs to get there; the supervisor is the party that
knows the round, the ward and the team code, and signs the plan off. So the split
follows the knowledge: the **header stays on the web**, the **days can come from the
field**, and each day goes through the ordinary review queue before it is part of the
plan. Decisions taken with Salim before building: days only (not the header); the
generic review queue (not the planner's sign-offs, which stay for the plan as a whole);
both repos in one go.

## Requirement IDs
W-MOB13-050 (new), M-MOB13-020 (new), FR-M-017 (new); unchanged W-MOB13-010..040,
M-REP-004 (the tally/non-compliance gate now unlocks against a team-filed day).

## Depends on
6 (sync inbox + cursors), 10 (rendering contract), 12 (DIP planner), 17 (review queue
display resolvers).

## Tasks
- [x] `DIPDayPlan.source_submission_id` (unique, nullable) — migration `0016`; `from_field` property; `_day` serializer carries `source` + `source_submission_id`
- [x] `mob13_day_plan` v1 published: schema half in `seed_form_schemas`, render block `MOB13_DAY_RENDER`; field ids are the `DIPDayPlan` column names so the materializer copies, not maps; `dip` added to `REFERENCE_ENTITIES` (`widget_matrix.json` regenerated); golden `documents/mob13_day_plan.v1.json` written (corpus 23 → 24)
- [x] `mobilization.services`: `check_day_plan` (heads only when scattered), `resolve_day_plan_anchors` (project from the header), `ingest_day_plan` (refuses unknown header / out-of-scope header / taken date at push), `materialize_day_plan` (idempotent, bumps the plan's `updated_at`), `dip_labels` display resolver; all registered from `ready()`
- [x] `DIPService.save_days` replaces only web-authored rows and drops posted-back field days, so the planner cannot overwrite an approved capture
- [x] `DIPService.plans_inbox_payload` + `dip_plans` inbox key in `syncapi.pull_inbox`, co-cursored, declared in `SyncInboxStreamSerializer`
- [x] Web planner: "From the field" badge in the day rail, field days read-only with a note, no delete affordance on them
- [x] Docs: SRD-W W-MOB13-050, SRD-M M-MOB13-020, FRD-M FR-M-017, sync contract §7.15 (+ §3.3, §5), rendering contract §5/§9, corpus README
- [x] `make openapi` regenerated
- [ ] Mobile (Flutter repo, BUILD_PLAN phase 23): MOB-13 tile (project-scoped, not DIP-gated), `DipPlans` mirror table (schema v9) fed by `dip_plans`, `dip` reference picker + label, seed/corpus re-vendored, tests
- [ ] `fake_device` gains `mob13_day_plan` (needs `--dip`); `seed_demo_monitoring` files one field day — *discovered work, not done here*

## Acceptance
- [x] pytest: materializer copies every column, flattens heads, is idempotent, bumps `updated_at`; unknown header logged not filed (`test_dip_field_days.py`)
- [x] pytest: planner replace-all keeps field days and ignores them when posted back (`test_planner_replace_all_keeps_field_captured_days`)
- [x] pytest: ingest refuses unknown header, out-of-scope header, and the same capturer filing a date twice — while two teammates and the planner share a date (`test_one_date_carries_a_day_per_field_user_but_not_two_from_one_user`)
- [x] pytest: `dip_plans` carries every status, no content, geo-scoped, moves on the cursor when a field day lands (`test_header_stream_*`)
- [x] pytest: full path pull header → push → approve → day on the plan → `dip_schedule` after plan approval; refusals inside the batch with codes; replay byte-identical (`syncapi/tests/test_day_plan_sync.py`)
- [x] `make test`, `make lint`, `make lint-imports` green; FE typecheck clean
- [ ] Manual: on a handset, pick a draft header, file a day, approve it on the web, see it read-only in the planner, approve the plan, see the tally tile appear

## Notes / decisions log
- **Days only, header on the web.** The alternative — the whole DIP authored on mobile — would have moved the round, ward and team code (a supervisor's facts) and the sign-off flow onto the handset, and duplicated the planner. Chosen by Salim.
- **Generic review queue, then the planner's own approve.** Two gates, deliberately: a supervisor approves each *day* as a record, then submits and approves the *plan* with sign-offs. The plan still cannot be submitted without days, so a team's approved days are what make a field-planned round approvable. Chosen by Salim over routing the day into the planner's sign-off flow.
- **`dip_plans` is a new inbox key, not unapproved items in `dip_schedule`.** §7.11's argument: shipped handsets flatten `dip_schedule` into My Schedule with no status check. A header stream carries no plan content, which is what "unapproved plans never leave the web" was protecting.
- **The day-save input serializer had to carry the field marker (found on the dev instance, 2026-09-17).** `DIPDaySerializer` whitelists fields, so `source_submission_id` was stripped before `save_days` ran; the guard below never fired and the first planner save re-created the team's day as a web copy — the handset then showed two "fadisonka" days. The service test had passed because it bypassed the endpoint. Fixed in the serializer, with an `APIClient` test through `PUT /dip/{id}/days` beside the service one.
- **Field days survive the planner's replace-all.** `save_days` was `dip.days.all().delete()`; the FE posts back the days it was shown. Without the guard, saving a web day would have re-created the field day as a web copy and the next approval replay would have made a second row. Now only `source_submission_id IS NULL` rows are replaced and posted-back field entries are dropped.
- **A date carries one day per field user (Salim, mid-build).** The first cut refused any second day on a date; that was the paper form's shape (one team, one row per day) and wrong for how the tool is used — under one header each team member files their own day plans. The guard is now per capturer (`created_by` + `source_submission_id`), the planner's own day on a date blocks nobody, and every field day carries `captured_by` so the planner (and the schedule payload) says whose it is. Still refused at push, not at approval: a materializer cannot refuse and approved work is never dropped.
- **Owner shown on the handset (2026-09-17).** My Schedule's card and the REP-06/07 day picker now name the field user who filed a day, read from `captured_by` in the cached payload; planner-authored days stay plain. Filtering a worker to their own days was offered and not asked for.
- **Deletions do not propagate.** Neither `dip_plans` nor `dip_schedule` sends tombstones (pre-existing for the schedule). A day pushed against a deleted header is refused with `DIP_NOT_FOUND`, which is the device's signal to pull.
- **Uncommitted phase 42/43 work** was in the tree when this started; nothing here touches those files except `00-overview.md` (one row appended).
