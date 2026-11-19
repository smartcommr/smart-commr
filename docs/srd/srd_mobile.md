SMART CoMM-R
Software Requirements Document — Mobile Application
Flutter · offline-first field capture for CSO field workers and supervisors
Document:  SRD-M (Mobile) v1.0
Version:  1.1 — Mobilization + Monitoring components (Reporting to be integrated on receipt of its workbook)
Date:  21 July 2026
Prepared by:  Autopsies Forensic Consult Ltd — Engineering
Prepared for:  eHealth Africa / SMART CoMM-R programme
Governing architecture:  SMART CoMM-R — Holistic Software Architecture Document v1.0 (this SRD implements it)
Source of record:  SmartCommr_Mobilization_Component.xlsx (20 sheets) + smart_comm_r_Monitoring_Component.xlsx (5 sheets) — DESIGN CHOICE/DECISIONS columns + reviewer comments
Companion:  SRD-W (Web, Django + React) v1.0 — shared data model and API contract

Table of Contents


Right-click and choose “Update Field” in Microsoft Word to populate page numbers.

1. Introduction
1.1 Purpose & scope
This SRD specifies the SMART CoMM-R Mobile Application: a Flutter (Android-first) offline-first client through which CSO field workers and supervisors execute the Mobilization component's field tools. It covers the mobile-owned tools in field-level detail, the shared system capabilities (authentication and device binding, sync, local persistence, media, geotagging), the full screen-by-screen UX specification, the on-device data layer, and non-functional requirements. It is the companion to SRD-W; the two share one field contract per tool and one API. The Monitoring and Reporting components will extend this document (v1.1+) under the mechanics in §8.
1.2 Architectural inheritance
This SRD implements the mobile portions of the Holistic Software Architecture Document v1.0 without restating them: layered Flutter architecture with the UI never touching the network (§6.3); SQLCipher-encrypted SQLite with schema cache, submission store, append-only outbox, media index; background sync engine (WorkManager isolate) speaking the sync protocol of §7.1 (UUIDv7 client identity, ≤200-record idempotent batches, three pull streams, server-authoritative time); device data policy (own data only, ≤500 MB, remote wipe); P-QA-1/2/4 govern acceptance.
1.3 Mobile users
Role
Mobile capabilities
Field Worker (CSO)
Community mapping, stakeholder mapping, resource mapping, needs assessment, prioritization wizard, problem tree, problem analysis; own-submission status; org profile view; DIP 'My Schedule' view
Supervisor
All field-worker capabilities + Core Competency Screening wizard (screening mobilizers); review outcomes visibility on own team's items [S]
1.4 Conventions
	•	Requirement IDs M-SYS-nnn, M-<TOOL>-nnn, M-UI-nnn, M-DATA-nnn, M-NFR-nnn; MoSCoW [M]/[S]/[C], unmarked = Must.
	•	Field contracts are identical to SRD-W §3 field tables; this document specifies them again only where mobile behaviour differs (widgets, wizard steps, offline validation).

2. System-Wide Mobile Requirements
2.1 Authentication & device binding
	•	M-SYS-001 First-run: server URL preset per distribution (configurable for self-hosted instances via QR or manual entry [S]); login with credentials; device registers device_id; tokens stored in platform keystore.
	•	M-SYS-002 Offline session: local work never blocked by token expiry (auth is a sync concern); refresh at reconnect; biometric/PIN app-lock after configurable idle (default 5 min).
	•	M-SYS-003 Remote wipe honoured on next contact; local store unreadable without keystore key.
	•	M-SYS-004 Offline authentication: after the one-time online first login (device binding + initial reference/schema pull), all subsequent app access is verified locally — PIN/biometric against the platform keystore with no network dependency. Token expiry never blocks local work; refresh occurs silently at next reconnect. First login MUST be performed online (deployment guidance: at device issuance, on Wi-Fi).
	•	M-SYS-005 Multi-user device rule: a user who has never authenticated on the device cannot log in offline (no local credential to verify). Each intended user of a shared device completes one online login at issuance. Recommended posture remains one-worker-one-device (single-owner submission model).
	•	M-SYS-006 Revocation while offline: local work continues (device cannot know); at reconnect a failed refresh forces online re-authentication. Queued submissions are preserved encrypted: they sync after successful re-auth, or remain held pending admin decision if the account is no longer valid — never silently discarded.
	•	M-SYS-007 Project assignment is a precondition of a mobile session (added 2026-08-17; W-SYS-025). Login sends `device_id`, and the server refuses it with `NO_PROJECT_ASSIGNED` when the account holds no project assignment. The app shows the server's message — which names the remedy, asking a supervisor — and offers retry; there is no offline bypass and nothing is cached, because a device in this state has never held data. The same check runs on token refresh, so an assignment withdrawn while the worker is in the field surfaces at the next reconnect down the M-SYS-006 path: local work continues, queued submissions are preserved encrypted, and re-authentication is required. The account is not locked and the password is not at fault; the message must not suggest either.
