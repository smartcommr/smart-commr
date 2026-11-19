# Phase 26 — Project geographic scope & user↔project assignment

## Status: ☑ complete

## Goal
Close two holes that the requirements documents had already promised and nothing
had built. A project now declares the **states it covers**, and every community
mapped into it must sit in one of them. A user is **assigned to projects**, and a
mobile session cannot exist without at least one — the handset receives only its
assigned projects, and a record pushed against any other is rejected.

## Requirement IDs
W-SYS-020 (amended), **W-SYS-023**, **W-SYS-024**, **W-SYS-025**, **W-SYS-026**,
W-SYS-022 (amended), FR-W-020 (amended), **FR-W-023** · M-SYS-010 (amended),
**M-SYS-007**, FR-M-001/003 (amended) · sync contract §7.8.

## Depends on
Phases 1 (identity), 2 (refdata), 4 (projects/communities), 6 (sync API) — all complete.

## Why this was a gap, not a new idea
The documents assumed the feature throughout and never specified it:

- `M-SYS-010` — "The worker selects an active project **(from assignment)**".
- `FR-M-001` step 4 — initial sync pulls "**assignment context**".
- `FR-M-003` — "Sheet lists **assigned projects**", precondition "≥ 2 active
  assignments in local reference data".
- `FR-W-020` step 2 — "**manager assigns team members with geo-scopes**", with the
  postcondition "✓ Project available in mobile assignment context (reference stream)".

None of it existed. `identity.GeoScopeAssignment.project_id` had been carried
since phase 1 with **no API surface at all** — `assign_geo_scope()` was called
from nowhere, had no `authorize()` gate and wrote no audit record, reachable only
from the Django admin or a shell. `ProjectService.list_projects` returned
`Project.objects.all()` to any authenticated caller. The reference stream had no
`project` kind and no assignment stream, so a device had no defined way to learn
what it was assigned to. `FR-W-020`'s postcondition was simply false.

## Tasks
- [x] `projects.ProjectState` through model (UUIDv7 pk + `created_by`, unique
      `(project, state)`, string-ref FK to `refdata.State` so no model import
      crosses the boundary); `Project.states` M2M
- [x] `ProjectService`: `state_ids()`, `_resolve_states()` via
      `refdata.services.states_by_ids` (new, dict-returning — `refdata.models` is
      forbidden to `projects`); create requires ≥1 state; update replaces the set
      and reports `communities_outside_scope`
- [x] `_serialize(project, *, detail=False)` — `state_count` on the list shape,
      `states` on detail only (the list dict is embedded per project by
      `reporting.services`)
- [x] `CommunityService.state_out_of_scope()` — blocks web create/update, **fails
      closed on an empty set**; `materialize_community` logs and flags instead of
      blocking (screenings precedent)
- [x] `identity.ProjectAssignment` (soft `project_id` UUID, unique per user) +
      `assigned_project_ids` / `has_project_assignment` / `assigned_projects`
- [x] `register_project_resolver` seam — `projects.apps.ready()` teaches identity
      to name a project, mirroring `refdata.register_reference_checker`
- [x] `UserService.list_project_assignments` / `set_project_assignments`
      (`MANAGE_USERS`-gated **and audited**); `project_ids` on create/update user;
      `GET/PUT /api/v1/identity/users/{id}/projects`
- [x] The W-SYS-025 gate in `AuthService.login` **and** `refresh`, keyed on
      `device_id`; `assigned_projects` on `/auth/token` and `/auth/me`
- [x] `_refuse_out_of_scope` in `WorkflowService.create_submission` — per-record
      rejection inside the existing savepoint
- [x] `projects` key on `GET /sync/reference` + its typed-slice declaration
- [x] Migrations: `projects.0006` (schema), `projects.0007` (backfill),
      `identity.0013`. **No assignment backfill** — the gate ships closed
- [x] `manage.py assign_projects` — bulk cutover tool
- [x] Web UI: required "States covered" picker on project create; the community
      state picker narrowed to the project's states; a Projects column, row action
      and dialog on the Users page, plus project selection at invite; new shared
      `CheckboxList` primitive
