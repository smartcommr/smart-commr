SMART CoMM-R
Functional Requirements Document — Mobile Application
Use-case level behaviour specifications · Flutter, offline-first
Document:  FRD-M (Mobile) v1.0
Version:  1.1 — Mobilization + Monitoring components (Reporting to be integrated on receipt of its workbook)
Date:  21 July 2026
Prepared by:  Autopsies Forensic Consult Ltd — Engineering
Prepared for:  eHealth Africa / SMART CoMM-R programme
Governing architecture:  SMART CoMM-R — Holistic Software Architecture Document v1.0 (this SRD implements it)
Source of record:  SmartCommr_Mobilization_Component.xlsx (20 sheets) + smart_comm_r_Monitoring_Component.xlsx (5 sheets) — DESIGN CHOICE/DECISIONS columns + reviewer comments
Derives from:  SRD-M v1.0 (requirements & field contracts) · Holistic SAD v1.0 (architecture)
Consumed by:  Implementation planning (Claude Code) — each use case decomposes into tasks

Table of Contents


Right-click and choose “Update Field” in Microsoft Word to populate page numbers.

1. Introduction
This FRD decomposes SRD-M into use-case level behaviour. Every flow below assumes the architecture's ground rules without restating them: the UI never touches the network; every write lands in encrypted SQLite first; sync is a background concern (SAD §6.3, §7.1). IDs FR-M-nnn trace to SRD-M requirements. Offline is the default state in every flow — connectivity appears only where a flow is explicitly about sync.

