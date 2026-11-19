SMART CoMM-R
Functional Requirements Document — Web Application
Use-case level behaviour specifications · Django 5 + React SPA
Document:  FRD-W (Web) v1.0
Version:  1.1 — Mobilization + Monitoring components (Reporting to be integrated on receipt of its workbook)
Date:  21 July 2026
Prepared by:  Autopsies Forensic Consult Ltd — Engineering
Prepared for:  eHealth Africa / SMART CoMM-R programme
Governing architecture:  SMART CoMM-R — Holistic Software Architecture Document v1.0 (this SRD implements it)
Source of record:  SmartCommr_Mobilization_Component.xlsx (20 sheets) + smart_comm_r_Monitoring_Component.xlsx (5 sheets) — DESIGN CHOICE/DECISIONS columns + reviewer comments
Derives from:  SRD-W v1.0 (requirements & field contracts) · Holistic SAD v1.0 (architecture)
Consumed by:  Implementation planning (Claude Code) — each use case decomposes into tasks

Table of Contents


Right-click and choose “Update Field” in Microsoft Word to populate page numbers.

1. Introduction
This FRD decomposes SRD-W into use-case level functional behaviour: for every significant function, the actor, trigger, preconditions, numbered main flow, alternate and exception flows, data rules, and postconditions. It does not restate field contracts (SRD-W §3 is authoritative) or architecture (Holistic SAD v1.0). ID scheme: FR-W-nnn; each traces to SRD requirement IDs. Priorities inherit from the traced SRD requirements. Where a flow says 'the system validates', both client (zod) and server (DRF serializer) enforce the same rule — the server is authoritative.
1.1 Actor–permission matrix
Function group
Super Admin
Prog. Manager
Supervisor
Field (web)
Donor
Onboarding / Org profile
Full
Read
Read
Read
—
Reference data
Full
Read
Read
Read
—
Projects
Full
Full
Read (scope)
Read (scope)
—
Communities & registers
Full
Full
Edit (scope)
Own records
—
Plan tools (MOB-08,14–19)
Full
Full
Contribute
—
—
DIP planner
Full
Full (approve)
Draft/submit
—
—
Review queues
Full
Full
Own scope
—
—
Dashboards
Full
Full
Scope
Scope
PII-free
Exports
Full
Full
Scope
Own
PII-free

2. Authentication & Onboarding Functions
FR-W-001 — Login & session establishment
Actor(s)
Any user
Trigger
User opens the app URL unauthenticated
Preconditions
Account exists and is active
Traces to
W-SYS-001
Main flow
1. System renders the login screen (email/username + password).
2. User submits credentials; system verifies and issues access JWT (15 min) + refresh token (httpOnly cookie).
3. System loads the session's permission set and geo-scope; the SPA router builds navigation from permissions (W-UI-006).
4. System routes: Super Admin on a fresh instance → onboarding gate (FR-W-003); everyone else → their default landing (manager: projects; supervisor: review; donor: dashboards).
Alternate / exception — Invalid credentials
– Generic error ('e-mail or password incorrect'); counter increments; at 10 failures the account locks (30-min cooldown or admin unlock); lockout event audited.
Alternate / exception — Expired session mid-use
– Silent refresh via cookie; on refresh failure, state-preserving redirect to login; unsaved RepeatableGrid drafts survive via local draft cache.
Postconditions
✓ Session established; audit event login.success recorded with IP and user agent.
FR-W-002 — Password reset
Actor(s)
Any user
Trigger
'Forgot password' on login screen
Preconditions
Account e-mail on file
Traces to
W-SYS-001
Main flow
1. User submits e-mail; system responds identically whether or not the account exists (no enumeration).
2. If the account exists, a single-use, 30-minute token link is e-mailed.
3. User sets a new password (min 10 chars, zxcvbn score ≥ 3); all refresh tokens for the account are revoked.
Postconditions
✓ Password updated; sessions invalidated; audit auth.password_reset.
FR-W-003 — Instance onboarding gate (Government Recognition)
Actor(s)
Super Admin
Trigger
First authenticated load of a fresh instance
Preconditions
organization.name is empty
Traces to
W-SYS-003, W-MOB03-*
Main flow
1. System routes to /onboarding and blocks other navigation (nav renders disabled with an explanatory tooltip).
2. Screen shows the 18-element checklist (SRD-W §MOB-03) with only Organization Name marked required.
3. Super Admin enters the organization name and saves; the gate lifts immediately.
4. System invites (not forces) continuation: each remaining element has a 'Provide now' panel — form fields plus MOV FileDrop where documents apply.
5. Compliance bar recomputes on every element save (CompletionService, W-BE-014).
Alternate / exception — Document upload fails
– FileDrop shows retry with reason (type/size/network); element saves without the MOV; element counts as supplied only per its definition (data OR data+MOV as configured).
Postconditions
✓ organization.name set; instance unlocked; compliance % visible on Organization Profile; every element save audited.

