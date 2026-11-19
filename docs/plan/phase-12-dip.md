# Phase 12 — DIP Planner (MOB-13)

## Status: ☑ done

## Goal
The micro-planning planner with its approval flow, plus the read-only mobile schedule feed. The tally sheet is explicitly a Monitoring-component seam, not built now.

## Requirement IDs
W-MOB13-010..040.

## Depends on
Phases 4, 6 (inbox stream), 10 (grid).

## Tasks
- [x] Models: `DIPlan` (project FK, round header: IPD/SIPD/Mop-up + year, state/LGA/ward, team code, settlement head; status draft/submitted/approved; sign-offs as JSONB user+role+ts + relational submitted_by/at, approved_at), `DIPDayPlan` (date, settlement fields, transport enum, risk flags, landmarks, important_places JSONB, counts), `DIPPlaceListing` (dip+day FK, place-type flags, market enum, timing, target) — in `mobilization` (migration 0007)
- [x] Submit/approve endpoints — sign-offs recorded as audited actions (`AuditVerb.REVIEW` + role in metadata), never images (W-MOB13-020); per-day validation
- [x] Catchment map image upload via media_svc (soft `catchment_map_media_id` UUID, resolved to a signed URL on read)
- [x] Approved DIP schedule delivered through the sync **inbox** stream, scoped to the device-user's geo/project (W-MOB13-030, M-MOB13 "My Schedule")
- [x] Tally-sheet seam: documented on `DIPDayPlan` docstring — Monitoring's daily tally record will FK back to the plan-target day row (W-MOB13-040); models NOT built now
- [x] FE: `/projects/:id/dip` list + `/projects/:id/dip/:dipId` planner — left rail day list · main day form · place-listing grid tab (RepeatableGrid) · map upload · submit/approve bar (W-MOB13-010)
- [x] `make openapi` regenerated

## Acceptance
- [x] pytest: state machine draft → submitted → approved; sign-offs audited; illegal transitions rejected (`test_dip.py::test_full_flow_*`, `test_illegal_transitions_rejected`, `test_signoff_recorded_as_audited_action`)
- [x] pytest: per-day validation (date required, counts ≥ 0) (`test_save_days_requires_date`, `test_save_days_persists_and_counts_nonnegative`)
- [x] pytest: inbox stream delivers approved schedule delta to the right device (geo-scoped); unapproved plans never delivered (`test_dip.py::test_inbox_*`, `test_pull_streams.py::test_inbox_delivers_approved_dip_schedule_and_advances_cursor`)
- [ ] Manual: plan 4 days incl. place listing, upload a map, submit, approve with two sign-offs; `fake_device` pulls the schedule — *automated equivalents pass; live browser + fake_device walkthrough still recommended before demo*

## Notes / decisions log
- **Placement: inside `mobilization`, not a new module.** `config/urls.py` already reserved `dip` under the mobilization include, and DIP is functionally a web-owned plan tool. Crucially, inbox delivery is `syncapi` (higher layer) reading *down* into `mobilization.services.DIPService.inbox_payload` — mirroring the existing `pull_reference` → `WeightSetService.reference_payload()` injection — so mobilization never imports syncapi. No layer/config edits, no scaffolding duplication.
- **No inbox table.** The `/sync/inbox` stream composes on read; it already had a reserved `dip_schedule: []` slot. `pull_inbox` now calls `DIPService.inbox_payload` and the `next_cursor` merges the high-water `(updated_at, id)` across both co-cursored streams (outcomes + DIP) via a new `_merged_cursor` helper, so neither stream replays nor stalls.
- **Scoping.** Devices are bound to a single user (no Team model exists). "The right team's device" = the device-user's geo/project scope: `inbox_payload` filters approved DIPs through `identity.scope_queryset` on the DIP's own state/LGA/ward/project. Only `status == approved` DIPs are ever emitted (unapproved never leave the web).
- **Permissions.** Reused `EDIT_COMMUNITY_MAPPING` (create/edit/submit) and `REVIEW_SUBMISSIONS` (approve/sign-off) — no new catalogue entries or role-seed changes.
- **Sign-off model.** `approve(role)` appends `{role, user, user_name, at}` to `DIPlan.sign_offs` and records an `AuditVerb.REVIEW` audit event with the role in metadata. First sign-off on a submitted DIP flips it to approved; subsequent calls (other roles) append further sign-offs while staying approved — this is how "approve with two sign-offs" is satisfied.
- **Day/place persistence** uses idempotent replace-all (`PUT /dip/{id}/days`, `/places`), matching the plan-grid autosave family; only draft DIPs are editable. Place rows carry a soft `day` reference resolved to the DIP's own day rows.
- **Exports deferred.** The Phase-12 task list does not include DIP exports (unlike Phase 10/11 plans); left as a later addition rather than scope creep.
- **Distance/time split (requested 2026-07-26, after phase 18).** The day form's single "Distance & travel time" input became two fields — `distance_from_meeting_point` and `estimated_travel_time` — so each is separately readable and reportable. Migration `0008` moves existing free text **verbatim** into the distance field rather than guessing a separator ("3 km, walking" must not become a travel time of "walking"); a planner re-splits those rows by editing the day. The Excel export deliberately keeps the **one verbatim sheet row** ("Distance from the take-off point and time required to reach the settlement") and re-joins the two values with " · ", so the official workbook still mirrors the paper form — say so if eHA would rather see two rows. The `dip_schedule` inbox payload changes shape with it (sync contract §7.5); no device build reads the old key yet.
- **Dead "Days" column fixed (found clicking through the planner, 2026-07-26).** The DIP list rendered `d.days?.length ?? "—"`, but the summary serializer only ships day rows on the *detail* read — so the column showed "—" for every DIP, forever, including ones with days. `list_dips` now annotates `Count("days")` and the summary carries `day_count` (no N+1, no day rows on the list payload).
- Tests: full suite 340 passing; `make lint`, `make lint-imports` (12 contracts) green; FE `typecheck` + `build` clean.