2. First Run, Authentication & Session
FR-M-001 — First run & device provisioning (online, one-time)
Actor(s)
Field Worker / Supervisor
Trigger
App opened after fresh install
Preconditions
Internet available; account provisioned on the instance
Traces to
M-SYS-001, M-SYS-004
Main flow
1. App shows server setup (preset per distribution; QR/manual entry for self-hosted instances).
2. User logs in with credentials; server authenticates and registers device_id (device binding).
3. User sets an app PIN and optionally enrolls biometric (keystore-backed).
4. Initial sync runs with progress: reference stream (option lists, geo hierarchy, scoring weights, and the **assigned projects** with the states each covers — sync contract §7.8), schema stream (form definitions).
5. Home renders with the project context chip; app is now fully offline-capable.
Alternate / exception — No connectivity on first run
– Blocking explainer: 'First sign-in needs internet — do this at your office before going to the field.' Retry button; no bypass (nothing local exists to work with).
Alternate / exception — Account has no project assigned
– Server refuses the login with `NO_PROJECT_ASSIGNED` (M-SYS-007). Show the server's message — it names the remedy, asking a supervisor — with a retry button. No bypass and nothing cached: a device refused here has never held data. Do not present it as a bad password or a locked account; neither is true.
Alternate / exception — Initial sync interrupted
– Resume from per-stream cursors on next connectivity; Home unlocks only when both streams complete once (partial reference data must never ship to the field).
Postconditions
✓ Device bound; tokens in keystore; reference + schemas cached; audit device.bound server-side.
FR-M-002 — Daily unlock (offline)
Actor(s)
Any bound user
Trigger
App opened / resumed after idle lock
Preconditions
Completed FR-M-001 on this device
Traces to
M-SYS-002, M-SYS-004; AC-M-SYS-004-A
Main flow
1. Lock screen requests PIN or biometric; verification is entirely local (keystore).
2. On success, Home renders from local data — zero network dependency; expired tokens do not block.
3. SyncBloc opportunistically refreshes tokens and pulls deltas if connectivity exists (silent).
Alternate / exception — PIN forgotten
– Recovery requires online re-authentication with account credentials; local data preserved (keyed to device, not PIN).
Alternate / exception — Account revoked (discovered at reconnect)
– Refresh fails → online re-auth prompt at next sync attempt; local capture continues meanwhile; queued submissions held per M-SYS-006.
Alternate / exception — Project assignment withdrawn while in the field
– The same path, and deliberately so: refresh is refused with `NO_PROJECT_ASSIGNED` (M-SYS-007), so the worker is prompted to re-authenticate online rather than being cut off mid-task. Local capture continues; queued submissions are preserved encrypted and sync once an assignment is restored.
Postconditions
✓ Session active; app-lock timer armed (default 5 min idle).
FR-M-003 — Switch project context
Actor(s)
User with multiple assignments
Trigger
Tap project chip on Home
Preconditions
≥ 2 active assignments in local reference data (the `projects` table, filled from the reference stream's `projects` key — sync contract §7.8)
Traces to
M-SYS-010, W-SYS-024
Main flow
1. Sheet lists assigned projects; user selects one.
2. All community pickers, lists, and My Work feeds re-scope to the selected project.
3. Geo pickers under MOB-04 offer only the states the active project covers (W-SYS-023).
Alternate / exception — Exactly one assignment
– The chip renders but does not open a sheet; there is nothing to switch to. One assignment is the guaranteed minimum, since a session cannot exist without one (M-SYS-007).
Alternate / exception — The assigned set changed on the last sync
– If the active project is no longer in it, fall back to the first assigned project and say so. Queued captures keep the project they were stamped with; the server rejects any whose project is no longer assigned, per record, with the reason shown in My Work.
Postconditions
✓ Context persisted; captures stamp the active project.

3. Capture Functions
FR-M-010 — Sectioned capture (shared behaviour: MOB-04 Community Mapping, MOB-09 Needs Assessment)
Actor(s)
Field Worker
Trigger
Capture grid → tool tile
Preconditions
Reference data cached; (MOB-09) community exists locally
Traces to
M-UI-003, M-MOB04-*, M-MOB09-*
Main flow
1. Section list screen shows the tool's sections with completion ticks and pictograms.
2. User opens a section: full-screen form; fields per the SRD contract; enum pickers read local ref tables; save-on-back.
3. Repeatable groups (structures, influencers, resources) use the add-card pattern: card list, tap to edit, swipe/delete with confirm.
4. Required-field summary: the section list shows per-section 'n missing' chips; Submit enables only when all required fields pass.
5. GeoPoint field (MOB-04): auto-fix begins on section open; live accuracy readout; Accept enabled at ≤ 50 m; 'Use anyway' allowed below threshold with a degraded flag stored.
6. Submit: full local validation; submission → outbox (state queued); confirmation with sync-status chip; user returns to the tool grid.
Alternate / exception — App killed mid-capture
– Draft persists (autosave per field change, M-SYS-021); tool tile shows 'Draft' badge; reopening resumes at the section list.
Alternate / exception — Duplicate community (MOB-04)
– On settlement+ward match with local/known data: warning sheet with the existing record summary; Continue anyway (flagged) or Open existing.
Alternate / exception — GPS unavailable
– Field marked 'No fix'; capture proceeds; flag stored; never blocks (SAD §9.5).
Data & validation rules
• Validation mirrors the server exactly (shared contract); enum values must exist in local ref cache; integers non-negative where specified
Postconditions
✓ Submission in outbox with client_uuid (UUIDv7), device seq, captured_at, geo; visible in My Work → Pending.
FR-M-011 — Wizard capture (shared behaviour: MOB-02 Screening [supervisor], MOB-10 Prioritization)
Actor(s)
Supervisor / Field Worker
Trigger
Tool tile
Preconditions
(MOB-10) source needs assessment exists locally
Traces to
M-UI-002, M-MOB02-*, M-MOB10-*
Main flow
1. WizardShell: linear steps with progress dots; one concern per step; per-step validation gates Next; Back never loses data.
2. MOB-02: 9 steps (sections A–I); checkbox sections as large toggle tiles.
3. MOB-10: step 0 selects the source assessment; then one need per step with three large controls (impact / actionable / resources).
4. Review step: grouped summary; tap any item to jump-edit; Submit → outbox.
5. MOB-10 result: ranked list computed on-device by the shared rule; badges; Submit stores the prioritized list referencing the assessment (client_uuid link).
Alternate / exception — Wizard abandoned
– Draft persists; resumable from the tool tile with 'Continue (step 4 of 9)'.
Alternate / exception — Source assessment not yet synced (MOB-10)
– Allowed: link via client_uuid; server remaps to server_id on ingest (M-DATA-004).
Postconditions
✓ Submission queued; MOB-10 rank scores stored with the weight-set/rule version used.
FR-M-012 — Stakeholder capture with live quadrant (MOB-05)
Actor(s)
Field Worker
Trigger
Capture grid → Stakeholders (or community detail → Add stakeholder)
Preconditions
Community exists locally (approved or own capture)
Traces to
M-MOB05-*
Main flow
1. Community picker (project-scoped) → person fields per contract.
2. Two segmented controls: Influence High/Low, Interest High/Low; the derived quadrant card renders immediately with its label and colour.
3. Reason prompt adapts to the quadrant (why key / why influential / why interested / observations).
4. Engagement strategy: multi-select tiles; Others opens a text companion.
5. Submit → outbox; stakeholder appears in the community's local stakeholder list with a Pending chip.
Data & validation rules
• Quadrant derivation identical to server (Key Players / Keep Satisfied / Keep Informed / Monitor); classification booleans (primary/secondary/key) all required
Postconditions
✓ Queued; list reflects it instantly (optimistic, local-first by construction).
FR-M-013 — Needs scoring & priority override (MOB-09 §H)
Actor(s)
Field Worker
Trigger
Sections A–G complete; user opens section H
Preconditions
Scoring weights cached (versioned)
Traces to
M-MOB09-020/030; AC-M-MOB09-A
Main flow
1. ScoringService computes sector deficit scores locally from A–G answers using the cached weight-set.
2. Screen shows ranked sectors with score bars; top sector pre-selected as Priority 1.
3. User captures identified-needs text per sector.
4. If the user reorders priorities, a justification text becomes required before Submit.
Alternate / exception — A–G edited after H computed
– Scores recompute on re-entry to H; if the top sector changed and the user had overridden, the justification is flagged for re-confirmation.
Data & validation rules
• Weight-set version stored on the submission; computation must match backend golden fixtures byte-for-byte (AC-M-MOB09-A)
Postconditions
✓ Assessment queued with sector_scores, suggested_ranking, final_ranking, override_justification.
FR-M-015 — Add an activity to a community's Action Plan (MOB-08)
Actor(s)
Field Worker
Trigger
Tool tiles → Add Planned Activity
Preconditions
Active project; community mapped locally
Traces to
M-MOB08-010/020/030, W-MOB08-040, W-MON-01-040
Main flow
1. Worker picks the community, names the activity, and fills whatever else they know — objective, responsible team, timeline, status. Only the community and the activity are required; the plan grid on web carries the rest and a manager can complete it there.
2. Save → the record goes to the outbox as an ordinary capture and syncs on the next connection, with no second push channel.
3. A supervisor reviews it in their queue. On approval the server appends it to the community's Action Plan, keeping the plan's publication status untouched.
4. A manager runs 'Sync from action plan' on the MON-01 tracker, and the activity becomes a tracker row the field team can report status against.
Alternate / exception — Rejected by the supervisor
– The outcome arrives on the inbox stream and the record surfaces as needs-attention with the supervisor's reason, like any other rejected capture.
Alternate / exception — Community mapped in the same offline visit
– The activity names a community that does not exist server-side yet; it is accepted with a deferred anchor and linked when the MOB-04 is approved (W-SYS-026).
Alternate / exception — Community's plan was never finalized
– The activity lands in a DRAFT plan and does not reach MON-01 until a manager finalizes it. This is the review gate, not a fault.
Postconditions
✓ Activity in the community's Action Plan with its capture provenance; eligible for the tracker on the next sync.

FR-M-014 — Problem tree build & display (MOB-11) feeding analysis (MOB-12)
Actor(s)
Field Worker
Trigger
Tool tiles
Preconditions
Community exists locally
Traces to
M-MOB11-*, M-MOB12-*
Main flow
1. MOB-11 guided build: core problem (suggests top prioritized need), add causes (+1 sub-level), add effects (+1 sub-level).
2. Display: vertical tree visual — effects canopy, trunk card, roots below; scrollable.
3. MOB-12 rows: root-causes field offers auto-fill chips from the community's local problem-tree causes; category/priority segmented controls; timeline date picker.
Postconditions
✓ Both queued independently; MOB-12 rows reference tree causes by text (not FK) per the workbook's semantics.

4. Sync & Work-Status Functions
FR-M-020 — Background sync cycle
Actor(s)
System (SyncBloc)
Trigger
Connectivity gained · schedule tick · app foreground · manual pull-to-sync
Preconditions
Device bound
Traces to
M-DATA-001..003, M-SYS-022; SAD §7.1
Main flow
1. Refresh tokens if needed (silent).
2. Push: drain outbox in batches ≤ 200 ordered by device seq; Idempotency-Key = device_id+batch_no; apply per-record results (server_id mapping; state transitions).
3. Pull schemas stream → update form cache (new versions available to next capture; in-flight drafts keep their version).
4. Pull reference stream → ref tables (option deltas, geo, weights, DIP schedule).
5. Pull inbox stream → review outcomes (approved/rejected/redo with reasons), reassignments, wipe instructions.
6. Update sync banner: per-stream freshness, counts pushed/pulled.
Alternate / exception — Timeout mid-push
– Retry same batch, same key, exponential backoff + jitter; server returns cached result — exactly-once (P-QA-2).
Alternate / exception — Record rejected by server
– State → needs_attention with plain-language reason; surfaces in My Work with fix-and-resubmit (creates linked new version).
Alternate / exception — Schema version unknown to server
– Pull schemas, then requeue automatically (SAD failure-mode table).
Alternate / exception — Wipe instruction received
– Local store destroyed after ack; app returns to first-run state (M-SYS-003).
Postconditions
✓ Cursors advanced atomically with applied data; banner reflects reality.
FR-M-021 — My Work triage
Actor(s)
Field Worker
Trigger
Home → My Work
Preconditions
—
Traces to
M-SYS-020, M-UI-005
Main flow
1. Tabs: Drafts · Pending · Needs attention · Synced (with review-state chips: approved / under review / rejected / redo).
2. Needs-attention item: reason shown in task language; Fix opens the capture pre-filled; resubmit queues a new linked version.
3. Redo-requested from supervisor: same fix flow, supervisor's comment displayed.
Postconditions
✓ Every fix-resubmit chains history (server keeps versions).
FR-M-022 — DIP schedule view (read-only)
Actor(s)
Team member
Trigger
Home → My Schedule
Preconditions
An approved DIP assigns the user's team; schedule cached via reference stream
Traces to
M-MOB13-010
Main flow
1. Day list for the round; each day: settlement, transport, start/via/end landmarks, meeting point, targets.
2. Fully offline; refreshes when reference stream delivers plan revisions.
Alternate / exception — No approved plan
– Empty state: 'Your team's plan appears here once approved.'
Postconditions
✓ —

5. Settings & Device-Care Functions
FR-M-030 — Storage budget management
Actor(s)
System / User
Trigger
Media store crosses thresholds
Preconditions
—
Traces to
M-SYS-031, M-DATA-005
Main flow
1. At 80% of the 500 MB budget: banner warning; Settings → Storage shows breakdown and confirmed-upload media eligible for pruning.
2. System prunes oldest confirmed-uploaded media automatically as needed.
3. At 100%: only new media capture blocks (forms never block); clear message with a one-tap prune action.
Postconditions
✓ Budget respected; pruning audited locally (and in sync session summary).
FR-M-031 — Language switch
Actor(s)
User
Trigger
Settings → Language
Preconditions
—
Traces to
M-SYS-040
Main flow
1. Toggle Hausa ⇄ English; UI strings and option labels switch instantly (ha falls back to en per label).
Postconditions
✓ Preference persisted per user on device.

6. Cross-Cutting Functional Behaviour
6.1 Local state machine (authoritative on device)
draft → queued → (push) → synced → under_review → approved
                                   ↘ rejected / redo_requested → (fix) → new linked draft → queued …
queued → needs_attention (server rejection at ingest) → (fix) → queued
Any state survives app kill & reboot (AC-M-SYS-020-A).
6.2 Offline-first invariants (bind every flow)
	•	No capture flow contains a network call; SyncBloc alone talks to the network layer.
	•	No 'you are offline' interruptions during capture; connectivity is sync-banner information only (M-UI-006).
	•	Pickers are offline-complete from local ref tables; an empty picker is a sync problem to surface, never a fetch spinner.
	•	Cross-record references use client_uuid until server_id exists; remapping is invisible to the user.
6.3 Error language
	•	Server reasons render in task language (localized), e.g. 'Phone number needs 11 digits' — never codes; the raw reason is available under 'details' for supervisors.

5B. Monitoring Component Functions (v1.1)
FR-M-016 — Add an activity to a community's Transition Road Map (MOB-18)
Actor(s)
Field Worker / Supervisor
Trigger
Tool tiles → Transition Roadmap
Preconditions
An active project; the community is mapped and approved
Traces to
M-MOB18-010/020/030, W-MOB18-020, W-MON-03-010
Main flow
1. Worker opens the tool, picks the community, names the activity and — optionally — the description, milestone, responsible team and a month range for the timeline.
2. Submit → outbox. One ordinary capture: no mirror table and no second push channel.
3. Sync pushes it; a supervisor reviews it like any other record.
4. On approval the server appends it to the community's Transition Road Map, splitting the month range into the grid's `timeline_start`/`timeline_end` columns, and the roadmap's version bumps so a stale web editor is refused rather than overwriting it.
Alternate / exception — The end month precedes the start
– The control says so on the end half and does not block the write: a worker filling top to bottom passes through that state on the way to a valid one. Submit is governed by the ordinary validator.
Alternate / exception — Rejected by the supervisor
– Surfaces in My Work as needs-attention with the reason; the roadmap is untouched.
Alternate / exception — The roadmap was never finalized
– The activity lands in a DRAFT roadmap and does not reach MON-03 until a manager finalizes it. This is the review gate, not a fault.
Postconditions
✓ Roadmap row appended with capture provenance; publication status unchanged; version bumped.

FR-M-017 — File a day plan against the team's DIP (MOB-13)
Actor(s)
Field Worker / Team Supervisor
Trigger
Tool tiles → Day Plan
Preconditions
An active project; at least one DIP header in the worker's scope has been pulled (`dip_plans`, sync contract §7.15). The header may be draft, submitted or approved.
Traces to
M-MOB13-020, W-MOB13-050, W-MOB13-020
Main flow
1. Worker opens the tool and picks the plan — shown as round, year, team code and ward, with its status when not yet approved.
2. Fills one day: date, settlement, distance and travel time from the take-off point, transport, settlement profile, scattered households (and the household heads when Yes), high-risk flag, start/via/end landmarks, meeting point, social event, important places, and the four targets.
3. Submit → outbox. One ordinary capture per day; a four-day round is four captures.
4. Sync pushes it; the server fills the project from the plan and refuses, per record, an unknown header, a header outside the capturer's scope, or a date this worker has already filed on this plan. Teammates filing the same date is the normal case — every field user has their own day plans under one header.
5. A supervisor reviews it in the queue like any other record. On approval it becomes a day row on the header, marked as captured in the field, and the header's day count moves on the inbox.
6. The supervisor submits and approves the plan on the web on the strength of the team's days; only then does the day reach My Schedule and unlock the tally and non-compliance tiles (M-REP-004).
Alternate / exception — Household heads listed for a settlement that is not scattered
– The list is hidden the moment scattered = No; a stale value pushed by a client that did not clear it is refused (`HEADS_WITHOUT_SCATTERED`).
Alternate / exception — The worker already filed this date on this plan
– Refused at push with `DIP_DAY_DATE_TAKEN`; the worker corrects the earlier record (supersede, §7.6) or picks another date. Surfaces in My Work as needs-attention. A planner-authored day or a teammate's day on that date never triggers it.
Alternate / exception — Rejected by the supervisor
– Needs-attention with the reason; the plan is untouched.
Postconditions
✓ `DIPDayPlan` row on the header with `source_submission_id` set and `created_by` the worker; plan `updated_at` bumped; planner shows the day read-only badged with the worker's name; planner day-list saves leave it in place.

FR-M-018 — Record what became of a planned day (MOB-13 day outcome)
Actor(s)
Field Worker / Team Supervisor
Trigger
My Schedule → a day card, from its date onward → Record outcome
Preconditions
The day is cached (its plan is approved, §7.5); the device's date is on or after the day's date.
Traces to
M-MOB13-030, W-MOB13-060
Main flow
1. Worker taps Record outcome; the sheet asks "How did the day go?" — Achieved / Partially achieved / Not achieved.
2. Unless Achieved, a reason is required from the live `day_outcome_reasons` list; a comment is optional.
3. Save queues one `mob13_day_outcome` carrier `{dip_day, outcome_version, status, reason_code, comment}`; the card shows the chosen status marked "Sending".
4. Sync applies it inside the batch and auto-approves; the next load folds it in and the plan's `updated_at` moves so the next pull brings the authoritative copy (with the recorder's name).
5. On the web the planner rail shows the chip and the outcome card; the dashboard's "Days achieved" and the DIP Excel reflect it.
Alternate / exception — Somebody recorded the day first
– `STALE_ROW_VERSION` with the server's `current_row`: the card shows the server's record and a notice; the sheet opens pre-filled with the worker's answer; saving again presents the new version.
Alternate / exception — Day not reached / plan not approved / reason missing / unknown reason
– Refused at push (`DAY_NOT_REACHED`, `DIP_NOT_APPROVED`, `REASON_REQUIRED`, `UNKNOWN_OPTION_CODE`); surfaces in My Work with the reason; the carrier leaves nothing on the server.
Postconditions
✓ `DIPDayPlan.outcome_*` set, `outcome_version` +1, `outcome_by/at` recorded, audit event; plan `updated_at` bumped; schedule, planner, dashboard and export agree.