3. Reference Data Functions
FR-W-010 — Manage option lists
Actor(s)
Super Admin
Trigger
Settings → Reference Data → vocabulary selected
Preconditions
Option lists seeded (commr_option_lists_seed.json)
Traces to
W-SYS-010, W-SYS-013, W-SYS-014
Main flow
1. System lists vocabularies (52 seeded) with item counts and is_system badges.
2. Admin opens a list: item table with code, label_en, label_ha, sort, active, referenced-count.
3. Add: admin enters label(s); system generates a slug code, admin may edit it before first save; item appears in mobile pickers after next reference-stream sync.
4. Edit: labels/translations/sort editable inline at any time (codes stored in submissions keep resolving).
5. Reorder: drag to reorder; sort_order persisted.
6. Deactivate: toggle off; item hidden from new capture everywhere; historical records still resolve.
Alternate / exception — Attempt to edit a code already referenced
– Inline error: 'Code is locked — 340 submissions reference it. Edit the label instead.' (referenced-count shown).
Alternate / exception — Attempt to deactivate an is_system item
– Blocked with reason: 'This value is used by scoring/derivation logic. Labels may be edited; the value cannot be disabled.'
Alternate / exception — Hard delete
– Enabled only when referenced-count = 0; confirm sheet; audited.
Data & validation rules
• Codes: slug, unique within list, immutable once referenced (W-SYS-013)
• Bilingual labels optional (ha falls back to en)
• Every change emits a reference-stream delta (cursor bump)
Postconditions
✓ Registry updated; mobile devices converge on next sync (M-SYS-011).
FR-W-011 — Geo hierarchy import
Actor(s)
Super Admin
Trigger
Settings → Reference Data → Geo → Import CSV
Preconditions
CSV in documented column format
Traces to
W-SYS-011
Main flow
1. Admin uploads CSV (state, lga, ward, settlement columns; partial depth allowed).
2. System runs a dry-run: parses, validates hierarchy integrity, reports adds/updates/conflicts/row errors in a preview table.
3. Admin confirms; system applies in one transaction; summary shown.
Alternate / exception — Validation errors
– Preview lists row-level errors (unknown parent, duplicate code, empty name); admin may download the error report; nothing applied until clean or admin excludes bad rows.
Postconditions
✓ Hierarchy updated; reference stream delta emitted; import audited with file hash.