2.2 Project & community context
	•	M-SYS-010 The worker selects an active project (from assignment); a persistent context chip shows project; community pickers list only that project's mapped communities (per the workbook's stakeholder/resource design notes). (Amended 2026-08-17: "from assignment" is now defined rather than assumed — the assigned set arrives on the reference sync stream as the top-level `projects` key, each entry carrying the states that project covers (sync contract §7.8, W-SYS-024). At least one is guaranteed, since a session cannot exist without one (M-SYS-007). Geo pickers under MOB-04 offer only the active project's states, and a capture pushed outside them is rejected at ingest with the reason to show the worker.)
	•	M-SYS-011 Reference data (states→LGAs→wards→settlements, option lists, scoring constants) arrives via the reference sync stream and is cached; pickers are offline-complete. The option lists **and the published form documents** also ship in the app bundle and are seeded on first launch, so a tool renders before the first pull: a tool whose document has not arrived falls back to a placeholder, and that placeholder used to say the tool was unbuilt. The seed fills a gap only — a document the device already holds, from any source, is never overwritten, because the server reconciles a published document in place when a change only widens it. (Revised 2026-08-30.)
2.3 Capture, queue & status
	•	M-SYS-020 Every submission writes locally first (draft → queued); queue status is first-class UI: Pending / Synced / Needs attention, with plain-language server reasons on rejection and one-tap fix-and-resubmit.
	•	M-SYS-021 Drafts are resumable across app restarts; autosave every field change; explicit 'Submit' moves draft to outbox.
	•	M-SYS-022 Sync runs automatically (connectivity + charge aware) and manually (pull-to-sync); last-sync banner with per-stream freshness.
2.4 Geotagging & media
	•	M-SYS-030 GeoPoint capture on community mapping: auto-fix with accuracy display; accept when ≤ 50 m; degraded capture allowed and flagged, never blocking (architecture §9.5).
	•	M-SYS-031 Media (photos, voice notes where fields define them) stored app-private encrypted; upload on a Wi-Fi/charging preference with bounded retry and a fresh signed URL per attempt; ≤ 500 MB budget with confirmed-upload pruning. **"Resumable chunks" was the original wording and was re-scoped on 2026-08-03** (mobile Phase 11.2): S3-compatible storage requires every multipart part but the last to be ≥5 MiB (measured on this stack's MinIO — 4 MiB is rejected `EntityTooSmall`), so a ~200 KB photograph is a single part and multipart delivers no resumability at all at the sizes this system moves. Sub-5 MiB resumability would need per-chunk objects plus server-side assembly; not built, revisit on pilot data. See sync-contract-v1.md §7.7.
2.5 Language & accessibility
	•	M-SYS-040 Hausa-first UI with English toggle; all strings externalized; enum options render bilingual labels from reference data.
	•	M-SYS-041 Low-literacy standards: ≥ 48 dp touch targets, one primary action per screen, pictograms on section headers and list items, voice-note affordance on long-text fields [S], numerals keypad for integer fields, plain-language errors.

3. Mobile Tool Requirements
MOB-02 — Core Competency Screening Tool
Design choice (from workbook): Dual-platform. Mobile: supervisor completes a wizard (one section per step) screening a mobilizer, queues offline. Web: same form fillable directly, plus a list view with summary cards, search/filters, per-record detail page, PDF export (detail) and CSV/XLSX export (list).
Mobile role: supervisor screens a mobilizer through a 9-step wizard (one workbook section per step).
	•	M-MOB02-010 [M] WizardShell: 9 steps (Bio-data → Location → Qualification → Trainings → Languages → Core skills → IT skills → Applications → Experience); linear with back; progress dots; per-step validation before advance.
	•	M-MOB02-020 [M] Checkbox sections render as large toggle tiles (multi-select), one column, pictogram per option.
	•	M-MOB02-030 [M] Review step: full summary grouped by section; edit-in-place jump; Submit → outbox.
	•	M-MOB02-040 [M] Field contract identical to SRD-W §MOB-02; offline validation mirrors server rules (phone NG-11-digit, age ≥ 18).
Field contract — Section A Bio-data
Field
Type
Widget / options
Validation & rules
name
text
Text
required
email
email
Email input
optional; RFC format
phone
phone
Phone input
required; NG 11-digit
date_of_birth
date
Date picker
required; age ≥ 18
residential_address
text
Text area
required
Field contract — Section B Location/Base
Field
Type
Widget / options
Validation & rules
state
reference(state)
Select
required
lga
reference(lga)
Select filtered
required
ward
reference(ward)
Select filtered
required
settlement
reference(settlement)
Select filtered + free-add
required
Field contract — Section C Qualification
Field
Type
Widget / options
Validation & rules
qualifications
multi-enum
Checkboxes: SSCE, NCE/OND, HND/BSC, Post Graduate, Others(+text)
≥1
Field contract — Section D Trainings attended
Field
Type
Widget / options
Validation & rules
trainings
multi-enum
Checkboxes: Community Mobilization, M&E, Stakeholder Engagement & Management, Program Management, Report Writing & Documentation, Strategic Planning
0..n
Field contract — Section E Languages
Field
Type
Widget / options
Validation & rules
languages
multi-enum
Checkboxes: Hausa, Igbo, Yoruba, Pidgin English, Fulfulde, English, Others(+text)
≥1
Field contract — Section F Core skills
Field
Type
Widget / options
Validation & rules
core_skills
multi-enum
Checkboxes: Information Technology, Inter-Personal Communication, Decision Making, Analytical Skills, Problem Solving
0..n
Field contract — Section G IT skills
Field
Type
Widget / options
Validation & rules
it_skills
multi-enum
Checkboxes: MS Word, MS Excel, MS PowerPoint
0..n
Field contract — Section H Applications
Field
Type
Widget / options
Validation & rules
applications
multi-enum
Checkboxes: Kobo Collect, COMM-CARE, Survey CTO, ODK, DHIS
0..n
Field contract — Section I Years of experience
Field
Type
Widget / options
Validation & rules
experience_band
enum
Radio: 1-5 | 5-10 | 10-15 | 15-20 years
required
MOB-03 — Government Recognition Tool
Design choice (from workbook): Web-only. First form the instance super-admin completes on first login (onboarding gate). Populates the Organization Profile page which shows a compliance completion progress bar; each element can be supplied later, progressing compliance. Document upload per element (MOV). Only organization name is mandatory. Mobile receives a read-only Organization Profile display. Requires a Reference Data settings module for finite lists.
Mobile role: read-only Organization Profile display (per design note).
	•	M-MOB03-010 [M] Org Profile screen: logo, name, compliance progress bar, sectioned read view of supplied elements; refreshed via reference stream; no capture.
MOB-04 — Community Mapping Tool
Design choice (from workbook): Mobile capture form, per project. List view of mapped communities on BOTH mobile and web with detail views; web edits gated by permission (edit_community_mapping).
	•	M-MOB04-010 [M] Sectioned capture (7 sections per SRD-W field spec) with section pictograms; GeoPoint capture per M-SYS-030; repeatable groups (structures, influencers, organizations) use add-card pattern.
	•	M-MOB04-020 [M] Communities list (offline): cards with settlement, ward, population, accessibility badge, sync status; detail read view; per-project.
	•	M-MOB04-030 [M] Duplicate guard offline: warn when settlement+ward matches an existing local/known community.
Field contract — Section Community profile
Field
Type
Widget / options
Validation & rules
state
reference(state)
Select
required
lga
reference(lga)
Select filtered
required
ward
reference(ward)
Select filtered
required
settlement_name
text+reference
Select existing or add new
required
estimated_population
integer
Numeric input
≥ 0
accessibility_status
enum
Select: Hard to reach, Easy access, Accessible, Riverine (per comment)
required
security_situation
text
Text (e.g. Stable, Conflict-prone, Security-forces presence)
required
geo_coordinates
geo_point
Auto-capture GPS + manual override
accuracy ≤ 50 m preferred; degraded capture flagged
Field contract — Section Key structures & institutions
Field
Type
Widget / options
Validation & rules
structures
repeatable-group
Rows: structure_type (enum: Health Facilities, Traditional Institutions, Religious Institution, Security/Vigilante, Schools, Markets & Days, Financial Institutions), description (text), functional (checkbox), location (text)
0..n rows; text capture per comment
Field contract — Section Accessibility & transport
Field
Type
Widget / options
Validation & rules
road_accessibility
text
Text
optional
transport_means
text
Text (Motorbike, Vehicle, Boat, Foot…)
optional
Field contract — Section Catchment area
Field
Type
Widget / options
Validation & rules
nearby_communities
text
Text area
optional
Field contract — Section Gatekeepers & influencers
Field
Type
Widget / options
Validation & rules
influencers
repeatable-group
Rows: name (text), title_role (text), contact (phone/text), influence_level (enum: High-Influence, Low-Influence per comment)
0..n
Field contract — Section CBOs, FBOs & volunteers
Field
Type
Widget / options
Validation & rules
organizations
repeatable-group
Rows: org_name (text), org_type (enum: CBO, FBO), active (checkbox Active/Inactive)
0..n
volunteer_count
integer
Numeric
≥ 0
Field contract — Section Community priority needs
Field
Type
Widget / options
Validation & rules
priority_needs
fixed-group
Per sector (Health, Education, WASH, Livelihoods, Protection, Others+specify): key issues text
optional per sector
MOB-05 — Stakeholder Identification & Mapping (incl. Influence–Interest Analysis)
Design choice (from workbook): Mobile form linked to a mapped community (dropdown of communities mapped for the project). Merges the Influence Analysis sheet: each stakeholder gets influence & interest levels, the reason, and an engagement strategy — the quadrant is derived. Web renders the analysis as an exportable report.
	•	M-MOB05-010 [M] Community picker limited to project's mapped communities (M-SYS-010).
	•	M-MOB05-020 [M] Influence & interest selectors are two large segmented controls (High/Low); the derived quadrant renders immediately as a coloured card with its label (Key Players / Keep Satisfied / Keep Informed / Monitor) and adapts the reason prompt wording.
	•	M-MOB05-030 [M] Engagement strategy multi-select tiles: Meetings, Awareness/Sensitization, Mobilization, Demand Creation, Media engagement, Others(+text).
	•	M-MOB05-040 [M] Per-community stakeholder list with quadrant filter chips; add/edit own records until approved.
Field contract (authoritative copy in SRD-W §3; identical)
Field
Type
Widget / options
Validation & rules
community
reference(community)
Select from project's mapped communities
required
name
text
Text
required
sex
enum
Select: Male, Female
required (per comment)
age_category
enum
Select: 18–24, 25–34, 35–44, 45–54, 55–64, 65+ (per comment)
required
title_designation
text
Text
required
role_in_community
text
Text
required
contact
phone+text
Phone + optional email
phone NG-validated
is_primary
enum
Yes/No
required — directly affected (caregivers, youth, women leaders, traditional/religious leaders, beneficiaries)
is_secondary
enum
Yes/No
required — LGA officials, health workers, teachers, CBO/NGO reps
is_key
enum
Yes/No
required — significant influence/decision power
influence_level
enum
Select: High, Low
required (drives quadrant)
interest_level
enum
Select: High, Low
required (drives quadrant)
quadrant
derived
Computed read-only: Q1 Key Players (H/H) · Q2 Keep Satisfied (H infl/L int) · Q3 Keep Informed (L infl/H int) · Q4 Monitor (L/L)
derived, not editable
reason
text
Text — why key / influential / interested / observations (label adapts to quadrant)
required
engagement_strategy
multi-enum
Select: Meetings, Awareness/Sensitization, Mobilization, Demand Creation, Media engagement, Others(+text) (per comment)
≥1
notes
text
Text area
optional
MOB-07 — Community Resource Mapping
Design choice (from workbook): Mobile form with dropdown of mapped communities for the project; repeatable resource rows; web list view of captured data.
	•	M-MOB07-010 [M] Resource rows: add-card pattern; each card = type/name, available toggle, status segmented (Functional/Non-functional), description, location, owner, utilization plan.
	•	M-MOB07-020 [M] Completed-by auto-filled from session; editable.
Field contract (authoritative copy in SRD-W §3; identical)
Field
Type
Widget / options
Validation & rules
community
reference(community)
Select
required
completed_by
auto
Auto-filled from logged-in user; editable text
required
resources
repeatable-group
Rows: resource_type_name (text), available (Yes/No), description (text), status (Functional/Non-Functional), location (text), owned_managed_by (text), utilization_plan (text)
≥1 row; all captures per comments
MOB-08 — Action Planning Template (add one activity)
Design choice: the Action Plan is a **web-owned grid** (SRD-W §MOB-08). Mobile does not author it — it adds a single activity to it, for the case the whole tool exists to serve: a field worker standing in the community sees work nobody planned and has somewhere to put it. Added 2026-08-26.
	•	M-MOB08-010 [M] Add-activity form (`mob08_activity`, mode `form`): one activity per capture, community picker limited to the project's mapped communities (M-SYS-010), status as a segmented control over the shared `plan_activity_status` codes. Not the grid: a whole-grid capture would make the handset a second writer racing the web over the same rows.
	•	M-MOB08-020 [M] Ordinary capture semantics — the record goes to the outbox and through the review gate like any other, with no second push channel and no local mirror table. A supervisor's approval appends it to the community's Action Plan server-side (W-MOB08-040); the outcome surfaces in My Work, and a rejection surfaces as needs-attention with the supervisor's reason.
	•	M-MOB08-030 [S] The activity is *not* visible in the MON-01 tracker until a manager runs 'Sync from action plan' (W-MON-01-040) — and, if the community's plan was never finalized, until they finalize it. Field copy should say so rather than leave the worker wondering where it went.
MOB-18 — Program Transition Road Map (add one activity)
Design choice: MOB-08's story one component over. The roadmap is a **web-owned grid** (SRD-W §MOB-18) and mobile does not author it — it adds a single activity, for the case the tool exists to serve: a handover step noticed during a visit, with somewhere to put it. Added 2026-08-31.
	•	M-MOB18-010 [M] Add-activity form (`mob18_activity`, mode `form`): one activity per capture, community picker limited to the project's mapped communities (M-SYS-010), and the timeline as a **month range** — one `date_range` control at `month` granularity, the contract's first use of a widget reserved since v1. One control rather than two fields, because an end month before its start is one bad answer and only a control holding both halves can say so. No status field: a roadmap row has no status column, and MON-03 seeds every row `planned` itself.
	•	M-MOB18-020 [M] Ordinary capture semantics — outbox and review gate like any other capture, with no second push channel and no local mirror table. A supervisor's approval appends it to the community's Transition Road Map server-side (W-MOB18-020), splitting the range into the grid's two month columns; the outcome surfaces in My Work, and a rejection as needs-attention with the supervisor's reason.
	•	M-MOB18-030 [S] The activity is *not* visible in the MON-03 tracker until a manager runs 'Sync from roadmap' (W-MON-03-010) — and, if the community's roadmap was never finalized, until they finalize it. Field copy should say so rather than leave the worker wondering where it went.

Field contract (authoritative copy in SRD-W §MOB-08; identical)
Field
Type
Widget / options
Validation & rules
community
reference(community)
Select, project-scoped
required
activity
text
Text
required
objective
text
Text area
optional
responsible_person_team
text
Text
optional
resources_needed
text
Text area
optional
partners_stakeholders
text
Text
optional
timeline
text
Text (free text — MOB-08 carries a timeline, not dates)
optional
expected_outcome
text
Text area
optional
key_indicators
text
Text area
optional
status
enum
Segmented: Planned / Ongoing / Completed (`plan_activity_status`)
optional; defaults to Planned server-side
mov
text
Text
optional
MOB-09 — Community Needs Assessment Tool
Design choice (from workbook): Mobile sectioned form (A–H). Priority needs are DYNAMICALLY suggested: weighted scoring over section answers computes a deficit score per sector; the highest-scoring sector is pre-selected as top priority, user can override. Web: list of assessed communities with detail view; PDF export of detail.
	•	M-MOB09-010 [M] Sectioned capture A→G with per-section progress; Yes/No questions as large segmented controls; multi-selects as tiles.
	•	M-MOB09-020 [M] Section H computes on-device: deficit scores per sector using the shared scoring constants (synced weight-set version recorded); shows ranked sectors with score bars; top sector pre-selected; override requires justification text (M mirror of W-BE-011 — identical results guaranteed by shared constants + golden fixtures).
	•	M-MOB09-030 [M] Priority-needs text per sector captured after ranking; completed-by block (name, organization, designation, date).
Field contract — Section A Community profile
Field
Type
Widget / options
Validation & rules
community
reference(community)
Select
required
state/lga/ward
reference
Cascading selects (per comment: dropdowns)
required
settlement_name
text
Text
required
estimated_population
integer
Numeric
≥0
geographical_features
text
Text
optional
living_status
text
Text (Active residence / migrated)
required
security_situation
text
Text
required
Field contract — Section B Health status
Field
Type
Widget / options
Validation & rules
common_diseases
multi-enum
Multi-select: Malaria, TB, HIV/AIDS, Cholera, Lassa Fever, Measles, Yellow Fever, Meningitis, Hepatitis
≥0
prevalent_health_issues
text
Text
optional
hf_available
enum
Yes/No
required
hf_functional
enum
Functional/Non-functional
required if hf_available=Yes
health_workers_available
enum
Yes/No
required
access_to_services
enum
Yes/No
required
Field contract — Section C Sanitation & WASH
Field
Type
Widget / options
Validation & rules
sanitation_status
enum
Select: Improved, Basic, Limited, Unimproved, Open defecation
required
water_sources
multi-enum
Multi: Piped, Borehole, Protected well, Unprotected well, Spring, Rainwater, Vendor, Sachet, Bottled, Surface, Other(+text)
≥1
safe_water_available
enum
Yes/No
required
water_reliability
enum
Reliable/Unreliable
required
waste_disposal_ok
enum
Yes/No
required
Field contract — Section D Education status
Field
Type
Widget / options
Validation & rules
schools_available
enum
Yes/No
required
schools_count
integer
Numeric by level
≥0
school_status
multi-enum
Multi: Functional, Partially Functional, Non-Functional, Closed Temporarily, Closed Permanently, Under Construction, Under Renovation, Relocated, Disaster-damaged
required
teachers_available
enum
Yes/No
required
learning_resources
enum
Yes/No
required
Field contract — Section E Socio-economic
Field
Type
Widget / options
Validation & rules
economic_activities
multi-enum
Multi: Agriculture, Livestock, Fishing, Trading, Salaried, Artisan, Small Business, Mining, Oil & Gas, Unemployed, Other(+text)
≥1
roads_markets_access
enum
Yes/No
required
cultural_beliefs_barrier
enum
Yes/No
required
security_issues
enum
Yes/No
required
Field contract — Section F Food security & livelihood
Field
Type
Widget / options
Validation & rules
food_sources
multi-enum
Multi: Own crops, Own livestock, Fishing/Aquaculture, Hunting/Gathering, Market purchase, Food assistance, School feeding, Gifts
≥1
food_available
enum
Yes/No
required
livelihood_opportunities
text
Text
optional
vulnerable_households
integer
Numeric
≥0
coping_strategies
text
Text
optional
Field contract — Section G Protection
Field
Type
Widget / options
Validation & rules
child_protection_concerns
enum
Yes/No
required
gbv_present
enum
Yes/No
required
protection_mechanisms
enum
Yes/No
required
rights_awareness
enum
Yes/No
required
safety_security
enum
Yes/No
required
Field contract — Section H Priority needs
Field
Type
Widget / options
Validation & rules
priority_needs
computed+editable
Per sector (Health, WASH, Education, Livelihood, Protection): computed deficit score + suggested rank; text of identified needs (per comments: text); user may override ranking with justification
required; see scoring spec
MOB-10 — Community Needs Prioritization Tool
Design choice (from workbook): Mobile wizard fed by the Needs Assessment: for each identified need, user answers three screens — negative impact (Low/Medium/High), actionable (Yes/No), resources (Available/Need). Produces a ranked shortlist.
	•	M-MOB10-010 [M] Wizard: one need per screen (pre-populated from the selected assessment's priorities); three large controls per screen — Negative impact (Low/Medium/High), Actionable (Yes/No), Resources (Available/Need); progress dots.
	•	M-MOB10-020 [M] Result screen: ranked list computed by the shared rule (impact 3/2/1 + actionable + resources; ties by impact then sector score); badges; Submit stores the prioritized list.
Field contract (authoritative copy in SRD-W §3; identical)
Field
Type
Widget / options
Validation & rules
community
reference(community)
Select
required — not derivable from assessment, which may itself be unsent
assessment
reference(needs_assessment)
Select the source assessment
required
need_items
wizard-per-item
For each need (text, pre-populated from assessment priorities): negative_impact (Low/Medium/High), actionable (Yes/No), resources (Available/Need) — checkbox semantics per comment
all three answered per need
MOB-11 — Problem Tree Analysis
Design choice (from workbook): Mobile capture with an informative visual display: core problem, root causes (roots), effects (branches). Sheet supplies no field grid, so structure follows the standard tool; web shows the rendered tree.
	•	M-MOB11-010 [M] Guided build: pick core problem (suggest top prioritized need), add root causes (with one sub-level), add effects (one sub-level).
	•	M-MOB11-020 [M] Informative display (per design note): vertical tree visual — effects canopy above, trunk card centre, causes roots below; scrollable; shareable as image [S].
Field contract (authoritative copy in SRD-W §3; identical)
Field
Type
Widget / options
Validation & rules
community
reference(community)
Select
required
core_problem
text
Text — the trunk
required; typically the top prioritized need
root_causes
repeatable<text>
Add cause; optional sub-causes (1 level)
≥1
effects
repeatable<text>
Add effect; optional sub-effects (1 level)
≥1
MOB-12 — Community Problem Analysis Tool
Design choice (from workbook): Mobile repeatable-row form per community; web list view with details.
	•	M-MOB12-010 [M] Row capture per problem: root-causes field offers auto-fill chips from the community's Problem Tree causes (per workbook comment); category and priority as segmented controls; timeline as date picker.
Field contract (authoritative copy in SRD-W §3; identical)
Field
Type
Widget / options
Validation & rules
community
reference(community)
Select
required
organization_name
auto
Read-only
auto
completed_by
auto+text
Defaults to user
required
problems
repeatable-group
Rows: stakeholder_name (text), reported_problem (text), root_causes (text; auto-offered from Problem Tree), consequences (text), category (Social/Institutional/Technical), priority_level (High/Medium/Low), proposed_action (text), responsible_persons (text), timeline (date)
≥1 row; types per comments
MOB-13 — Detailed Implementation Plan (DIP) — Micro-planning
Design choice (from workbook): Web planner (the sheet is a dense NPHCDA paper micro-plan; the requirement is an efficient, user-friendly digital equivalent). Recommended decomposition: a DIP is a per-team, per-round plan composed of Day Plans (up to 4+ days), each day holding settlement rows and place listings; the tally-sheet section belongs to campaign execution and is captured as a linked daily tally record (mobile-viewable schedule; tally capture is a Monitoring-component concern, stubbed here). Mobile: read-only 'My Schedule' view.
Mobile role: read-only 'My Schedule' (per design note) **plus, since 2026-09-16, the team's own day plans filed from the handset (M-MOB13-020)** — the header stays web-authored; the days are the team's.
	•	M-MOB13-010 [M] My Schedule screen: team member sees approved DIP day plans assigned to their team — per day: settlement, transport, start/via/end landmarks, meeting point, targets; offline-cached via the **inbox** stream (`dip_schedule`, contract §7.5 — not the reference stream, which carries only refdata); read-only. "Assigned to their team" is delivered as the device-user's geo/project scope: no Team model exists (see docs/plan/phase-12-dip.md).
	•	M-MOB13-020 [M] Day Plan capture (`mob13_day_plan`, W-MOB13-050): a project-scoped tile in the Mobilization section, always visible (not DIP-gated — it is how the days that gate REP-06/07 get filed). The worker picks the plan header from the cached `dip_plans` inbox payload (contract §7.15: every header in scope, whatever its status, no plan content), then one day: date, settlement, distance and travel time, transport, profile, scattered households (heads listed only when Yes), high risk, start/via/end landmarks, meeting point, social event, important places, and the four target counts. One submission per day **per field user** — teammates each file their own day for the same date under the same header, and a day carries its owner's name; ordinary outbox → review → approve pipeline; the approved day then arrives back on `dip_schedule` once the plan is approved, exactly like a planner-authored day. Refusals at push (§7.15) surface in My Work with their reason.
	•	M-MOB13-030 [M] Day outcome (`mob13_day_outcome`, W-MOB13-060): from the day's date onward, a My Schedule card offers "Record outcome" — Achieved / Partially achieved / Not achieved, a reason from `day_outcome_reasons` (required unless achieved) and a comment — and shows the day's status as a chip (icon + word, never a sync colour), with the recorder's name. The write is a row delta on the tracker pattern (M-MON01-030): one carrier per save, the unsent edit kept beside the server's copy and shown as "Sending", folded in when the batch accepts it, and on `STALE_ROW_VERSION` the server's record adopted and the worker asked to save again. Reads `outcome` / `implementation_status` off the `dip_schedule` day (contract §7.16); the pull carries an unsent edit across.

3B. Monitoring Tools — Mobile Requirements (v1.1)
Four Monitoring tools reach mobile: MON-01 and MON-03 (living tracker row updates), MON-02 (supervision visit capture), MON-04 (attendance capture at venue). MON-05 (Programme Dissemination Checklist) is web-only — it is a headquarters instrument, not field work. The new behaviour class is the ROW UPDATE: unlike one-shot submissions, tracker rows are updated repeatedly; offline row updates sync as row-scoped deltas with the same idempotency discipline. **MON-01 and MON-03 are one behaviour class, not two features**: the handset runs one screen, one sheet, one mirror table and one repository, parameterised by tracker kind, exactly as the web's grid is (added 2026-08-31, phase 34).
MON-01 — Implementation Plan Tracker
Design decision (from workbook): Web + mobile. A LIVING TRACKER, not a one-shot form: after recording, updates can be made to each row (status, dates, comments evolve through implementation). Activity, description, objective, end date, frequency of reporting, MOV, and responsible persons auto-populate from the Mobilization component's planning template (source mapping resolved as MOB-08 Action Planning — see integration note).
	•	M-MON01-010 [M] My Activities list: tracker rows where the user is (or their team is) responsible, per community; status chip per row.
	•	M-MON01-020 [M] Row update sheet: status segmented (Planned/Ongoing/Completed), comments, start/end dates; save → row-delta to outbox (row_id + row_version + changed fields only).
	•	M-MON01-030 [M] Row-delta sync: idempotent per (row_id, row_version); stale row_version → needs_attention with 'refreshed row shown, re-apply your change' flow (server row wins as base, user's change re-applied on top by the user).
Field contract (authoritative copy in SRD-W §3B; identical)
Field
Type
Widget / options
Validation & rules
community
reference(community)
Select
required
organization_name
auto
Read-only from org profile
auto
activity_location
text
Text
required
rows
updatable-grid
Columns: activity (auto-suggest MOB-08, editable), activity_description (auto, editable), objective (auto), start_date (date), end_date (date, auto), status (Planned/Ongoing/Completed), frequency_of_reporting (auto), mov (text, auto), responsible (auto), comments (text)
≥1 row; rows individually updatable post-creation with change history
MON-03 — Programme Transition Tracker
Design decision (from workbook): Web + mobile. The second LIVING TRACKER, seeded from the MOB-18 Transition Road Map exactly as MON-01 is seeded from MOB-08's Action Plan. Rows carry the handover work — what is transferred, to whom, when — and their status evolves in the field, which is why the row update belongs on the handset rather than only in the web grid.
Mobile role: row updates only. The grid itself, and 'Sync from roadmap', stay on the web (manager-invoked, `manage_monitoring`), so the tracker never gains or loses rows without someone asking.
	•	M-MON03-010 [M] My Activities list, per community: transition tracker rows in the device-user's scope, status chip per row; offline-cached via the **inbox** stream on its own `transition_rows` key (contract §7.11 — never on `tracker_rows`, which a pre-phase-34 handset reads with no kind discriminator).
	•	M-MON03-020 [M] Row update sheet: status (from `plan_activity_status`, the same list MON-01 binds), activity date, follow-up action; the planning columns (responsible, timeline) are shown read-only so the worker knows which row they are answering for. Save → row-delta to outbox under `mon03_row_update`.
	•	M-MON03-030 [M] Row-delta sync: identical to M-MON01-030 in every respect — idempotent per (row_id, row_version), stale row_version → needs_attention with the refreshed row shown and the worker's change re-applied on top. Scope-gated and permission-free, since a Field Worker holds no permissions. A delta filed under the wrong tool code names a row that does not exist and is refused `NOT_FOUND`.
Field contract (authoritative copy in SRD-W §3B; identical)
Field
Type
Widget / options
Validation & rules
community
reference(community)
Select
required
rows
updatable-grid
Columns: activity (auto from MOB-18), activity_date (date), status (from `plan_activity_status`), follow_up_action (text), responsible (auto), timeline (auto, month range from MOB-18's `date_range`)
≥1 row; rows individually updatable post-creation with change history
MON-02 — Monitoring & Supervision Checklist
Design decision (from workbook): Web + mobile, per mapped community per project. 13 fixed focus areas each assessed Done / Not done / N/A with observations and follow-up actions. Workbook asks for 'a good unique view page — you decide': designed as a visit report page with a status strip, area-by-area accordion, and follow-up action list (see SRD behaviors).
	•	M-MON02-010 [M] Visit capture: header (community picker, visit date, supervisors) → 13 focus areas as a checklist flow — each area one card: status segmented (Done / Not done / N-A), observations, follow-up action; progress ticks per area.
	•	M-MON02-020 [M] General comments + prepared-by block; Submit → outbox (one-shot submission — visits are not living documents).
	•	M-MON02-030 [M] Visit report read view mirrors the web page: compliance strip + per-area accordion (offline, own visits).
Field contract (authoritative copy in SRD-W §3B; identical)
Field
Type
Widget / options
Validation & rules
community
reference(community)
Select
required
organization_name
auto
Read-only
auto
project_title
auto
From project context
auto
visit_date
date
Date picker
required
supervisors
text
Text (names)
required
focus_areas
fixed-grid(13)
Fixed rows: Community Mobilization Process; Adherence to workplan/Schedule; Participation of target groups (women, youth); Stakeholder engagement & coordination; Communication & messaging accuracy; Visibility/branding of project; Timeliness of activity implementation; Resource use and availability; Challenges encountered; Mitigations; Community feedback captured; Safeguarding/Do No Harm compliance; Documentation and reporting (attendance, photos). Per row: status (Done/Not done/N-A), observations (text), follow_up_action (text)
status required per row
general_comments
longtext
Text area
optional
prepared_by
group
Name + designation
required
reviewed_by
group
Name + designation + date
on review
MON-04 — Attendance Template
Design decision (from workbook): The attendance capture this platform's architecture prototyped (SAD §13): digital capture on web/mobile AND photographed-paper digitization via the assisted-transcription pipeline (vision tier). Header: org, activity title, location, date(s). Rows: attendee details with signature presence.
	•	M-MON04-010 [M] Venue capture: session header (activity, location, dates) then attendee rows via add-card: full name, sex, special-need toggle, community, organization, designation, phone, email; running count badge. **v2 (2026-09-09): the header names the activity the sheet is *for*** — an Action Plan row, a Transition Road Map row, or an activity nobody planned — through the same picker card and the same option list REP-05 uses (`report_activity_source`), writing `activity_source_kind`/`activity_source_id` (W-MON-04-040). The tile lives under **Reporting**, beside the activity report that cites this sheet and the payment sheet validated against it; its tool code stays `MON-04`. v1 remains published, and a record captured under it still validates against it.
	•	M-MON04-020 [M] Duplicate assist: same name+phone within the session flags the new card for confirmation.
	•	M-MON04-030 [M] Paper sheets are photographed and handed in as media (`POST /api/v1/attendance-sheets`, contract §7.7 — outside the sync batch, because a sheet is evidence and not a form answer); transcription and review are web-side — mobile's role ends at the photo (evidence workflow), keeping the review step on a screen large enough to do it honestly. **Handing the sheet in requires no AI tier and no `manage_monitoring`:** parking evidence is not an AI action, so an instance with Tier B off still accepts the photo and a reviewer types it in. Tier B, where present, only replaces the typing (`POST /attendance-extracts/{id}/digitize`); either route ends in the same AttendanceSession as digital capture. v2: the photograph carries the **activity anchor** with it (`activity_source`, `activity_row_id` on step 4), because the worker holding the page is the only person who knows which activity it was signed for — asking a reviewer to guess weeks later would be inventing the answer. **REP-03 gained the same route on 2026-09-10** (M-REP-009, contract §7.14): the physical payment sheet is photographed and handed in the same way, through the same capture screen, to `POST /api/v1/payment-sheets` — and for a stronger version of the same reason, since a page of account numbers is the last thing to transcribe at a venue. v3 (2026-09-10): a sheet is a **bundle of pages**, because the real form runs to continuation sheets — `1.1.9 Dambam WDC Deployment payment Form` is 160 payees over sixteen photographs of one activity. The capture screen therefore takes and **reorders a page list** before parking, and `source_images` carries it; the order it is sent in *is* the page numbering, since the paper's handwritten corner numbers do not reliably match the order it was scanned in. Offline, pages upload independently and the bundle is parked when they have all confirmed — a page that fails to upload is retried without re-shooting the rest — and a page may be **appended** to a bundle already handed in (`POST /api/v1/{attendance,payment}-extracts/{id}/pages`), which is how a device that lost signal after fifteen pages finishes. `source_image` (singular) stays valid for any handset not yet updated.
Field contract (authoritative copy in SRD-W §3B; identical)
Field
Type
Widget / options
Validation & rules
activity_title
text
Text
required
activity_location
text
Text
required
activity_dates
date-range
Date pickers
required
attendees
repeatable-group
Rows: full_name (text: first, middle, last), sex (Male/Female), special_need (checkbox), location_community (text), organization (text), designation (text), phone (NG phone — workbook says Integer; implemented as phone type preserving leading zero), email (email, optional), signature_present (bool; digital capture: signature pad [S] / paper path: from extraction)
≥1 attendee

4. UX Specification
4.1 Navigation map
Login → (first run: server setup) → Home
Home (project context chip · sync banner)
 ├─ Capture  (tool grid, pictogram tiles):
 │    Community Mapping · Stakeholders · Resources · Needs Assessment ·
 │    Prioritization · Problem Tree · Problem Analysis · [Supervisor] Screening ·
 │    Supervision Visit · Attendance · (My Activities → tracker row updates)
 ├─ Communities (list → detail → tool shortcuts scoped to that community)
 ├─ My Work (drafts · pending · synced · needs-attention)
 ├─ My Schedule (DIP, read-only)
 ├─ Organization (profile, read-only)
 └─ Settings (language · sync · app lock · storage · about)
4.2 Interaction standards
	•	M-UI-001 One primary action per screen; bottom-fixed primary button; destructive actions require confirm sheet.
	•	M-UI-002 Wizard pattern (Screening, Prioritization): linear steps, progress dots, per-step validation, summary review before submit, resumable.
	•	M-UI-003 Sectioned-form pattern (Mapping, Assessment): section list with completion ticks; sections open full-screen; save-on-back.
	•	M-UI-004 Add-card pattern for repeatable groups: cards with edit/delete; empty-state illustration + add CTA.
	•	M-UI-005 Status colours: Pending amber, Synced teal, Needs-attention red, Approved green; consistent chips everywhere.
	•	M-UI-006 Offline-forever stance in copy: no 'you are offline' warnings on capture; connectivity mentioned only in the sync banner.
4.3 State management (BLoC inventory)
AuthBloc            session, device binding, app-lock state
ProjectContextBloc  active project, assignments
SyncBloc            connectivity, per-stream cursors, batch push lifecycle, banner state
CommunityListBloc / CommunityCaptureBloc     (MOB-04)
StakeholderBloc     capture + quadrant derivation                (MOB-05)
ResourceMappingBloc                                              (MOB-07)
AssessmentBloc      sectioned capture + on-device scoring        (MOB-09)
PrioritizationWizardBloc                                         (MOB-10)
ProblemTreeBloc / ProblemAnalysisBloc                            (MOB-11/12)
ScreeningWizardBloc                                              (MOB-02, supervisor)
MyWorkBloc          drafts/pending/needs-attention feeds
ScheduleBloc        DIP read-only cache                          (MOB-13 view)
Rule: blocs depend on domain use-cases only; repositories answer reads locally,
commit writes locally; SyncBloc alone talks to the network layer.
4.4 Acceptance criteria style (binding examples)
All M-… requirements are verified in this Given/When/Then style; these two are binding examples the build plan must implement as automated tests:
AC-M-MOB09-A  Scoring parity
  Given the golden fixture assessment payload GF-07 and weight-set v1
  When the on-device ScoringService computes sector scores
  Then results equal the backend golden results byte-for-byte (JSON canonical form)
 
AC-M-SYS-020-A  Offline capture durability
  Given airplane mode and a completed Community Mapping form
  When the app is force-killed and the device rebooted
  Then the submission exists in state 'queued' on next launch and syncs
       exactly once when connectivity returns (server: one row, one client_uuid)
 
AC-M-SYS-004-A  Offline authentication
  Given a device with a completed first login and an access token expired > 24 h ago
  When the app is opened in airplane mode and unlocked with the correct PIN
  Then the user reaches Home with full capture capability and no network error,
       and the token refresh completes silently at next connectivity

5. Data Layer & Sync Contract
5.1 Local schema (SQLCipher)
ref_* tables        states, lgas, wards, settlements, option_lists, scoring_weights (versioned)
projects            the session's assigned projects (M-SYS-010, contract §7.8):
                    id, name, status, states JSON — replaced whole on each reference pull;
                    at least one row exists whenever a session does (M-SYS-007)
form_schemas        code, version, json (from schema stream)
communities         local mirror of project communities (+unsynced own captures)
submissions         id (uuidv7), tool_code, form_version, community_id, payload JSON,
                    state (draft|queued|synced|needs_attention|approved|rejected), server_id,
                    captured_at, seq, geo (lat,lng,acc), created_by
outbox              submission_id, batch_no, attempt_count, last_error
media_index         sha256, path, kind, submission_id, upload_state, bytes
dip_schedule        read-only cache of approved day plans for the user's team
tracker_rows        local mirror of MON-01 rows where user/team responsible;
                    row_id, row_version, fields JSON, pending_delta JSON
sync_cursors        stream → cursor
5.2 Sync behaviours
	•	M-DATA-001 Push: batches ≤ 200, Idempotency-Key = device_id+batch_no; per-record results applied (server_id mapping; rejection reasons stored).
	•	M-DATA-002 Pull: schemas / reference / inbox streams with per-stream cursors; inbox delivers review outcomes (state transitions surface in My Work), DIP schedule updates and **MON-01 tracker rows** (§7.3).
	•	M-DATA-003 Conflict stance: submissions are single-owner until approved; edits after rejection create a new version linked to the original (server keeps history per architecture §7.1).
	•	M-DATA-004 Prefill data (e.g. assessment needs → prioritization wizard) resolves locally; cross-tool references use client_uuid until server_id exists, remapped transparently on sync.
	•	M-DATA-005 Storage budget alerts at 80%; at 100% only new media capture blocks (never form capture).

6. Non-Functional Requirements
Requirement
Criterion
M-NFR-001 Offline durability
P-QA-1 verbatim: 3-day offline work, two battery deaths → 0 records lost, 0 duplicates (instrumented soak test in CI device farm)
M-NFR-002 Devices
Android 8.0 (API 26)+, 2 GB RAM baseline; cold start ≤ 3 s on reference low-end device; 60 fps list scroll at 1k communities
M-NFR-003 Usability
P-QA-4: ≥ 90% unaided task success (household-visit-class form) in pilot; every capture flow completable one-handed
M-NFR-004 Battery
Background sync ≤ 2% battery/day at default schedule
M-NFR-005 Security
SQLCipher AES-256; keystore tokens; app-lock; no PII in logs; certificate pinning to the instance [S]
M-NFR-006 App size
APK ≤ 40 MB; no ads/telemetry SDKs (sovereignty)
M-NFR-007 Testing
Unit tests on domain use-cases & ScoringService (golden fixtures shared with backend); widget tests on wizard/sectioned patterns; integration test of full sync round-trip against a compose test stack

7. Extension: Monitoring & Reporting Components
	•	New mobile tools (expected: supportive supervision, field activity tracking, DIP tally capture, feedback) plug into the same patterns: tool tile → sectioned form or wizard → outbox; their field contracts will be appended per-tool as in §3.
	•	DIP tally capture (Monitoring) will link executions to the cached dip_schedule days — the read-only schedule of M-MOB13 is deliberately the same local table tally capture will reference.
	•	No navigation restructuring anticipated: Capture grid gains tiles; My Work gains their submissions.
8. Traceability
Every M-MOBnn requirement traces to its W-MOBnn field contract (single source in SRD-W §3) and to the architecture: sync behaviours → §7.1 and P-QA-1/2; scoring parity → W-BE-011 shared constants distributed via the schema/reference streams (P-QA-5); device policy → §6.3; review states → §7.5. Build plans generated from this document should cite M-… IDs; IDs are stable across revisions.