FR-M-040 — Tracker row update offline (MON-01)
Actor(s)
Field Worker / Supervisor
Trigger
Home → My Activities → row
Preconditions
Tracker rows cached where user/team responsible (**inbox** stream — `tracker_rows`, sync contract §7.3; this line said "reference stream" until phase 31 and never matched the implementation)
Traces to
M-MON01-*
Main flow
1. Row sheet: status segmented, comments, dates; save writes a row-delta locally (row_id, row_version, changed fields).
2. Delta joins the outbox; row shows Pending chip until acknowledged.
3. Sync applies deltas idempotently; acknowledged rows refresh row_version.
Alternate / exception — Server rejects: unknown option code
– The status the worker chose is not in the live option list (the device had not pulled reference data since an admin edited it). The row is untouched and no submission is stored, so the delta is retried after the next reference pull rather than burned as needs-attention.
Alternate / exception — Server rejects: stale row_version
– Row → needs_attention: refreshed row shown with the other user's change; user re-applies theirs on the new base and resubmits (no silent merge).
Postconditions
✓ Row updated server-side with audited diff; local mirror converges.
FR-M-041 — Supervision visit capture (MON-02)
Actor(s)
Supervisor
Trigger
Capture grid → Supervision Visit
Preconditions
Community cached
Traces to
M-MON02-*
Main flow
1. Header (community, date, supervisors) → 13 focus-area cards: status segmented (Done/Not done/N-A), observations, follow-up; progress ticks.
2. General comments + prepared-by; Submit → outbox (one-shot submission).
3. Own visit report readable offline (compliance strip + accordion).
Postconditions
✓ Queued; enters review like other submissions.
FR-M-042 — Attendance capture at venue (MON-04)
Actor(s)
Field Worker / Supervisor
Trigger
Capture grid → Attendance
Preconditions
—
Traces to
M-MON04-*
Main flow
1. Session header (activity, location, dates) → attendee add-cards (name, sex, special-need, community, organization, designation, phone, email); running count badge.
2. Duplicate assist: same name+phone flags the new card for confirmation.
3. Paper alternative: photograph **every page** of the sheet, reorder if needed → media queue (digitization happens web-side, Tier B). A register runs to continuation sheets, so the capture screen collects a page list and the order it is handed in is the page numbering; one bundle becomes one session.
4. Submit session → outbox.
Postconditions
✓ Session queued; the photographs (if any) ride the media backlog as one bundle, and a page that failed to upload is retried or appended later without re-shooting the rest.