4. Project & Community Functions
FR-W-020 — Create & manage a project
Actor(s)
Programme Manager
Trigger
/projects → New
Preconditions
—
Traces to
W-SYS-020, W-SYS-023
Main flow
1. Manager enters name, programme type, dates, status.
2. Manager chooses the states the project covers — at least one, from a filterable checklist of the geo registry (W-SYS-023). This is the project's declared footprint: communities may only be mapped into it inside these states.
3. System creates the project; manager assigns team members from the Users page (FR-W-023).
4. Project overview renders the §4 dashboard widgets (initially empty states with guidance).
Alternate / exception — No state chosen
– Submit blocked with 'Choose at least one state this project covers'; a project covering nowhere accepts no communities at all.
Alternate / exception — Narrowing the states later, under existing communities
– Permitted (decision of 2026-08-17). Existing communities stand; only new mapping is constrained. The response reports how many communities now fall outside scope so the UI can say so, and the audit event records the count.
Postconditions
✓ Project available in mobile assignment context — the reference stream's `projects` key, for users assigned to it (sync contract §7.8).
FR-W-023 — Assign a user to projects
Actor(s)
Instance Super Admin / Programme Manager (manage_users)
Trigger
/settings/users → row → Projects (or the Projects checklist while inviting)
Preconditions
At least one project exists
Traces to
W-SYS-024, W-SYS-025
Main flow
1. Dialog opens pre-filled with the projects the person already holds.
2. Admin ticks or unticks; save sends the complete set (PUT replaces in place, so a partial set would silently unassign the rest).
3. System records the change in the audit trail and returns the resolved set.
Alternate / exception — Every project unticked
– Allowed, and is how somebody is stood down. The dialog states the consequence before saving: with no project assigned, this person cannot sign in on the mobile app. It takes effect at their next login or token refresh.
Alternate / exception — Field worker invited with no project
– Permitted, but the Users list badges the account 'No mobile access' so the gap is visible before somebody reaches the field and finds out.
Postconditions
✓ Assignment stored and audited; the assigned set reaches the handset on the next reference pull, and the session at the next `/auth/token` or `/auth/me`.
FR-W-021 — Community hub navigation
Actor(s)
Manager / Supervisor
Trigger
Community selected from list or dashboard drill-down
Preconditions
Community exists (mobile-captured MOB-04 or web-entered)
Traces to
W-SYS-021, W-MOB04-*
Main flow
1. System renders the tabbed hub: Profile · Stakeholders (+Matrix) · Resources · Needs · Problems · Plans · Activity.
2. Each tab lazy-loads; tab badges show record counts and pending-review chips.
3. Profile tab: sectioned read view of MOB-04 data; Edit (permission edit_community_mapping) opens the same field contract as a web form.
4. Plans tab: card per plan tool with status (none / draft / rows count / last edited); card opens the tool.
Alternate / exception — Unreviewed community (mobile capture pending approval)
– Hub renders with an 'Awaiting review' banner; plan tools disabled until approved (only approved records anchor downstream work, W-SYS-040).
Postconditions
✓ —
FR-W-022 — Stakeholder register & matrix
Actor(s)
Supervisor / Manager
Trigger
Community hub → Stakeholders
Preconditions
Community approved
Traces to
W-MOB05-*, W-MOB06-*, W-BE-010
Main flow
1. Register table lists stakeholders with quadrant chips; filters: quadrant, classification (primary/secondary/key), sex, search.
2. Add/edit (web permission): the SRD-W MOB-05 field contract; quadrant preview updates live as influence/interest change (server recomputes authoritatively on save).
3. Matrix sub-view: 2×2 SVG, stakeholder chips per quadrant with role tooltips.
4. Export: matrix as JPEG/PDF; Influence–Interest Analysis report as PDF (register grouped by quadrant with reasons and strategies).
Alternate / exception — Empty register
– Matrix shows quadrant scaffold with guidance: 'Stakeholders captured on mobile will appear here after review.'
Data & validation rules
• Quadrant derivation: High/High→Key Players; High infl/Low int→Keep Satisfied; Low infl/High int→Keep Informed; Low/Low→Monitor (stored, recomputed on save)
Postconditions
✓ Matrix cache updated per community on any stakeholder change.