- [x] SRD-W, SRD-M, FRD-W, FRD-M, sync contract §7.8, deployment runbook
- [x] **Follow-up (2026-08-17): full project edit.** Creating a project was the only
      way to set any of its fields, so a typo in the name was permanent and the
      states were fixed for good. `EditProjectDialog` covers name, programme type,
      status, dates and states, reached from the Projects list row and the project
      Overview page; the Overview card now also *shows* the states, which govern
      capture and were invisible. See the decisions log below.
- [x] **Follow-up (2026-08-18): deferred community references (W-SYS-026).** A
      capture naming a community by the client_uuid the handset minted is now
      accepted with a null anchor and linked when the community is materialized,
      instead of being refused `UNKNOWN_REFERENCE`. Requirement written up in
      SRD-W §2.3, with W-SYS-022 amended to say the anchor may be deferred, and the
      device-facing half in sync contract §7.9 — including the `seq`-ordering
      precondition that documenting it uncovered.

## Decisions log

**A project's states are a new join table, not a field on Community.** The
geography was always recoverable from the communities already mapped, but only
after the fact — which is the opposite of a constraint. Declaring it up front is
what lets the rule be enforced at the moment of capture.

**Assignment is its own model, not `GeoScopeAssignment.project_id`.** The
existing column looks like it would do, and reusing it would have been wrong in
three specific ways. `scope_queryset` ORs its dimensions, so holding a state
scope *and* a project scope returns the union rather than the intersection; zero
rows means instance-wide, i.e. fail **open**; and scopes touching none of the
caller's dimensions leave the queryset unfiltered. A membership gate needs the
opposite of all three, and above all it needs "no rows" to mean "no access".
Overloading the geo model would have silently inverted that meaning for every web
query already relying on fail-open — including the ones we were asked to leave
alone.

**Superusers are not exempt from the handset gate.** The bypass in `authorize()`
answers "may this person do this thing". The gate answers "which project does this
capture belong to", and privilege is not an answer to it. A superuser on a handset
with no assignment can file no valid record, so the refusal is honest. Their web
sign-in is untouched.

**Push time is the enforcement point for scope.** The same refusal at review
reaches somebody who cannot act on it; at materialization it is approved work that
has to be unpicked. So both scope checks run on ingest, where the worker still has
the handset — and approval itself is never blocked, following the screenings
precedent already recorded in `materialize_community`.

**The empty state set fails closed.** Every production route guarantees at least
one state — creation validates it, and 0007 gave every legacy project a set — so
an empty one means something built a project by a path that skipped the rule.
Reading that as "covers everywhere" would turn the loudest case into the one with
no constraint at all. The cost is that `ProjectFactory()` alone can no longer map
a community through the service; `projects.tests.factories.cover_states` is the
one-line fix, and it makes the tests state the invariant.

**Four calls confirmed with the product owner on 2026-08-17:**

| Question | Decision |
|---|---|
| Backfill existing users | **None.** The gate ships closed; every mobile user must be assigned before they can sign in again. |
| Does assignment gate the web? | **Mobile only.** Web login and the web project list are unchanged. |
| Legacy projects' states | Derived from their mapped communities; a project with none gets every active state, for an admin to trim. |
| Narrowing states later | **Allowed.** Existing communities stand; only new mapping is constrained, and the count of stranded ones is reported and audited. |

### Discovered work from the edit follow-up (2026-08-17)

Three things surfaced while building the edit dialog, none of them in its scope, all
recorded here rather than fixed silently.

**Dates were never collectable.** `W-SYS-020` has listed start/end dates since v1.0
and `update_project` has always accepted them, but no form ever offered them — so
the Overview card had two fields nothing on earth could fill. Both dialogs now share
one `ProjectFormFields`, which is the answer to how they drifted apart in the first
place: a field and its requirement were not held in the same place. A blank
`<input type="date">` yields `""`, which DRF's DateField rejects, so the payload
maps empty to `null`.

**Prefilling from the query object silently ate edits.** The first version reset the
form inside an effect that depended on the query data. TanStack Query returns a
fresh object on every refetch — window focus, invalidation, remount — and each new
reference re-ran the reset, reverting whatever the user had typed. It surfaced as an
e2e failure that looked like a missing validation message, and is now keyed on the
project id instead.

**`CheckboxList` claimed a loading list was an empty one.** With the states request
still in flight it rendered "No states in the reference data yet", which would send
an administrator to Reference Data to fix a non-problem. This instance has been bitten
by that exact hazard before — the fix is recorded in `e2e/10-geo-cascade-fixture` —
so the component now takes `loading` and shows skeletons.