FR-M-043 — Transition tracker row update offline (MON-03)
Actor(s)
Field Worker / Supervisor
Trigger
Capture grid → Monitoring → Transition Tracker → community → row
Preconditions
Transition rows cached in the user's scope (**inbox** stream — `transition_rows`, sync contract §7.11, never `tracker_rows`)
Traces to
M-MON03-*, W-MON-03-030
Main flow
1. Community selected (nothing is listed until it is — a worker asked for one community's handover work, not the project's).
2. Row sheet: status, activity date, follow-up action; responsible and timeline read-only. Save writes a row-delta locally (row_id, row_version, changed fields).
3. Delta joins the outbox under `mon03_row_update`; the row shows Waiting-to-send until acknowledged.
4. Sync applies deltas idempotently and auto-approves the carrier; acknowledged rows refresh row_version.
Alternate / exception — the two trackers' rows share one local mirror
– Filtered by kind on every read. A row of the other kind is never listed here and never editable from here; a delta filed under the wrong tool code names a row that does not exist and returns NOT_FOUND.
Alternate / exception — Server rejects: unknown option code / stale row_version
– Identical to FR-M-040 in both cases, including the re-apply flow. One implementation, so one behaviour.
Postconditions
✓ Row updated server-side with audited diff; local mirror converges. The Transition Road Map itself is untouched — the tracker is the actual, the roadmap is the plan.