5. Plan & Capture Tool Functions (web-owned)
FR-W-030 — RepeatableGrid plan editing (shared behaviour: MOB-08, 14–19)
Actor(s)
Manager
Trigger
Community hub → Plans → tool opened
Preconditions
Community approved
Traces to
W-UI-004, W-MOB08/14/15/16/17/18/19-*
Main flow
1. System loads header fields + the tool's grid (columns per its SRD field contract).
2. Manager edits like a spreadsheet: Tab/Enter navigation, add row, duplicate row, delete row (confirm), column-level validation on blur.
3. Draft autosaves every 10 s and on blur (draft state, not published).
4. Manager saves: server validates all rows against the schema version; document transitions to current.
5. Enum columns render option-list selects; multi-enum columns render tag pickers.
Alternate / exception — Row validation failures on save
– Server returns row/column-addressed errors; grid highlights offending cells with messages; nothing partial is saved (atomic).
Alternate / exception — Concurrent edit (two managers)
– Optimistic concurrency (implemented 2026-08-26, W-BE-016): every save carries the document `version` it loaded; a mismatch is refused `STALE_PLAN_VERSION` (409) carrying the current server document, and the editor re-bases on those rows and re-applies — plan documents are not field-mergeable. Autosave neither publishes nor un-publishes: `finalize` is a one-way publish and 'Reopen for editing' the one way back to draft.
Data & validation rules
• Rows persist as schema-validated JSONB (SRD-W §5.2); anchor columns (community, status, dates) extracted for querying
Postconditions
✓ Plan visible in hub card with row count; audit records the diff summary.
FR-W-031 — Auto-population pickers (MOB-15 from MOB-14; MOB-18 from MOB-08)
Actor(s)
Manager
Trigger
Focus on an auto-populated column cell
Preconditions
Source tool has approved/current data for the community
Traces to
W-BE-012, W-MOB15-*, W-MOB18-*
Main flow
1. Cell renders a combo: suggestions fetched from the PrefillService (distinct objectives/stakeholders from MOB-14, or activities from MOB-08).
2. Manager picks a suggestion (fills verbatim, remains editable) or types free text.
Alternate / exception — No source data
– Combo shows 'No entries yet from <source tool>' with a link to open it; free text allowed.
Postconditions
✓ —
FR-W-032 — DIP planning cycle
Actor(s)
Supervisor (draft) / Manager (approve)
Trigger
/projects/:id/dip → New plan
Preconditions
Project active
Traces to
W-MOB13-*
Main flow
1. Supervisor creates a DIP: round header (type IPD/SIPD/Mop-up, year, state/LGA/ward, team code, settlement head).
2. Left rail: Add Day (date); each day opens the day form (settlement, distance/time, transport, profile, risk flags, landmarks, important places, meeting point, counts).
3. Place-listing tab: grid of places (school/market flags, timing, target) linked to days.
4. Catchment map: image upload via signed URL.
5. Supervisor submits → status submitted; Manager reviews and approves → sign-off actions recorded (user, role, timestamp) for Team Supervisor / Group Supervisor / WFP as configured.
6. On approval, team members' mobile schedules update via the reference stream (M-MOB13).
Alternate / exception — Manager requests changes
– Status back to draft with comment; supervisor edits and resubmits; cycle audited.
Alternate / exception — Day-level validation
– households_planned, doses, vials, safety_boxes must be non-negative integers; end date ≥ start; at least one day required to submit.
Postconditions
✓ Approved DIP immutable except through a new revision (versioned); schedule cached offline on team devices.
FR-W-033 — Web capture of Competency Screening
Actor(s)
Supervisor / Manager
Trigger
/screenings → New
Preconditions
—
Traces to
W-MOB02-*
Main flow
1. Sectioned form (A–I per field contract) on one scrollable page with a section side-nav.
2. Save validates all sections; record joins the same registry as mobile-captured screenings.
3. List view: summary cards (totals by qualification band, LGA, experience), filters, search; detail page with PDF export.
Postconditions
✓ Screening record created; audit.

6. Review Workflow Functions
FR-W-040 — Review a mobile submission
Actor(s)
Supervisor
Trigger
/review queue item opened
Preconditions
Submission state synced/under_review; within reviewer's geo-scope
Traces to
W-SYS-040, SAD §7.5
Main flow
1. Queue lists submissions (tool, community, capturer, captured_at, flags) filtered to the reviewer's scope; oldest first by default.
2. Detail: sectioned read view of the payload; geotag on a mini-map with accuracy; media inline; validation flags surfaced.
3. Supervisor acts: Approve · Reject (reason code + text mandatory) · Request redo (reason mandatory).
4. Decision flows to the capturing device via the inbox stream; state transitions per the SAD state machine.
Alternate / exception — Divergence flag present (conflict rule 5)
– Both values shown side-by-side; supervisor picks the surviving value as part of approval.
Alternate / exception — Bulk action
– Multi-select approve allowed only for submissions with zero flags; bulk reject never allowed (reasons must be individual).
Postconditions
✓ State transition + reason audited; approved records join official aggregates and downstream prefill sources.

