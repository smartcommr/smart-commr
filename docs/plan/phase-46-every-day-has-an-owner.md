# Phase 46 — Every DIP day belongs to a field user

## Status: ☑ done (backend + web; mobile reads `assigned_to` in the Flutter repo, its phase 25 follow-up)

## Goal
Asked for (2026-09-19): *"when a day is added from the web it should always be added
against a user too."* The day before, My Schedule on the handset was narrowed to the
signed-in worker's own days (mobile phase 25), keyed on `captured_by` — which a planner-
authored day did not have. So a web day was the team's, shown to everyone, and there was
no way for a supervisor to plan *Amina's* Tuesday from the web. Now every day has one
owner: the planner picks a project member per day, a field day belongs to its filer.

## Requirement IDs
W-MOB13-070 (new); amends W-MOB13-050's `captured_by`; sync contract §7.17.

## Depends on
12 (DIP planner), 44 (field day plans, `_user_ref`), mobile phase 25 (the owner filter).

## Tasks
- [x] `DIPDayPlan.assigned_to` (FK user, SET_NULL) + `owner` property (`assigned_to`, else a field day's capturer); migration `0018` backfills field days from `created_by`, leaves legacy web days null
- [x] `identity.services.project_members(project_id)` — active, unarchived members as dicts (identity owns `ProjectAssignment`; W-BE-001)
- [x] `_validate_days(days, dip)`: `assigned_to` required, must be a project member, one person one date; `_create_day` stores it; `materialize_day_plan` sets the filer; `submit` refuses a plan with an unowned day
- [x] `DIPService.assignees` + `GET /dip/{id}/assignees`; `UserRefField` so the planner can post `{id, name}` back as read
- [x] `_day` emits `assigned_to` on every day and `captured_by` as its alias; `days__assigned_to` prefetched on the inbox (query-count test held)
- [x] Web: "Assigned to" select per day (required hint, project members), owner badge on the rail, "Unassigned" warning on an editable legacy day
- [x] Tests: `test_dip_field_days.py` (+4), every `save_days` fixture in six modules now assigns the planner to the project and names them on the day; `seed_demo` days are the admin's
- [x] Docs: W-MOB13-070, contract §7.17 (+ §7.15 note), `make openapi`
- [ ] Mobile: `DipDayView.capturedByIdOf` prefers `assigned_to` (Flutter repo)

## Notes / decisions log
* **Why `captured_by` mirrors `assigned_to` instead of staying field-only.** The handset
  build already in the field filters on `captured_by`; a web day that kept `null` there
  would be shown to the whole team, which is the exact behaviour this phase removes.
* **Who may be assigned: project members, not geo scope.** The picker and the validator
  read the same list (`project_members`), so what is offered is what is accepted. Geo
  scope is a *view* restriction on the header; membership is what a handset session
  needs at all (W-SYS-025), so it is the right notion of "on this team".
* **`DIP_DAY_DATE_TAKEN` is unchanged.** It still guards a field user filing the same
  date twice *from the field*. A planner-assigned day on that date does not block a
  field filing; the two would sit side by side for the supervisor to reconcile. Tightening
  it would need the handset's message rewritten too, so it is left for a later ask.
* **Legacy rows.** Web days saved before this rule keep a null owner. A draft cannot be
  submitted with one; an already-approved plan keeps them, and the handset treats an
  ownerless day as the team's, so nothing that was visible disappears.