7. Traceability
FR-M-001..003 → M-SYS-001/002/004/007/010; FR-M-010 → M-UI-003, M-MOB04/09; FR-M-011 → M-UI-002, M-MOB02/10; FR-M-012 → M-MOB05; FR-M-013 → M-MOB09 + AC-M-MOB09-A; FR-M-014 → M-MOB11/12; FR-M-015 → M-MOB08 + W-MOB08-040; FR-M-020/021 → M-DATA-001..005, M-SYS-020..022; FR-M-022 → M-MOB13; FR-M-030/031 → M-SYS-031/040. FR-M-016 → M-MOB18-* + W-MOB18-020; FR-M-040..042 (v1.1) → M-MON*; FR-M-043 → M-MON03-* + W-MON-03-030 (phase 34 — numbered after 042 rather than renumbering, per the rule below). FR-M-050/051 → M-REP-001..004 (ADD-REP); FR-M-052/053 → M-REP-005..007 + W-REP-008 (phase 35 — the flows live in ADD-REP §4); FR-M-054 → M-REP-008 + W-REP-013 (phase 39 — the payment sheet's field leg; the flow lives in ADD-REP §4); FR-M-055 → M-REP-009 + W-REP-014 (phase 40 — the payment sheet's paper leg; amended phase 41 — a photographed sheet is a bundle of pages, so FR-M-042 step 3 and FR-M-055 both capture a page list). FR-M-042 also traces to W-MON04-101 (phase 41). FR-M-042 also traces to W-MON-04-040 from phase 39 (the activity anchor the photographed sheet now carries). The Reporting component appends FR-M-05x+ without renumbering.