7. Dashboard & Export Functions
FR-W-050 — Mobilization dashboard
Actor(s)
Manager / Donor
Trigger
/dashboards
Preconditions
—
Traces to
W-DASH-010..040
Main flow
1. Widgets render from approved-only aggregates: communities mapped/assessed/prioritized, stakeholders by quadrant, plans by status, screenings.
2. Manager may toggle 'include operational (unreviewed)' — clearly labelled amber; donor sessions have no toggle.
3. Widget click drills to the underlying filtered list (permission-gated; donors have no drill-down).
4. Geographic widget plots communities by geotag, coloured by accessibility; clusters at low zoom.
Data & validation rules
• Donor serializers exclude PII structurally (W-SYS-004); aggregates computed server-side, cached 60 s
Postconditions
✓ —
FR-W-051 — Export (list / detail / matrix)
Actor(s)
Any permitted role
Trigger
ExportMenu on a list, detail, or matrix view
Preconditions
—
Traces to
W-SYS-030..032, W-BE-013
Main flow
1. User picks format (CSV/XLSX for lists; PDF for details, ToR, reports; JPEG/PDF for matrix).
2. System applies the active filters and the exporter's permission scope (donor exports are PII-free by construction).
3. ≤ 5,000 rows: synchronous download. Larger: Celery job; toast with progress; download link on completion (link expires 24 h).
4. Every export watermarks the exporting account and is audit-logged.
Alternate / exception — Export job failure
– Toast with retry; failure audited with reason; partial files never served.
Postconditions
✓ Audit export.completed {resource, filters, format, row_count, actor}.

8. Cross-Cutting Functional Behaviour
8.1 Document/state machines (authoritative)
Submission (mobile-captured tools):
  captured → queued → synced → under_review → approved | rejected | redo_requested
  rejected/redo → (new device version) → queued → …   (history chained)
 
Plan documents (web tools):  draft → current → (edit) → current'   (versioned; concurrency token)
DIP:                         draft → submitted → approved | changes_requested(→draft)
                             approved → (revise) → new revision draft (approved copy immutable)
Org compliance element:      absent → supplied (per-element; monotonic unless admin clears)
Option item:                 active ⇄ inactive; hard-delete only when referenced_count = 0
8.2 Validation framework
	•	Single source: zod schemas generated from the SRD field contracts drive client validation; DRF serializers enforce identically server-side; server is authoritative; error payloads are field-addressed (RFC 9457 problem+json with an errors map).
	•	Enum/multi-enum values validate against active OptionItems at write time (leniency rule: codes active at captured_at accepted for synced submissions).
	•	Cross-field rules (e.g. hf_functional required iff hf_available=Yes) are declared once in the schema and enforced on both sides.
8.3 Error handling standards
	•	User-facing errors are task-language, never stack traces; every 5xx carries a correlation id surfaced in the UI ('Report this code').
	•	Optimistic UI on review actions and grid edits with rollback on failure; destructive actions always confirm.

8B. Monitoring Component Functions (v1.1)
FR-W-060 — Living-tracker row update (MON-01/03/05 shared behaviour)
Actor(s)
Manager / Supervisor
Trigger
Tracker opened from community hub (or dissemination list)
Preconditions
Tracker exists (created with prefill where applicable)
Traces to
W-MON-001/002
Main flow
1. Display view renders rows with inline-editable status and comment cells (MON-05 pattern: display view IS the working surface); other columns via a row edit sheet.
2. User edits a cell; save is immediate and row-scoped (PATCH rows/{row_id} with row_version).
3. Row history icon opens the audited change trail (who/when/field diff).
4. 'Sync from plan' (MON-01 from MOB-08, MON-03 from MOB-18): seeds rows for source-plan activities not yet tracked; never duplicates, because matching is on the plan row's stable id rather than its activity text. A row seeded before those ids existed is adopted on first sync rather than duplicated.
Alternate / exception — Unknown option code
– 400 naming the offending code; the row is untouched. Reachable when an admin retires an option between the grid loading and the save, and it is refused rather than stored because the status roll-up and every downstream count read these codes.
Alternate / exception — Stale row_version (concurrent edit)
– 409 with current row; UI shows 'Updated by <user> just now' with their value; user re-applies or accepts.
Alternate / exception — Prefill source empty
– Empty tracker with guidance link to the source tool (MOB-08 / MOB-18).
Postconditions
✓ Row updated; audit row-diff; hub roll-up chips refresh.
FR-W-061 — Supervision visit report page (MON-02)
Actor(s)
Supervisor / Manager
Trigger
Visit opened from community hub → Monitoring
Preconditions
Visit exists (web capture or approved mobile submission)
Traces to
W-MON02-*
Main flow
1. Header: community, date, supervisors, prepared-by.
2. Compliance strip: segmented bar of Done / Not-done / N-A across the 13 areas.
3. Accordion per focus area: status chip, observations, follow-up action.
4. Open follow-ups list aggregates areas with actions; reviewer completes the reviewed-by block (name, designation, date) as an audited action.
Alternate / exception — Comparing visits
– Visit history list per community with compliance trend sparkline [S]; open two visits side-by-side [C].
Postconditions
✓ Reviewed-by recorded; follow-ups appear on the community's open list.
FR-W-062 — Attendance digitization from paper (MON-04, AI Tier B)
Actor(s)
Manager / Supervisor
Trigger
Attendance list → 'Digitize photographed sheet'
Preconditions
AI Tier B enabled; sheet photo available
Traces to
W-MON04-100..120; SAD §13
Main flow
1. Upload photo → preprocessing → VLM extraction (strict JSON, per-cell confidence) runs as a background job with progress.
2. Validators run: row count vs stated total, NG phone pattern, in-session duplicate name+phone.
3. Side-by-side review: image left (zoom), editable rows right, flagged cells highlighted; commit locked until every flag visited.
4. Reviewer corrects and commits → AttendanceSession + rows created identically to digital capture; provenance (image, model tag, reviewer, diff) audited.
Alternate / exception — Image quality rejected
– Reviewer rejects → session not created; requester notified to re-photograph.
Alternate / exception — Tier B not enabled
– Action hidden; digital entry paths unaffected.
Postconditions
✓ Session committed; linkable as MOV evidence from tracker rows and plan activities.