**Flow 3 was a coin toss, and it was not the code's fault.** `03-stakeholders-and-matrix`
added a stakeholder on every run and never removed it, while `QuadrantCell` draws at
most 8 chips before "+N more". Once Key Players passed eight, whether the newest chip
was drawn depended on where its random 5-digit suffix sorted. Nineteen leftovers had
accumulated in the dev fixture; they were cleared, the spec now asserts the
**quadrant's count** (which tests the server-side derivation more directly and is
immune to the cap), and it deletes what it creates. Verified with `--repeat-each=4`,
leaving no residue.

### Deferred community references (2026-08-18, W-SYS-026)

A field report on 2026-08-17 cost a completed needs assessment. The sequence was
the most ordinary one in the workbook: map a community, then assess it in the same
visit with no signal. Both records queue, both push together, the MOB-04 is
accepted — and the MOB-09 naming it is refused `UNKNOWN_REFERENCE`, because
`community_id` is a foreign key and the only name the handset has for that
community is the `client_uuid` it minted. Retrying could not help. Nor could the
worker, who had nothing to edit.

The root cause is a timing fact, not a bug in either half: `materialize_community`
runs on **approval**, so between capture and review the client_uuid is the only
identifier for that community anywhere. The reference genuinely cannot be resolved
at ingest, because there is nothing yet to resolve to.

So it is deferred rather than refused — accepted with a null anchor, the client_uuid
untouched in the payload, and filled in the moment the community exists. Three
boundaries on that, each deliberate:

- **A reference to nothing is still refused.** Only a client_uuid this instance
  actually holds a MOB-04 for is deferred. Nulling an unknown one would file a
  record against nothing and report success — worse than the refusal it replaces,
  because nobody would ever find out.
- **The back-fill never moves an anchor that is already set.** That anchor is
  somebody else's answer, and overwriting it would silently refile approved work.
- **The back-fill cannot block an approval.** A record left unanchored is visible
  and fixable; an approval that will not go through is neither.

**The seam crosses a layer boundary in both directions, and that is what the first
implementation got wrong.** It imported `projects.models` from `workflow` and
`workflow.services` from `projects`, breaking three import-linter contracts — so it
could not have merged, and its commit message reported passing tests without
mentioning that gate. Both directions now use mechanisms that already existed for
exactly this:

- downward reads go through `projects.services` (`CommunityService.exists`,
  `CommunityService.id_for_source_submission`), because a module's `services.py` is
  its public interface and its models are private (W-BE-001);
- the upward notification goes through `common.events`: `projects` publishes
  `community.materialized`, `WorkflowConfig.ready()` subscribes. Same idiom
  `integration` uses for `submission.approved`, and it makes the "never blocks an
  approval" rule structural rather than defensive — `publish()` is documented never
  to raise, so a failing subscriber is logged and skipped exactly as a dead webhook
  endpoint is.

The tests were rewritten to reach the back-fill by materializing a community and
letting the event fire, rather than calling the two halves directly — which is the
thing the layering forbids, and which no assertion would otherwise have caught. One
test asserts the subscription is registered, because that wiring is invisible and
every other test passes without it.

No migration: the pending reference was already in the payload the device sent.
Verified on the production instance inside a rolled-back transaction — the full
sequence, ingest through approval, plus the dangling-reference case.

**Written up for the handset team** in `docs/sync-contract-v1.md` §7.9, and writing
it up found something the implementation had not surfaced: **the MOB-04 must carry the
lower `seq`.** `push_batch` processes a batch in `seq` order and deferral works by
finding the MOB-04 the client_uuid belongs to — so an assessment processed first finds
nothing on record, the reference is read as dangling, and it is rejected. The exact
failure the feature exists to prevent, reintroduced by ordering alone. Measured both
ways before documenting it, and now pinned by
`syncapi/tests/test_deferred_community_order.py` (both orders). §2 has always asked for
that ordering; this is the case where ignoring it costs a record, so §7.9 states it as
mandatory.