FR-W-072 — Export a community profile
Actor(s)
Any user who may open the community
Trigger
Community hub → Community Profile → Export → PDF or Word
Preconditions
Community exists and is within the caller's scope
Traces to
W-MOB04-030, W-MOB04-050, W-SYS-030, W-SYS-033, W-DASH-020
Main flow
1. User opens the community hub; `/communities/:id` redirects to Community Profile, which renders the whole MOB-04 record — geo hierarchy by name, profile fields, accessibility & transport, structures & institutions, catchment area, priority needs, gatekeepers, CBOs/FBOs.
2. An at-a-glance roll-up sits above it: stakeholders, resources (functional vs not), needs assessed/prioritized, problem tools, plans finalized — approved records only, and shown only to sessions that may see dashboards.
3. User picks Export → PDF or Word. The server renders from one context, brands it with the organization letterhead, and streams it with a filename derived from the settlement.
4. The download goes through the API client so the in-memory access token is attached; the export is audited before the bytes are returned.
Alternate / exception — Caller may not see the roll-up
– The document omits the at-a-glance section, on exactly the terms the screen does: the paper never states what the screen withheld.
Alternate / exception — PDF renderer unavailable
– `SERVICE_UNAVAILABLE` envelope rather than a truncated file; the Word path is unaffected, since it shares no renderer.
Alternate / exception — Unknown format requested
– `VALIDATION_ERROR`; only `pdf` and `docx` are served.
Postconditions
✓ A branded document of the community's own record leaves the platform, and the export is on the audit trail.

9. Traceability
FR-W-001..003 → W-SYS-001/003; FR-W-010/011 → W-SYS-010..014; FR-W-020..023 → W-SYS-020/021/023/024/025, W-MOB04/05/06; FR-W-030 → W-UI-004 + plan-tool SRD sections; FR-W-031 → W-BE-012; FR-W-032 → W-MOB13; FR-W-033 → W-MOB02; FR-W-040 → W-SYS-040 + SAD §7.5; FR-W-050/051 → W-DASH-*, W-SYS-030..032. FR-W-060..062 (v1.1) → W-MON-*; FR-W-070/071 → W-REP-*; FR-W-072 → W-MOB04-030/050 + W-SYS-030/033; FR-W-073 → W-REP-008/009 (review a field report); FR-W-074 → W-REP-010 (bulk Word export); FR-W-075 → W-REP-011 (project synthesis) — phases 35–37, flows in ADD-REP §4; FR-W-076 → W-REP-012 (weekly / monthly roll-ups over approved activity reports) — phase 38, flow in ADD-REP §4. The Reporting component appends FR-W-07x+ without renumbering.