§7.9 also records how a device learns a community's server id, because the batch
response does not hand one back: `id_map` covers submissions, not communities, so the
bridge is client_uuid → submission `server_id` → the community whose
`source_submission_id` matches. Which surfaced a stale comment —
`CommunityService._serialize` describes `source_submission_id` as "the client_uuid of
the MOB-04 capture", while `materialize_community` stores the submission's **server
id**. Misleading rather than wrong in effect. Corrected on 2026-08-21, along with the
§7.9 note that had pointed at it — a comment and the contract describing the same field
two different ways is how the next person loses an afternoon.

### Phone fields take digits, and one of them was not a phone-plus-email (2026-08-21)

Asked to check the screening tool's mobile-number fields for letters. It has one,
`phone`, and it was enforced in two of the four places that could enforce it: the
web input accepted letters and only the serializer objected, and mob02 **v1** —
still a live ingest path for any handset that has not pulled the schema stream
since v2 — declared no pattern, with no cross-field validator behind it. Both
closed: digits-only at the input, and `check_screening` registered so the rule
holds whatever version captured the record. That one matters because `phone` is
the mobilizer dedupe key: a number with letters in it matches nothing and silently
creates a second mobilizer for the same person.

Two neighbours were flagged at the same time and both are now done, but only one
of them the way it was first framed.

**MON-04 attendee phone** was straightforward — `check_attendance` already
validated it server-side, so the input was the only place a letter went
unchallenged. Both capture forms now share `lib/phone.ts` rather than repeating
the strip-to-digits expression, with a test asserting the transcribed NG pattern
still matches `common/validators.py`.

**MOB-05 `contact` was specified as "phone + optional email"**, so digits-only
would have made the email unenterable. The instruction was to split it into two
fields — and checking the data first is what stopped that being a wasted
migration:

- `render_blocks` has always declared the field `type="phone", keyboard="phone"`,
  so the handset already shows a keypad;
- every value on the instance is a bare 11-digit number — 5 stakeholders and 8
  influencers, 13 of 13, none containing `@`;
- so the "optional email" described a capability no surface ever offered.

A split would have meant a new schema version, a rendering-contract change, a
model migration, a data migration, a sync-contract section and Flutter work, to
support a case that has never occurred — and would have moved the SRD *further*
from the renderer, not closer. So the clause was dropped instead and the field is
validated as what it is, on the web serializer and at sync ingest, with mob04's
influencer `contact` treated identically because it is the same field with the
same history.

The general lesson, since it has now happened twice in this phase: when a
requirement and an implementation disagree, the data says which one was ever
real. Both times it was cheaper to check than to build.

## Deployment note — this is a coordinated cutover, not a rolling upgrade
Because there is no assignment backfill, **every existing mobile user is locked
out the moment this deploys** until an admin assigns them. Assign before the
upgrade window, with `python manage.py assign_projects --project "…" --role
"Field Worker (CSO)" --dry-run` first. See `docs/deployment.md`.

## Acceptance
- [x] A project cannot be created without at least one state
- [x] A community outside its project's states is refused, and the refusal names
      the states that would be accepted
- [x] Narrowing a project's states succeeds under existing communities and reports
      how many now fall outside
- [x] A login with `device_id` and no assignment is refused `NO_PROJECT_ASSIGNED`
      and audited; the same account signs in on the web
- [x] A superuser is refused on a handset too
- [x] Withdrawing the last assignment ends the handset session at the next refresh
- [x] `/sync/reference` carries only the caller's assigned projects, with states
- [x] A pushed record naming an unassigned project is rejected while its batch
      siblings commit
- [x] A capture naming a community by an unmaterialized MOB-04's client_uuid is
      accepted with a null anchor, and linked when that community is approved
      (W-SYS-026)
- [x] A `community` value matching no submission on record is still refused
- [x] The back-fill leaves an already-set anchor alone, and never anchors the
      source MOB-04 to its own community
- [x] `workflow` subscribes to `community.materialized` rather than being called
      from `projects` — verified in the running production container
- [x] In a shared batch the MOB-04 must carry the lower `seq`; the reverse order is
      rejected, measured both ways and pinned by a test (contract §7.9)
- [x] Every mobile-number field on the screening tool, MON-04 attendance and
      MOB-05/MOB-04 `contact` accepts digits only, at the input and at ingest,
      whatever schema version captured the record
- [x] `make test`, `make lint`, `make lint-imports` pass
