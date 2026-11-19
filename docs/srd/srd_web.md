SMART CoMM-R
Software Requirements Document — Web Application
Django 5 backend serving a React SPA · review, planning, dashboards, administration
Document:  SRD-W (Web) v1.0
Version:  1.1 — Mobilization + Monitoring components (Reporting to be integrated on receipt of its workbook)
Date:  21 July 2026
Prepared by:  Autopsies Forensic Consult Ltd — Engineering
Prepared for:  eHealth Africa / SMART CoMM-R programme
Governing architecture:  SMART CoMM-R — Holistic Software Architecture Document v1.0 (this SRD implements it)
Source of record:  SmartCommr_Mobilization_Component.xlsx (20 sheets) + smart_comm_r_Monitoring_Component.xlsx (5 sheets) — DESIGN CHOICE/DECISIONS columns + reviewer comments
Companion:  SRD-M (Mobile, Flutter) v1.0 — shared data model and API contract

Table of Contents


Right-click and choose “Update Field” in Microsoft Word to populate page numbers.

1. Introduction
1.1 Purpose
This Software Requirements Document specifies the SMART CoMM-R Web Application: a Django 5 backend (the Platform's modular monolith) serving a React single-page application. It covers the Mobilization component in field-level detail, the system-wide capabilities the tools depend on (authentication and RBAC, reference data, organization profile, projects and communities, exports, audit), the complete Django and React engineering requirements, and the extension mechanics under which the Monitoring and Reporting components will be integrated when their form workbooks arrive. It is written to be directly consumable by an implementation planner (human or AI coding agent): every requirement has a stable ID, every form has a field table, every endpoint is named, and acceptance criteria are stated in verifiable form.
1.2 Relationship to the architecture
This SRD implements the SMART CoMM-R Holistic Software Architecture Document v1.0. Architectural decisions are not re-litigated here; they are cited. In particular: the backend is a modular monolith with CI-enforced module boundaries (P-ADR-001); PostgreSQL 16 is the only store, JSONB for form payloads (P-ADR-010); media goes to MinIO via signed URLs (P-ADR-008); the instance is single-tenant (P-ADR-002); the sync API serving the mobile app is specified in the architecture §7.1 and consumed here as-is; and the form engine (P-ADR-004) renders standard capture, with this SRD specifying the bespoke experience layers the DESIGN CHOICE column demands on top of it (organization profile progress, influence–interest matrix, DIP planner, dashboards).
1.3 Conventions
	•	Requirement IDs: W-SYS-nnn (system-wide), W-<TOOL>-nnn (per tool, e.g. W-MOB03-010), W-API-nnn, W-UI-nnn, W-NFR-nnn. Mobile-side requirements are M-… in SRD-M.
	•	MoSCoW priority on every requirement: [M]ust, [S]hould, [C]ould. Unmarked = Must.
	•	'Community' means a community mapped via MOB-04 within a project; nearly every tool is scoped (project, community).
	•	Field tables use the widget vocabulary of the React design system in §7; types map to the Django model spec in §8.
1.4 Users and roles
Role
Web capabilities
Instance Super Admin
First-login onboarding (Government Recognition), reference data, users & roles, settings, integrations
Programme Manager
Projects, all mobilization planning tools, dashboards, exports, form publication
Supervisor / Monitor
Review queues, community & stakeholder registers, competency screening, DIP contribution
Field Worker (CSO)
Mobile capture (SRD-M); web read access to own submissions where granted
Donor / Observer
Read-only dashboards, PII-free by construction

2. System-Wide Functional Requirements
2.1 Authentication, RBAC & onboarding
	•	W-SYS-001 Session auth: short-lived access JWT (15 min) + rotating refresh in an httpOnly cookie; login, logout, password reset by email; account lockout after 10 failed attempts (unlock by admin or 30-min cooldown).
	•	W-SYS-002 RBAC: permissions checked at the service layer (never only in views); roles are permission bundles editable by the Super Admin; geo-scoped assignments (state/LGA/ward/project) constrain list queries and review queues.
	•	W-SYS-003 Onboarding gate: on first authenticated load of a fresh instance, the Super Admin is routed to the Government Recognition form (MOB-03) and cannot navigate elsewhere until organization name is saved (everything else optional).
	•	W-SYS-004 Donor tokens/sessions structurally cannot request PII fields — serializer-level exclusion, not UI hiding.
2.2 Reference data management
Required by MOB-03's design note ('a page in settings that allows us to add items that are finite in nature… to populate drop downs') and consumed platform-wide.
	•	W-SYS-010 Settings → Reference Data: CRUD for these registries: Countries, States, LGAs, Wards, Settlements, Regulatory Authorities, Organizations (external), Health Facilities, plus a generic Option List registry (named list of ordered options with codes) for tool-specific enums.
	•	W-SYS-011 Hierarchy integrity: State → LGA → Ward → Settlement cascade enforced; deactivation (never hard delete once referenced); bulk CSV import with dry-run validation for the geo hierarchy; Nigeria's states/LGAs seeded at install.
	•	W-SYS-012 Every registry entry carries code, name (en), name (ha, optional), active flag, sort order; the mobile app receives registries via the sync reference stream (architecture §7.1).
	•	W-SYS-013 Option-list storage model: two tables serve all vocabularies — OptionList (one row per list) and OptionItem (options). Submissions store item codes, never labels, so labels/translations/order are editable at any time without touching history. **An item code is immutable once created** (not merely once referenced: no reference count was ever computed, so the older rule never ran, and a rename orphans every submission, plan row and cached option catalogue that stores it — retire and re-add instead). **Retire, never delete**: `delete_item` deactivates, because a removed row is invisible to `/sync/reference` — its high-water mark is computed over surviving rows, so removing the newest one makes the server report every device current and suppresses other pending reference changes too. A retired item still ships (with `active: false`) and still resolves a label, so a historical answer reads as words; no picker offers it. **The option list is the validation truth for a bound field's codes** — a published form document carries no `enum` on such a property (rendering contract §5.1), and `FormsEngineService.validate`, `plan_schemas.validate_rows` and `monitoring.rows.apply_row_patch` check against the live list, so an option an admin adds is usable immediately on every surface. Lists whose exact codes server logic compares against (quadrant derivation, scoring weights, GESI buckets, the MOB-19 fixed grid) carry `closed`. A list read only by a **roll-up** does not need `closed` and must not have it — the roll-up is made total instead, keyed by whatever codes the rows hold, so the vocabulary stays editable (`plan_activity_status`, `progress_status`). The exception is a list whose values the *requirement* names and whose display gives each one meaning: `readiness_status` is Yes/Partly/No on a colour-coded donut (W-MOB19-010), so it is `closed` rather than total: relabel and reorder only, no additions or retirements. A list a published document binds cannot be deleted. Every column storing a bound code is sized to `OptionItem.code`.
	•	W-SYS-014 Settings → Reference Data UI: list of vocabularies → item table per list with inline add/edit/reorder (drag), activate/deactivate toggle, bilingual label columns, referenced-count per item, and change audit; registry models (geo hierarchy, authorities, organizations, facilities) get their own CRUD tables in adjacent tabs.
2.3 Projects & community scoping
	•	W-SYS-020 Project CRUD: name, programme type, start/end dates, status, **states covered**; a project owns its mapped communities and every tool instance. (Amended 2026-08-08: `dacr_phase` removed — the DACR phases remain a CoMM-R concept, but nothing in the platform read a per-project phase. See phase-04's decisions log. Amended 2026-08-17: a project now declares the states it covers, at least one, per W-SYS-023. See phase-26's decisions log.)
	•	W-SYS-021 Community registry: created by MOB-04 capture (mobile) or web entry (permission-gated); the community detail page is the hub — **one tab per CoMM-R component**, each opening its own tools: Community Profile · Mobilization (Stakeholders, Matrix, Resources, Needs & Priorities, Problems, Plans — Action/Deployment/Comms/Advocacy/Transition/Sustainability) · Monitoring (MON-01/02/03/04, and Payment sheets for the roles that hold REP-03) · Reports · Activity. Tabs are **routes**, not view state: every tool has its own URL, a section's index redirects to its first tool, and `/communities/:id` redirects to Community Profile. (Revised 2026-08-26. The hub was previously a flat row of ten tabs, seven of them Mobilization tools ranked equal to the Monitoring component — the same shape the project hub carried before it was grouped, and the same fix. The 'Profile' tab is 'Community Profile': plain 'Assessment' would have collided with MOB-09, the Community Needs Assessment, which is one of the tools underneath it.)
	•	W-SYS-022 Every tool submission stores (project_id, community_id) where applicable, creator, timestamps, and workflow state per the architecture's submission state machine. (Amended 2026-08-18: the community anchor may be **deferred** — see W-SYS-026. A record captured against a community that had not yet been approved is stored with a null `community_id` and linked when the community is materialized; it is never stored against a reference that does not resolve.)
	•	W-SYS-023 Project geographic scope: a project declares the states it covers (at least one, chosen at creation and editable afterwards). A community may only be mapped into a project whose declared states include the community's state — enforced in the service on web CRUD and at sync ingest, so a field worker learns of the mistake while still holding the handset. A project with no declared states accepts no communities at all (fail closed). Narrowing the set is permitted even where communities already sit outside it: those records stand, only new mapping is constrained, and the response reports how many now fall outside scope. Approval is never blocked by scope — a mob04 materialization outside the set is recorded and flagged, following the screenings precedent.
	•	W-SYS-024 Project assignment: a user is assigned to zero or more projects, editable from the Users page by a holder of `manage_users` and recorded in the audit trail. Assignment is membership, and deliberately distinct from the geo-scoped assignments of W-SYS-002: those narrow a query and are permissive when absent, whereas an absent project assignment denies (see W-SYS-025). The assigned set, with each project's states, is published to the session at `/auth/token` and `/auth/me` and to the handset on the reference sync stream.
	•	W-SYS-025 Mobile sessions require an assignment: a login carrying a `device_id` is refused with `NO_PROJECT_ASSIGNED` unless the account holds at least one project assignment, and the same check runs on refresh so withdrawing an assignment ends the handset session at the next token rotation rather than at the end of the refresh lifetime. Superusers are not exempt — the check asks which project a capture belongs to, which privilege does not answer. Web sign-in is unaffected, by decision: browser sessions are unchanged by this requirement. A submission pushed against a project the capturer is not assigned to is rejected per record, leaving the rest of the batch to commit.
	•	W-SYS-026 Deferred community references: a handset names a community by the `client_uuid` it minted at capture, and a `Community` row exists only once its MOB-04 is approved (W-SYS-021) — so between capture and review that client_uuid is the only identifier for the community anywhere. A submission whose `community` names an unmaterialized MOB-04 **held on this instance** is therefore accepted with a null anchor and *deferred*, not refused: the client_uuid stays untouched in the payload, and the record is anchored automatically the moment the community is materialized. A `community` value matching no submission on record is a genuinely dangling reference and is still refused, because nulling it silently would file a record against nothing and report success. The back-fill never re-anchors a submission that already has an anchor, never anchors the source MOB-04 to its own community, and can never block an approval: `projects` publishes `community.materialized` and `workflow` subscribes, so a failure there is logged and skipped rather than rolled back — the same guarantee approvals already rely on for outbound webhooks (architecture §6.2, W-BE-001). No migration is required, because the pending reference is already in the payload the device sent. (Added 2026-08-18 after a field report of 2026-08-17: mapping a community and assessing it in the same offline visit was unfileable — both records pushed together, the MOB-04 was accepted and the assessment naming it was refused `UNKNOWN_REFERENCE`, which neither a retry nor the worker could fix. It cost a completed needs assessment.)
2.4 Exports & documents
	•	W-SYS-030 PDF export service (Celery task, WeasyPrint): branded with organization letterhead + logo; used by ToR, competency detail, needs-assessment detail, influence–interest report, matrix, community profile (W-MOB04-050), and list exports where specified.
	•	W-SYS-033 Word (.docx) export: for documents a programme team edits before circulating, rendered from the same context as the PDF so the two cannot disagree. python-docx; no letterhead image (embedding one would mean fetching bytes mid-request — the organization name carries the letterhead). Consumer: the community profile (W-MOB04-050). (Added 2026-08-26.)
	•	W-SYS-031 Tabular export: CSV and XLSX for every list view via a shared export endpoint honouring the active filters; async with download link for > 5,000 rows.
	•	W-SYS-032 JPEG export: matrix visualization exportable to JPEG (server-rendered for fidelity) and PDF.
2.5 Review & audit (inherited)
	•	W-SYS-040 Mobile-captured submissions enter the review workflow (architecture §7.5): supervisors approve/reject/request-redo from scope-filtered queues; only approved records feed official dashboards and downstream auto-population.
	•	W-SYS-041 Append-only audit on every write, review action, export, and login; Audit Explorer for admins.

3. Mobilization Tools — Functional Requirements
Each tool below states its platform split (from the workbook's DESIGN CHOICE column), its behaviour requirements, and its field specification. Where a tool is mobile-captured, the web requirements here cover its list/detail/edit/export surfaces; capture UX lives in SRD-M with the identical field contract.
MOB-01 — Terms of Reference (ToR)
Design choice (from workbook): Web page displaying the Community Mobilizer ToR with in-place edit (permission-gated) and PDF export. Backed by a versioned model, one active ToR per organization (extendable to per-project overrides).
Web-owned tool: capture, list, detail, exports all on web.
	•	W-MOB01-010 [M] Display page renders the ToR in the printed layout
	•	W-MOB01-020 [M] Edit mode permission: manage_tor
	•	W-MOB01-030 [M] PDF export reproduces the display layout with organization letterhead + logo
	•	W-MOB01-040 [M] Version history retained; audit on every edit
Field specification
Field
Type
Widget / options
Validation & rules
position_title
text
Text input
required; default 'Community Mobilizer'
location_state
reference(state)
Select (reference data)
required
location_lga
reference(lga)
Select filtered by state
required
employment_type
enum
Radio: Full-Time | Contract
required
reports_to
text
Text input
required
job_summary
longtext
Rich-text area
required
key_responsibilities
list<text>
Repeatable bullet editor
≥1 entry; seeded with the 6 standard items (House-to-House Mobilization, Tracking Missed Children, Inter-Personal Communication, Routine Immunization, Community Engagement, Disease Surveillance)
qualifications
multi-enum
Checkbox group: SSCE, NCE/OND, HND/BSC, PDG/MSC
≥1 (per sheet comment: multiple-selection)
skill_requirements
longtext
Rich-text area
required
MOB-02 — Core Competency Screening Tool
Design choice (from workbook): Dual-platform. Mobile: supervisor completes a wizard (one section per step) screening a mobilizer, queues offline. Web: same form fillable directly, plus a list view with summary cards, search/filters, per-record detail page, PDF export (detail) and CSV/XLSX export (list).
Captured on both platforms with one field contract; web additionally owns list/detail/exports.
	•	W-MOB02-010 [M] Mobile wizard: 9 steps mirroring sections; progress indicator; per-step validation; resumable draft
	•	W-MOB02-020 [M] Web list: summary cards (total screened, by qualification band, by LGA, by experience band); filters: state/LGA/ward, qualification, language, experience; text search on name/phone
	•	W-MOB02-030 [M] Detail page: sectioned read view; PDF export
	•	W-MOB02-040 [M] Screening record links to (or creates) a Mobilizer person record
	•	W-MOB02-050 [M] Section C also captures the discipline studied (optional, one code from the admin-editable `disciplines` option list); the list filters, counts and exports by it (MOB-02 v3)
Section A Bio-data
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
Section B Location/Base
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
Section C Qualification
Field
Type
Widget / options
Validation & rules
qualifications
multi-enum
Checkboxes: SSCE, NCE/OND, HND/BSC, Post Graduate, Others(+text)
≥1
Section D Trainings attended
Field
Type
Widget / options
Validation & rules
trainings
multi-enum
Checkboxes: Community Mobilization, M&E, Stakeholder Engagement & Management, Program Management, Report Writing & Documentation, Strategic Planning
0..n
Section E Languages
Field
Type
Widget / options
Validation & rules
languages
multi-enum
Checkboxes: Hausa, Igbo, Yoruba, Pidgin English, Fulfulde, English, Others(+text)
≥1
Section F Core skills
Field
Type
Widget / options
Validation & rules
core_skills
multi-enum
Checkboxes: Information Technology, Inter-Personal Communication, Decision Making, Analytical Skills, Problem Solving
0..n
Section G IT skills
Field
Type
Widget / options
Validation & rules
it_skills
multi-enum
Checkboxes: MS Word, MS Excel, MS PowerPoint
0..n
Section H Applications
Field
Type
Widget / options
Validation & rules
applications
multi-enum
Checkboxes: Kobo Collect, COMM-CARE, Survey CTO, ODK, DHIS
0..n
Section I Years of experience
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
Web-owned tool: capture, list, detail, exports all on web.
	•	W-MOB03-010 [M] Onboarding gate: super-admin is routed here on first login until org_name saved
	•	W-MOB03-020 [M] Completion % = supplied elements / 18, shown as progress bar with per-element checklist and 'Provide now' actions
	•	W-MOB03-030 [M] Every element with MOV supports document upload to MinIO via signed URL
	•	W-MOB03-040 [M] Organization Profile page renders all data + compliance bar; mobile shows the same read-only
	•	W-MOB03-050 [M] Reference Data settings CRUD (admin): regulatory authorities, organizations, health facilities, states, LGAs, wards, settlements, countries — powering all dropdowns platform-wide
Field specification
Field
Type
Widget / options
Validation & rules
org_name
text
Text
REQUIRED — the only mandatory field
acronym
text
Text
optional
registration_number
alphanumeric
Text (CAC/State reg.)
optional; pattern-checked
registration_date
date
Date picker
optional
registration_type
enum
Select: Business name, Private company (LTD), Public company (Plc), Ltd/Gte, Incorporated Trustees, LLP, Limited Partnership
optional
board_of_trustees
multi-enum+detail
Multi-select roles (Chairman, Secretary, Trustee Members) + repeatable person rows (name, position, contact)
optional
executive_leadership
multi-enum+detail
Multi-select roles (Legal Adviser, BoT, Board of Directors, ED/CEO, Program Director/Country Lead, CFO) + person rows
optional
governance_documents
multi-enum+upload
Multi-select (Constitution, Memorandum, Articles of Association, CAC Status Report, ToR, DoA Matrix, Code of Conduct/Ethics) each with file upload
optional
organogram
text+upload
Text description + file upload
optional
regulatory_authorities
multi-reference(regulatory_authority)
Multi-select from reference data: CAC, SEC, FRC, NRS, CBN, NDIC, PenCom, …
optional
licenses_permits
multi-enum+upload
Multi-select (CAC Certificate, TIN, TCC, Other+text) each with upload
optional
umbrella_affiliations
text
Text (CSO networks, CON, partners)
optional
scope_of_operation
text
Text (National/State/LGA/Ward)
optional
head_office_address
text
Text area
optional
operational_areas
multi-reference(state,lga,ward)
Cascading multi-select
optional
contact_info
group
Phone, email, website, social media handles
optional; format-validated
thematic_areas
multi-enum
Multi-select: Health, WASH, Humanitarian, Education, Security, Climate/Environment, Others(+text)
optional
target_population
multi-enum
Multi-select: Youth, Women, Children, Rural Communities, PWD
optional
org_logo
image
Logo upload (per resource-mapping sheet comment)
optional; PNG/JPG ≤ 2 MB
MOB-04 — Community Mapping Tool
Design choice (from workbook): Mobile capture form, per project. List view of mapped communities on BOTH mobile and web with detail views; web edits gated by permission (edit_community_mapping).
Mobile-captured (see SRD-M); web owns list view, detail view, permission-gated edit, review, exports.
	•	W-MOB04-010 [M] Community record is THE anchor entity: stakeholders, resources, assessments, and plans all reference it
	•	W-MOB04-020 [M] Mobile + web list views: card list with settlement, ward/LGA, population, accessibility badge, mapped-by, sync status
	•	W-MOB04-030 [M] Web detail: the Community Profile tab carries the **whole** MOB-04 record — geo hierarchy by name, profile fields, accessibility & transport, key structures & institutions, catchment area, priority needs, gatekeepers, CBOs/FBOs — beside one tab per component holding the linked tools (see W-SYS-021). The structures, catchment and priority-needs sections were captured from the first release but rendered nowhere until 2026-08-26.
	•	W-MOB04-050 [M] Community profile document: the record above exported as **PDF or Word** (`?format=pdf|docx`), letterhead-branded, plus an at-a-glance roll-up of the linked tools (stakeholders, resources functional vs not, needs assessed/prioritized, problem tools, plans finalized) computed from **approved records only** (architecture §7.5) and behind the same gate as the on-screen chips, so the document can never state what the screen withheld. Every export audited (W-SYS-030, W-SYS-033, W-DASH-020). (Added 2026-08-26.)
	•	W-MOB04-040 [M] Duplicate guard: warn when same settlement+ward already mapped in the project
Section Community profile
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
Section Key structures & institutions
Field
Type
Widget / options
Validation & rules
structures
repeatable-group
Rows: structure_type (enum: Health Facilities, Traditional Institutions, Religious Institution, Security/Vigilante, Schools, Markets & Days, Financial Institutions), description (text), functional (checkbox), location (text)
0..n rows; text capture per comment
Section Accessibility & transport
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
Section Catchment area
Field
Type
Widget / options
Validation & rules
nearby_communities
text
Text area
optional
Section Gatekeepers & influencers
Field
Type
Widget / options
Validation & rules
influencers
repeatable-group
Rows: name (text), title_role (text), contact (phone, NG-validated), influence_level (enum: High-Influence, Low-Influence per comment) (Amended 2026-08-21: this is a phone number, full stop. The "optional email" was a capability no surface ever offered — `render_blocks` has always declared the field `type="phone", keyboard="phone"`, the web served an unvalidated text box, and every value on the instance is a bare 11-digit number. It is now NG-validated at the web serializer and at sync ingest, the latter through `register_validator` so the rule reaches the mob04/mob05 versions already published without a new one. See phase-26's decisions log.)
0..n
Section CBOs, FBOs & volunteers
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
Section Community priority needs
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
Mobile-captured (see SRD-M); web owns list view, detail view, permission-gated edit, review, exports.
	•	W-MOB05-010 [M] Quadrant auto-derives from influence × interest; reason prompt adapts (Q1 'why they are key', Q2 'why influential', Q3 'why interested', Q4 'observations')
	•	W-MOB05-020 [M] Section C summary (classification → engagement strategy → responsible person) captured per classification as text
	•	W-MOB05-030 [M] Web: stakeholder register per community; quadrant grouping; exportable Influence–Interest Analysis report (PDF) in the sheet's format
Field specification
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
phone
Phone (NG-validated) (Amended 2026-08-21: this is a phone number, full stop. The "optional email" was a capability no surface ever offered — `render_blocks` has always declared the field `type="phone", keyboard="phone"`, the web served an unvalidated text box, and every value on the instance is a bare 11-digit number. It is now NG-validated at the web serializer and at sync ingest, the latter through `register_validator` so the rule reaches the mob04/mob05 versions already published without a new one. See phase-26's decisions log.)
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
MOB-06 — Stakeholder Influence–Interest Matrix
Design choice (from workbook): Web visualization, not a form: 2×2 matrix rendered on the mapped-community detail page from stakeholder records; export to JPEG and PDF.
Web visualization only — no capture form; data derives from linked tools.
	•	W-MOB06-010 [M] Axes: Influence (vertical) × Interest (horizontal); quadrant labels per the analysis tool
	•	W-MOB06-020 [M] Each stakeholder plotted as a chip in its quadrant (name + role tooltip); auto-populated (per comment: 'Selected stakeholders should auto-populate on each column for each quadrant')
	•	W-MOB06-030 [M] Client-side render (SVG) with server-side PDF/JPEG export for consistency
	•	W-MOB06-040 [M] Empty-state guidance when no stakeholders mapped
MOB-07 — Community Resource Mapping
Design choice (from workbook): Mobile form with dropdown of mapped communities for the project; repeatable resource rows; web list view of captured data.
Mobile-captured (see SRD-M); web owns list view, detail view, permission-gated edit, review, exports.
	•	W-MOB07-010 [M] Web list view grouped by community; filter by status/availability; CSV export
	•	W-MOB07-020 [M] Feeds Advocacy & Resource Mobilization auto-population
Field specification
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
MOB-08 — Action Planning Template
Design choice (from workbook): Web form, per mapped community per project. Repeatable activity rows in an editable grid.
Web-owned **grid**: the plan is authored, listed, detailed and exported on web. Since 2026-08-26 a handset may *add one activity to it* (W-MOB08-040) — the handset contributes to the plan, it does not author it.
	•	W-MOB08-010 [M] Grid UX: add/duplicate/reorder rows; inline status chips. Duplicating a row mints a **new** row identity — the copy is a new activity, and the original keeps whatever tracker row links to it.
	•	W-MOB08-020 [M] Feeds Transition Road Map auto-population (activities)
	•	W-MOB08-030 [M] Status roll-up shown on community detail (planned/ongoing/completed counts)
	•	W-MOB08-040 [M] Field capture of a single activity (`mob08_activity`, mode `form`): a field worker adds one activity offline; it passes the ordinary review gate and on approval is appended to the community's Action Plan, carrying its capture provenance. **The plan's publication status is not disturbed** — a FINAL plan gains a row and stays FINAL, because approval is a stronger gate than a manager clicking Finalize, and de-finalizing would cut the community out of MON-01 seeding and MOB-18 prefill over one added activity. A community with no plan yet gets a DRAFT one, so the activity waits for a manager to finalize before it reaches MON-01 (architecture §7.5).
	•	W-MOB08-050 [M] Stable row identity: every plan row (all seven plan tools) carries a server-minted `row_id`. Structural, not content — never a grid column, never exported, never declared in a row schema. It is the identity the living trackers link to (`source_link.plan_row_id`), so renaming an activity no longer orphans its tracker row.
Field specification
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
From org profile; read-only
auto
completed_by
auto+text
Defaults to user; editable
required
activities
repeatable-grid
Columns: activity (text), objective (text), responsible_person_team (text), resources_needed (text), partners_stakeholders (text), timeline (text/date-range), expected_outcome (text), key_indicators (text), status (Planned/Ongoing/Completed), mov (text)
≥1 row
MOB-09 — Community Needs Assessment Tool
Design choice (from workbook): Mobile sectioned form (A–H). Priority needs are DYNAMICALLY suggested: weighted scoring over section answers computes a deficit score per sector; the highest-scoring sector is pre-selected as top priority, user can override. Web: list of assessed communities with detail view; PDF export of detail.
Mobile-captured (see SRD-M); web owns list view, detail view, permission-gated edit, review, exports.
	•	W-MOB09-010 [M] Deficit scoring: negative indicators accumulate weighted points per sector (spec in SRD §Needs-Scoring); top sector pre-selected
	•	W-MOB09-020 [M] Completed-by block: name, organization, designation (text), date (date field)
	•	W-MOB09-030 [M] Web list of assessed communities; detail shows sections + computed scores + final priorities; PDF export
Section A Community profile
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
Section B Health status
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
Section C Sanitation & WASH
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
Section D Education status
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
Section E Socio-economic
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
Section F Food security & livelihood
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
Section G Protection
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
Section H Priority needs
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
Mobile-captured (see SRD-M); web owns list view, detail view, permission-gated edit, review, exports.
	•	W-MOB10-010 [M] Ranking rule: score = impact(High=3,Med=2,Low=1) + actionable(Yes=1) + resources(Available=1); ties broken by impact then assessment sector score
	•	W-MOB10-020 [M] Result screen: ranked needs with badges; saved as the community's prioritized needs list
	•	W-MOB10-030 [M] Wizard UX: one need per screen, three large controls, progress dots (per design note: 'a wizard like form will serve')
Field specification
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
Mobile-captured (see SRD-M); web owns list view, detail view, permission-gated edit, review, exports.
	•	W-MOB11-010 [M] Mobile display: vertical tree visual (effects above, trunk centre, causes below), read-back friendly
	•	W-MOB11-020 [M] Root causes auto-offer into Community Problem Analysis (per its comment: auto-populated)
	•	W-MOB11-030 [M] Web: rendered tree on community detail; PNG/PDF export
Field specification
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
Mobile-captured (see SRD-M); web owns list view, detail view, permission-gated edit, review, exports.
	•	W-MOB12-010 [M] Web list per community with expandable detail rows; filters by category and priority
Field specification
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
Web-owned tool: capture, list, detail, exports all on web.
	•	W-MOB13-010 [M] Planner UX: left rail = days; main pane = day form; place listing as an editable grid tab; validation per day
	•	W-MOB13-020 [M] Approval flow: draft → submitted → approved (sign-offs recorded as audited actions)
	•	W-MOB13-030 [M] Mobile 'My Schedule': team members see their day-by-day plan (read-only), offline-cached
	•	W-MOB13-040 [M] Tally sheet (household visit statuses √/Rx/R/N, children counts, nOPV2/bOPV accountability, revisit strategy, supervisor visits) is explicitly deferred to the Monitoring component — the DIP stores plan targets; execution data will link back to the DIP day
	•	W-MOB13-050 [M] Field-captured day plans (added 2026-09-16, v1.1 amendment): a team files its own day plans from the handset against a DIP header the planner opened on the web (`mob13_day_plan`, one submission = one day; M-MOB13-020). The record enters the standard review queue; on approval it becomes a day row on that header beside the planner's own, marked `source: field`, shown read-only in the planner and left untouched by the planner's day-list save. **Under one header every field user has their own day plans**: one date carries one day per person, beside whatever the planner authored for the team; each field day records who filed it (`captured_by`). Push-time refusals: unknown header, header outside the capturer's scope, the *same person* filing the same date twice on one plan (`DIP_DAY_DATE_TAKEN`). The planner remains the owner of the header, its submit/approve flow and its sign-offs — a plan still cannot be approved without days, and the team's days now count. Amends the "web-owned" design choice above; the web planner is unchanged for plans authored there.
	•	W-MOB13-060 [M] Day outcome — "was this day achieved?" (added 2026-09-17, v1.1 amendment): every DIP day carries an **outcome** recorded by the team after the day (M-MOB13-030) — `achieved` / `partially_achieved` / `not_achieved`, a reason code from the `day_outcome_reasons` option list (required unless achieved; editable in Reference Data), a free comment, who recorded it and when, and an `outcome_version`. Recorded from the handset as a row-delta-style system tool `mob13_day_outcome` (applied inside the sync batch and auto-approved, like W-MON-001 row updates; a stale version is refused with the current row); correctable on the web by anyone holding the planner's edit permission (`PATCH /api/v1/dip/{id}/days/{day_id}/outcome`). Refused on an unapproved plan (`DIP_NOT_APPROVED`) and before the day's date in the instance's local time (`DAY_NOT_REACHED`). Any user in the plan's scope may mark any of its days. Derived and never stored: `not_reported` (date passed, nothing recorded) and `upcoming`. Surfaces: planner day rail and a "Day outcome" card on approved plans; `plan_vs_actual[].implementation_status` and a `days {planned, achieved, partially_achieved, not_achieved, not_reported, upcoming}` block on the campaign dashboard; an "Implementation outcome" block in the DIP Excel after the verbatim form rows; `dip_schedule` days carry `outcome` + `implementation_status`.
	•	W-MOB13-070 [M] Every DIP day belongs to a field user (added 2026-09-19, v1.1 amendment): a day authored in the web planner names the field user it is for (`assigned_to`, chosen from the plan's project members via `GET /api/v1/dip/{id}/assignees`; required per day at save, and a draft with an unassigned day cannot be submitted); a field-captured day belongs to whoever filed it (set by the materializer, never posted). One person may not hold the same date twice on one plan; two people may. The handset shows a day only to its owner (M-MOB13-040 / mobile phase 25), so an unowned day is a day nobody sees — which is why the planner cannot leave it blank. `dip_schedule` and the planner carry `assigned_to: {id, name}` on every day, and `captured_by` becomes an alias of it (it was null on planner days). Rows saved before the rule keep a null owner; the migration backfills field days from their capturer.
Field specification
Field
Type
Widget / options
Validation & rules
round_header
group
IPD/SIPD/Mop-up type + year; state, LGA, ward, team code, settlement head
required
day_plans
repeatable-group(day)
Per day (date): settlement/area name, distance & travel time from take-off, transport (Walk/Motorcycle/Car/Keke napep/Jeep/Boat), settlement profile, scattered_households (Yes/No + household heads list), high_risk (Yes/No), start_point landmark, via/midpoint, end_point landmark, important_places (multi: School—Quranic/Islamic/Nursery/Primary, Market, Mosque, Church, Motor Park, Playground, Water Point, Clinics + details), team_meeting_point, social_event, households_planned (int), vaccine_doses_required (int), vials_given (int), safety_boxes (int)
1..n days
place_listing
repeatable-grid
Rows: day, settlement, school flags (Islamic/Quranic/Nursery/Primary), market (Weekly/Daily/Evening), planned visit timing, number target
0..n
catchment_map
image-upload
Upload/attach catchment-area map image
optional
signatures
group
Team Supervisor, Group Supervisor, WFP — captured as sign-off actions (user + timestamp), not images
on approval
MOB-14 — Community Resource Mobilization Plan
Design choice (from workbook): Web form per mapped community per project.
Web-owned tool: capture, list, detail, exports all on web.
	•	W-MOB14-010 [M] Objectives & stakeholders feed Advocacy & Resource Mobilization auto-population
Field specification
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
rows
repeatable-grid
Columns: goal (text), objectives (text), target_community (text), stakeholder (text), roles_responsibilities (text), mobilization_strategies (multi: Meeting, Community dialogue, Sensitization, Engagement, Advocacy, Communication), activities (text), resources (text), sources_of_resource (text), timeline (text), expected_outcomes (text), sustainability_measures (text)
≥1
MOB-15 — Advocacy & Resource Mobilization
Design choice (from workbook): Web form per community per project. Objective and Target Stakeholder auto-populate from the Community Resource Mobilization Plan (per comments).
Web-owned tool: capture, list, detail, exports all on web.
	•	W-MOB15-010 [M] Auto-populate pickers pull distinct objectives/stakeholders from the community's MOB-14 records
	•	W-MOB15-020 [M] Progress dashboard chip: engagements by status; contributions total
Field specification
Field
Type
Widget / options
Validation & rules
community
reference(community)
Select
required
rows
repeatable-grid
Columns: objective (auto-suggest from MOB-14, editable), target_stakeholder (auto-suggest from MOB-14), type (Government/NGO/Donor organisation/Individual), contact_person (text+phone), method_used (Meeting/Memo/Event/Others+text), date_of_engagement (date), requested_resource (text), progress_status (Pending/Ongoing/Completed), actual_contribution (integer amount / item text), use_of_resource (text), impact_result (text), follow_up_action (text), responsible_person (text), notes (text)
≥1
MOB-16 — Community Deployment Plan
Design choice (from workbook): Web form per community per project.
Web-owned tool: capture, list, detail, exports all on web.
Field specification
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
rows
repeatable-grid
Columns: goal (text), team (text), location (text), activity_schedule (text), resource_allocation (text), engagement_strategy (multi: Meetings, Awareness/Sensitization, Mobilization, Demand Creation, Media engagement, Others+text), training_orientation_needed (text), communication_channels (multi: Radio, Television, SMS, Phone Call, WhatsApp, Community Meeting, Religious Leader, Traditional Leader, Community Health Worker, Door-to-Door, Other+text), monitoring_tools (text), risk_identified (text), risk_mitigation (text), reporting_strategy (text), community_feedback (text), transition_strategy (text)
≥1
MOB-17 — Communication & Dissemination Plan
Design choice (from workbook): Web form per community per project.
Web-owned tool: capture, list, detail, exports all on web.
Field specification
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
activity_title
text
Text
required
activity_dates
date-range
Date pickers
required
rows
repeatable-grid
Columns: objectives (text), target_audiences (text), key_messages (text), languages (multi: English, Hausa, Others+text), channels (multi: Radio, Television, Phone Calls, SMS, WhatsApp, Social Media, Community Meetings, Traditional Leaders, Religious Leaders, Community Health Worker), message_frequency (Daily/Weekly/Monthly/Quarterly/Semi-Annual/Annual), engagement_method (multi: Meetings, Awareness/Sensitization, Mobilization, Demand Creation, Media engagement, Others+text), feedback_mechanisms (text), inclusivity_measures (text), challenges (text), documentation_reporting (text), responsible_person (text)
≥1
MOB-18 — Program Transition Road Map
Design choice (from workbook): Web form per community per project. Activities auto-populate from the Action Planning template (per comment).
Web-owned tool: capture, list, detail, exports all on web.
	•	W-MOB18-010 [M] Timeline renders as a mini Gantt strip per row on the detail view
	•	W-MOB18-020 [M] Field capture of a single activity (`mob18_activity`, mode `form`): a field worker adds one roadmap activity offline; it passes the ordinary review gate and on approval is appended to the community's Transition Road Map, carrying its capture provenance. **The plan's publication status is not disturbed** — a FINAL roadmap gains a row and stays FINAL, for the same reason as W-MOB08-040: approval is a stronger gate than a manager clicking Finalize, and de-finalizing would cut the community out of MON-03's seeding over one added activity. A community with no roadmap yet gets a DRAFT one, so the activity waits for a manager to finalize before it reaches MON-03 (architecture §7.5). The capture carries the timeline as one `date_range` object and the materializer splits it into the grid's `timeline_start`/`timeline_end` columns; it carries no status, because a roadmap row has none. (Added 2026-08-31.)
Field specification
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
program_title
text
Text
required
rows
repeatable-grid
Columns: activity (auto-suggest from MOB-08, editable), description_of_action (text), transition_milestone (text), responsible_persons_team (text), timeline (month-range picker — sheet shows month columns Sep'24–Dec'24)
≥1
MOB-19 — Sustainability Readiness Assessment & Plan
Design choice (from workbook): Web form per community per project. Ten fixed sustainability areas assessed and planned.
Web-owned tool: capture, list, detail, exports all on web.
	•	W-MOB19-010 [M] Readiness summary donut (Yes/Partly/No distribution) on detail view
Field specification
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
text
Text
required
project_closure_date
date
Date picker
required
areas
fixed-grid(10)
Fixed rows: Community Ownership; Leadership & Governance; Funding & Resource Mobilization; Capacity Building; Government Engagement; Partnerships & Networking; Monitoring & Documentation; Resource Management & Maintenance; Community Contribution; Risk Management. Columns per row: readiness_status (Yes/Partly/No), gap_identified (text), milestone (text), strategy_approach (text), responsible_stakeholders (text), resource_support_needed (text), source_of_resource (text), timeline (date/text)
all 10 rows present; readiness required per row
MOB-09 Appendix — Needs deficit scoring specification
The dynamic priority suggestion required by the workbook ('dynamically determine the highest priority need based on the answers from previous sections… add weights… and use it to compute') is specified deterministically so mobile and web compute identical results:
sector_score(sector) = Σ weight(indicator) × deficit(indicator)   — higher = greater need
 
deficit(indicator):
  Yes/No availability questions:      No → 1, Yes → 0    (inverted where Yes is the problem,
                                      e.g. cultural_beliefs_barrier, security_issues, GBV: Yes → 1)
  Functional/Non-functional:          Non-functional → 1, Functional → 0
  Reliable/Unreliable:                Unreliable → 1
  Sanitation ladder:                  Improved 0 · Basic .25 · Limited .5 · Unimproved .75 · Open defecation 1
  water_sources:                      1 if no improved source selected (piped/borehole/protected well/
                                      rainwater/sachet/bottled), else 0
  school_status:                      share of selected statuses that are non-functional classes
 
weights (v1 defaults, editable in Settings → Scoring):
  HEALTH:     hf_available 3 · hf_functional 2 · health_workers_available 2 · access_to_services 2 · common_diseases(≥3 selected) 1
  WASH:       safe_water_available 3 · sanitation_status 2 · water_reliability 2 · waste_disposal_ok 1 · water_sources 2
  EDUCATION:  schools_available 3 · school_status 2 · teachers_available 2 · learning_resources 1
  LIVELIHOOD: food_available 3 · roads_markets_access 2 · vulnerable_households(>10% of population) 2 · economic_activities(Unemployed selected) 1
  PROTECTION: child_protection_concerns 2 · gbv_present 3 · protection_mechanisms 2 · rights_awareness 1 · safety_security 2
 
normalized(sector) = sector_score / max_possible(sector)   → rank sectors desc;
top sector pre-selected as Priority 1; user override requires justification text; both stored.
	•	W-MOB09-040 [M] Scoring weights are instance-configurable (Settings → Scoring) with the defaults above; every stored assessment records the weight-set version used.
	•	W-MOB09-050 [M] Web detail view shows per-sector scores, the suggested ranking, the final ranking, and the override justification when present.

3B. Monitoring Tools — Functional Requirements (v1.1)
The Monitoring component introduces one genuinely new behaviour class: the LIVING TRACKER — documents whose rows are individually updatable after creation (MON-01, MON-03, MON-05), unlike one-shot submissions or versioned plan documents. Requirements below; shared living-tracker semantics first.
	•	W-MON-001 Living-tracker semantics: rows carry stable row_ids; row updates PATCH individual rows; every row update is audited with field diff (who/when/what); trackers have no draft/current split — the document is always live; concurrency at row granularity (row version token), so two users editing different rows never conflict. A row's **coded columns are validated against their live option list on every write door** — the web PATCH, the row-add drawer and the sync delta — and only on values that actually change, so a row holding a code the list no longer offers can always be written back (W-MON-01-050).
	•	W-MON-002 Prefill-and-track pattern: MON-01 seeds/suggests rows from approved MOB-08 activities and MON-03 one row per MOB-18 roadmap activity; **both** carry a 'sync rows' action for activities the source plan gains after the tracker was created. Matching is on the plan row's stable identity (`source_link.plan_row_id`, W-MOB08-050), not its activity text, so a renamed activity is recognised rather than duplicated; rows predating those ids are adopted on first sync. Seeded fields remain editable and the source link is stored for plan-vs-actual views.
Source-mapping note (resolve with eHA): MON-01's workbook comments reference a 'Monitoring Plan template in the Mobilization component'; no sheet by that name exists in the Mobilization workbook. The columns (activity, description, objective, end date, MOV, responsible) map exactly to MOB-08 Action Planning, which this SRD adopts as the prefill source. If a distinct Monitoring Plan tool exists, it slots into the same PrefillService seam without rework.
MON-01 — Implementation Plan Tracker
Design decision (from workbook): Web + mobile. A LIVING TRACKER, not a one-shot form: after recording, updates can be made to each row (status, dates, comments evolve through implementation). Activity, description, objective, end date, frequency of reporting, MOV, and responsible persons auto-populate from the Mobilization component's planning template (source mapping resolved as MOB-08 Action Planning — see integration note).
	•	W-MON-01-010 [M] Living-tracker semantics: row-level updates after initial save; every row update audited (who, when, field diff)
	•	W-MON-01-020 [M] Mobile: field workers update status/comments on assigned activity rows offline; row updates sync as row-scoped deltas
	•	W-MON-01-030 [M] Web: full grid editing; status roll-up chips on community hub
	•	W-MON-01-040 [M] 'Sync from action plan': seeds rows for approved MOB-08 activities not yet tracked — including one a field worker captured (W-MOB08-040). Idempotent, never duplicates. Manager-invoked (`manage_monitoring`), so the tracker never changes under the field team without someone asking.
	•	W-MON-01-050 [M] Coded columns validate against reference data: a row's `status` (all three living trackers) and the dissemination checklist's `priority` are checked against their option list on every write door, refused with `UNKNOWN_OPTION_CODE` addressed to `changes/<column>`, and checked on the **diff** rather than the payload so a stored legacy code stays writable. The row-delta tool codes (`mon01_row_update`, `mon03_row_update`) bypass review, so this is the only thing between the wire and a live row. The status roll-up counts every code the list can emit rather than a fixed triple — it silently dropped the rest. (Added 2026-08-28.)
Field specification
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
MON-02 — Monitoring & Supervision Checklist
Design decision (from workbook): Web + mobile, per mapped community per project. 13 fixed focus areas each assessed Done / Not done / N/A with observations and follow-up actions. Workbook asks for 'a good unique view page — you decide': designed as a visit report page with a status strip, area-by-area accordion, and follow-up action list (see SRD behaviors).
	•	W-MON-02-010 [M] Visit report view page: header (community, date, supervisors) → compliance strip (Done/Not-done/N-A counts as a segmented bar) → accordion per focus area (status chip, observations, follow-up) → open follow-up actions list → prepared/reviewed block
	•	W-MON-02-020 [M] Follow-up actions aggregate into a per-community 'Open follow-ups' list on the hub, checkable when resolved [S]
	•	W-MON-02-030 [M] Visit history: list of visits per community with compliance trend sparkline [S]
Field specification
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
MON-03 — Program Transition Tracker
Design decision (from workbook): Web living tracker. Activity, responsible persons, and timeline auto-populate from the Transition Road Map (MOB-18); tracks execution status and follow-ups against the roadmap.
	•	W-MON-03-010 [M] Prefill: one row seeded per MOB-18 roadmap activity on creation; new roadmap activities offer 'sync rows' action, matched on the roadmap row's stable id with a one-time text-match adoption for rows seeded before those ids existed. The tracker's single `timeline` column carries the roadmap's **whole** month range (`2026-09 – 2026-11`, or one month when the range is one month or only one half was given) — it read only `timeline_start` until phase 34, which halved the plan's own dates once MOB-18 started capturing both (W-MOB18-020). Rendered in the order stored, never reordered. (Amended 2026-08-31.)
	•	W-MON-03-020 [M] Roadmap-vs-actual view: roadmap timeline strip with actual status overlay per activity
	•	W-MON-03-030 [M] Mobile: field workers update a transition row's status, activity date and follow-up action offline; updates sync as row-scoped deltas under `mon03_row_update` and are delivered to the handset on the inbox's own `transition_rows` key (contract §7.11). Scope-gated, permission-free, and the same behaviour class as W-MON-01-020 — one implementation on both sides, parameterised by tracker kind. The grid and 'sync rows' stay web-only and manager-invoked. (Added 2026-08-31, phase 34.)
Field specification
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
rows
updatable-grid
Columns: activity (auto from MOB-18), activity_date (date), status (Planned/Ongoing/Completed), follow_up_action (text), responsible (auto from MOB-18), timeline (auto from MOB-18)
≥1; rows updatable post-creation
MON-04 — Attendance Template
Design decision (from workbook): The attendance capture this platform's architecture prototyped (SAD §13): digital capture on web/mobile AND photographed-paper digitization via the assisted-transcription pipeline (vision tier). Header: org, activity title, location, date(s). Rows: attendee details with signature presence.
	•	W-MON-04-010 [M] Three capture paths: (a) web direct entry grid, (b) mobile row-by-row capture at the venue, (c) photo of a paper sheet → assisted-transcription pipeline (SAD §13: preprocess → VLM strict-JSON extraction → validators → mandatory side-by-side review → commit) — path (c) available on instances with AI Tier B
	•	W-MON-04-020 [M] Committed attendance sessions link as MOV evidence to MON-01 tracker rows and MOB plan activities
	•	W-MON-04-030 [M] Deduplication assist within a session: same name+phone flags a possible duplicate row. On a photographed sheet the session is the **whole bundle** (phase 41), so the same person signing sheet 1 and sheet 5 of a continuation set is flagged — which sixteen separate one-page extracts made structurally impossible.
	•	W-MON-04-040 [M] **The activity anchor** (2026-09-09): every session records which activity it is an attendance sheet *for* — a MOB-08 Action Plan row, a MOB-18 Transition Road Map row, or an unplanned activity — through the same vocabulary REP-05 uses (`report_activity_source`). All three capture paths carry it, including the photographed sheet. A plan row that does not resolve, or resolves in another community, is refused where the capture is made rather than filed against the wrong place. Sessions captured before the anchor existed read as unplanned. This is what lets an Activity Report cite *its* attendance exactly (and print its attendees as a table, W-REP-010) and lets a payment sheet be validated against it (W-REP-013), instead of inferring both from a community and a date window.
Field specification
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
MON-05 — Program Dissemination Checklist
Design decision (from workbook): Web living checklist: 'updates will continue from the display view' — the detail page is the working surface, with inline status/comment editing rather than a separate edit mode.
	•	W-MON-05-010 [M] Display view doubles as the editor: status and comment cells editable inline with immediate save + audit; other columns via row edit sheet
	•	W-MON-05-020 [M] Priority and status filter chips; completion progress bar
Field specification
Field
Type
Widget / options
Validation & rules
organization_name
auto
Read-only
auto
rows
updatable-grid
Columns: dissemination_activity (text), priority (High/Medium/Low), responsible (text), timeline (date), target_audience (text), communication_method (text), mov (text), status (Planned/Ongoing/Completed), comment (text)
≥1; inline-updatable from the display view
MON-04 integration with the assisted-transcription pipeline
	•	W-MON04-100 Paper path: 'Digitize a photographed sheet' action on the attendance list opens the pipeline of SAD §13 — upload → preprocess → VLM strict-JSON extraction with per-cell confidence → deterministic validators (row count vs stated total, NG phone pattern, duplicate name+phone) → mandatory side-by-side review UI (image left, editable rows right, flagged cells highlighted, commit locked until every flag visited) → commit creates the same AttendanceSession + rows as digital capture, with provenance (source image, model tag, reviewer, diff) audited.
	•	W-MON04-101 A photographed sheet is a **bundle of pages** (phase 41), because a CoMM-R register runs to continuation sheets — the payment form this was drawn from is 160 rows over sixteen of them for one activity. One bundle is one extract, one review and **one** AttendanceSession; the alternative recorded sixteen sessions for one two-day deployment, so REP-05 reported `session_count: 16` and printed sixteen rosters. The **page** is the unit of work: one extraction job each, its own state, and re-photographing one page keeps every other page's transcription and the reviewer's visits on it. The review screen shows one continuous grid with a page rail, and focusing a row brings up that row's photograph — a reviewer checking row 137 must not be looking at page 1. The bundle's **serial numbers** are validated within each page and across the page breaks: a page opening out of sequence is a page missing or a page photographed twice, reported differently because the fixes differ. Silent when the form prints no serial column. Pages may be appended to a bundle already handed in (the offline case) and cannot be changed once it is committed or rejected.
	•	W-MON04-110 The paper path renders only on instances with AI Tier B enabled; digital paths are unconditional (graceful degradation per the architecture's optional-AI rule).
	•	W-MON04-120 Committed sessions are linkable as MOV evidence from MON-01 rows and plan activities (evidence picker).

4. Mobilization Dashboards
	•	W-DASH-010 Project overview: communities mapped, assessed, prioritized; stakeholders by quadrant; plans by status (action/deployment/comms/advocacy/transition/sustainability); screening totals.
	•	W-DASH-020 Community drill-down: the tabbed hub of W-SYS-021 with per-tab summary chips (e.g. resources functional vs non-functional; engagements by progress status; sustainability readiness donut).
	•	W-DASH-030 Geographic view [S]: communities plotted by geo-coordinates on a Leaflet map, coloured by accessibility status; clusters at low zoom.
	•	W-DASH-040 All dashboard queries compute from approved records only; an 'operational (unreviewed)' toggle is available to managers, clearly labelled.

5. Django Backend Requirements
5.1 Project layout (modular monolith)
commr/
  config/            # settings (env-driven), urls, asgi/wsgi, celery app
  core/              # shared: base models (UUIDv7 pk, timestamps), pagination, exceptions
  identity/          # users, roles, permissions, geo-scoped assignments, JWT, device binding
  refdata/           # states, lgas, wards, settlements, registries, option lists  (W-SYS-010..012)
  organization/      # org profile + government recognition + compliance progress (MOB-03, MOB-01 ToR)
  projects/          # projects, communities (MOB-04 entity), membership
  mobilization/      # tool models & services: screening, stakeholders, resources, assessments,
                     #   prioritization, problem tree/analysis, plans (MOB-08,13..19)
  forms_engine/      # schema registry, versioning, validation (architecture P-ADR-004)
  workflow/          # submission states, review queues (architecture §7.5)
  syncapi/           # mobile sync endpoints (architecture §7.1) — consumed by SRD-M
  media_svc/         # signed uploads, thumbnails, EXIF strip (MinIO)
  reporting/         # aggregation, facts builder, exports (PDF/XLSX/CSV/JPEG) — extends in Reporting component
  integration/       # public API serializers/token scopes (Middleware seam), webhooks
  audit/             # append-only event stream
  ai_gateway/        # optional profile (architecture Tier A/B) — no mobilization dependency
	•	W-BE-001 Import-linter contracts forbid cross-module model imports; each module exposes services.py as its public interface; CI fails on violation (architecture §5.1).
	•	W-BE-002 All primary keys UUIDv7; created_at/updated_at/created_by on every row; soft-delete only where review history demands it.
5.2 Data model (Mobilization)
Model
Key fields / notes
OptionList
refdata; code (unique, immutable), name, allows_other_text bool, is_system bool — one row per vocabulary (52 seeded from commr_option_lists_seed.json)
OptionItem
refdata; list FK; code (immutable once referenced by any submission — API-enforced), label_en, label_ha, sort_order, active bool (deactivate-not-delete when referenced), is_system bool (relabel-only: scoring/quadrant-critical values)
State / LGA / Ward / Settlement
refdata registries; hierarchy FKs (State→LGA→Ward→Settlement), code, name_en/name_ha, active; Nigeria hierarchy seeded at install; CSV import with dry-run (W-SYS-011)
RegulatoryAuthority / ExternalOrganization / HealthFacility
refdata registries; own attribute columns (contact, type, geo where relevant); full CRUD; deactivate-when-referenced
Organization
singleton per instance; name*, acronym, registration fields, contact JSONB, logo (media ref), compliance JSONB {element→{supplied, mov_media_ids[]}}
ToRDocument
org FK; versioned; position_title, employment_type, reports_to, job_summary, responsibilities JSONB[], qualifications[], skills; is_active
Project
name, programme_type, dates, status
Community
project FK; state/lga/ward FKs; settlement name/FK; population int; accessibility enum; security text; geo point + accuracy; profile JSONB (structures, transport, catchment, priority_needs)
CommunityInfluencer
community FK; name, title_role, contact, influence_level enum
CommunityOrgVolunteer
community FK; org_name, org_type enum, active bool; volunteer_count on Community
MobilizerScreening
person fields (§MOB-02 A–B); qualification[], trainings[], languages[], core_skills[], it_skills[], applications[], experience_band; submission link when mobile-captured
Stakeholder
community FK; person fields; is_primary/secondary/key bools; influence enum, interest enum, quadrant (derived, stored); reason text; engagement_strategies[]; notes
ResourceMappingEntry
community FK; completed_by; rows are child ResourceItem (type_name, available, description, status, location, owner, utilization_plan)
NeedsAssessment
community FK; sections JSONB validated by schema version; sector_scores JSONB; suggested_ranking[]; final_ranking[]; override_justification; weightset_version
NeedPrioritization
assessment FK; items[]: need text, impact enum, actionable bool, resources enum, score, rank
ProblemTree
community FK; core_problem; causes JSONB tree(≤2 levels); effects JSONB tree(≤2 levels)
ProblemAnalysisEntry
community FK; rows: stakeholder_name, reported_problem, root_causes, consequences, category enum, priority enum, proposed_action, responsible, timeline date
DIPlan
project FK; round header fields; status draft/submitted/approved; sign-offs (user, role, ts)
DIPDayPlan
dip FK; date; settlement fields; transport enum; risk flags; landmarks; important_places JSONB; counts (households_planned, doses, vials, safety_boxes)
DIPPlaceListing
dip FK; day FK; place-type flags; timing; target int
ActionPlan / DeploymentPlan / CommsPlan / AdvocacyPlan / ResourceMobilizationPlan / TransitionRoadmap / SustainabilityPlan
community FK each; header fields per §3; rows as JSONB arrays validated against their schema version (grid tools) — sustainability uses fixed 10 areas
ImplementationTracker / TransitionTracker / DisseminationChecklist
living trackers (W-MON-001): header anchors + rows as JSONB array where each row carries row_id, row_version, source_link (prefill provenance); row-diff audit trail table
SupervisionVisit
community FK; visit_date, supervisors; 13 fixed focus-area rows (status enum done/not_done/na, observations, follow_up) as JSONB; prepared/reviewed blocks; open follow-ups derived
AttendanceSession / AttendanceRow
session header (activity, location, dates) relational; attendee rows relational (queried for dedup + evidence links); source enum (web/mobile/paper_extraction); extraction provenance FK (AttendanceExtract, SAD §13) when paper path
Design rule: Grid-style plan rows live as schema-validated JSONB (architecture hybrid model) — migration-free when eHA adjusts columns; anchor/query fields (community, status, dates) are relational columns or generated columns.
5.3 API surface (DRF)
REST, versioned under /api/v1/; OpenAPI 3.1 schema auto-generated (drf-spectacular) — the React typed client and the Integration Middleware's adapter both consume it. Representative endpoints (CRUD implies GET list/POST + GET/PATCH/DELETE detail with permission gates):
Endpoint
Purpose
POST /api/v1/auth/token · /refresh · /logout
Session issuance & rotation
CRUD /api/v1/refdata/{states|lgas|wards|settlements|registries|option-lists}
Reference data (admin); read for all authenticated
GET/PATCH /api/v1/organization/profile
Org profile incl. compliance JSONB; PATCH per-element supply
POST /api/v1/media/uploads
Signed-URL issuance (MOVs, logo, DIP maps)
CRUD /api/v1/projects · /projects/{id}/communities
Projects & community registry; a project's `state_ids` are its declared coverage (W-SYS-023)
CRUD /api/v1/identity/users · /roles · /permissions
User & role administration (manage_users / manage_roles)
GET/PUT /api/v1/identity/users/{id}/projects
Project assignment (W-SYS-024); PUT replaces the whole set, empty stands the user down
CRUD /api/v1/communities/{id}/stakeholders
Stakeholder register (quadrant derived server-side)
GET /api/v1/communities/{id}/stakeholder-matrix?format=json|jpeg|pdf
Matrix data / exports (W-SYS-032)
CRUD /api/v1/communities/{id}/{resources|needs-assessments|prioritizations|problem-trees|problem-analyses}
Mobile-captured tools: list/detail/edit (permission) + review actions
CRUD /api/v1/communities/{id}/plans/{action|deployment|comms|advocacy|resource-mobilization|transition|sustainability}
Web plan tools
GET /api/v1/plans/advocacy/prefill?community={id}
Distinct objectives/stakeholders from MOB-14 (auto-population)
GET /api/v1/plans/transition/prefill?community={id}
Activities from MOB-08
CRUD /api/v1/dip · /dip/{id}/days · /dip/{id}/places · POST /dip/{id}/submit · /approve
DIP planner + approval sign-offs
CRUD /api/v1/screenings
Competency screening (web capture + mobile-synced records)
GET/PATCH /api/v1/tor
ToR document; GET /tor/export.pdf
POST /api/v1/exports/{resource}?format=csv|xlsx|pdf
Filter-honouring exports (async > 5k rows)
GET /api/v1/dashboards/mobilization/{project}
Aggregates for §4 (approved-only unless operational flag)
CRUD /api/v1/communities/{id}/trackers/{implementation|transition} · PATCH …/rows/{row_id}
Living trackers with row-scoped updates (W-MON-001/002)
CRUD /api/v1/communities/{id}/supervision-visits
MON-02 visits + visit-report view data
CRUD /api/v1/attendance-sessions · POST /attendance-extracts · …/{id}/commit
MON-04 digital + paper digitization pipeline (SAD §13)
CRUD /api/v1/dissemination-checklists · PATCH …/rows/{row_id}
MON-05 inline-updatable checklist
(existing) /api/v1/sync/*
Mobile sync streams per architecture §7.1 — contract in SRD-M §5
5.4 Services & jobs
	•	W-BE-010 QuadrantService: derives stakeholder quadrant on save; recomputes matrix cache per community.
	•	W-BE-011 ScoringService: implements the MOB-09 scoring spec; pure function, unit-tested against a golden fixture set; shared constants exported to mobile via the schema/reference stream so both platforms agree.
	•	W-BE-012 PrefillService: MOB-14→MOB-15 and MOB-08→MOB-18 auto-population queries (distinct, approved-only).
	•	W-BE-013 ExportService (Celery): WeasyPrint PDF from Django templates; openpyxl XLSX; Pillow/WeasyPrint JPEG for the matrix; export audit events.
	•	W-BE-014 CompletionService: Government Recognition compliance % from the 18-element checklist; recompute on profile PATCH.
	•	W-BE-016 PlanService document semantics: the plan grid is written **wholesale**, so every save carries a plan-level `version` token and a mismatch is refused with `STALE_PLAN_VERSION` (409) carrying the current server document to merge from — plan documents are not field-mergeable (FR-W-030). `finalize` is a **one-way publish** and `reopen` the one-way un-publish; a save that sends neither leaves publication state untouched. A write that leaves a plan FINAL must re-validate its rows, so a finalized plan can never hold rows that did not pass the gate.
	•	W-BE-015 Serving React: Django serves the built SPA (WhiteNoise static + catch-all template route); /api/* and /admin/* excluded; CSRF-exempt JWT API with SameSite cookies for refresh.

6. React Frontend Requirements
6.1 Stack & structure
React 18 + TypeScript + Vite · TanStack Query (server state) · React Router v6
openapi-typescript generated client (from DRF schema) — no hand-written fetch types
Design system: Tailwind + shadcn/ui-derived component library, tokens below
src/
  app/            routes, providers, guards (role/permission)
  features/       one folder per tool (mob03-org, mob04-communities, …) — mirrors backend modules
  components/     shared: DataTable, SummaryCards, FilterBar, WizardShell, RepeatableGrid,
                  EntityPicker (reference data), GeoPointInput, FileDrop(MOV), ExportMenu, MatrixChart
  lib/            api client, auth, query keys, permissions hook
6.2 Design system & UX standards
	•	W-UI-001 Tokens: navy #21295C primary, deep #065A82, teal #1C7293 accents, gold #F4A742 highlights; 8-pt spacing; Inter/system font; WCAG AA contrast.
	•	W-UI-002 List-view pattern (used by screening, communities, resources, assessments, problem analyses, plans): SummaryCards row → FilterBar (search + facet filters + saved views [S]) → DataTable (server pagination/sort) → ExportMenu; row click → detail route.
	•	W-UI-003 Detail-page pattern: header (title, badges, actions incl. Export PDF) → sectioned read view mirroring the form's sections → activity/audit strip.
	•	W-UI-004 RepeatableGrid pattern for plan tools: spreadsheet-like editing (keyboard nav, add/duplicate/delete rows, column validation, autosave draft every 10 s), optimized for the 12–15-column plan grids. **Autosave never changes publication state** and never strips a row's identity: it echoes each row's `row_id` and the document `version`, and a conflict re-bases the editor on the server's rows rather than overwriting them.
	•	W-UI-005 Forms: react-hook-form + zod schemas generated from the field contracts; inline validation; dirty-state guard; server-error mapping to fields.
	•	W-UI-006 Permission-driven navigation: routes and actions render only when the session grants them (donor sees dashboards only).
6.3 Screen inventory (Mobilization)
Screen
Route
Key requirements
Onboarding / Government Recognition
/onboarding
18-element checklist layout, per-element supply panel with MOV FileDrop, sticky compliance progress bar (W-SYS-003, MOB-03)
Organization Profile
/organization
Profile render + compliance bar + 'Provide now' actions; logo upload
Reference Data Settings
/settings/reference-data
Registry tabs; CRUD tables; CSV import wizard with dry-run report
Scoring Settings
/settings/scoring
MOB-09 weight editor with preview against a sample assessment
ToR
/tor
Document render + edit mode + PDF export (MOB-01)
Users & Roles
/settings/users · /settings/roles
User invite/edit, role assignment, project assignment (W-SYS-024) — a user with no project is badged "No mobile access" (W-SYS-025)
Projects
/projects · /projects/:id
Project CRUD incl. the required "States covered" picker (W-SYS-023) + overview dashboard (§4)
Communities
/projects/:id/communities · /communities/:id
List (cards+table) · component-tabbed hub: Community Profile (+ PDF/Word export) / Mobilization (Stakeholders+Matrix, Resources, Needs, Problems, Plans) / Monitoring / Reports / Activity
Stakeholders tab
…/stakeholders
Register table, quadrant filter, add/edit (web permission), Influence–Interest report export
Matrix
…/matrix
MatrixChart 2×2 SVG, chips per stakeholder, JPEG/PDF export (MOB-06)
Competency Screening
/screenings · /screenings/:id
List with summary cards & filters; web capture form (sectioned); detail + PDF (MOB-02)
Needs Assessment views
…/needs
Assessed list; detail with sector scores, suggested vs final ranking, override justification; PDF (MOB-09)
Prioritization result
…/needs/prioritization
Ranked list view fed by mobile wizard output (MOB-10)
Problem views
…/problems
Problem tree render (SVG) + analysis table with filters (MOB-11/12)
Plan tools
…/plans/*
One route per plan; RepeatableGrid capture; detail views; Transition gantt strips; Sustainability donut (MOB-08, 14–19)
DIP Planner
/projects/:id/dip/:dipId
Left rail day list · day form · place-listing grid tab · map upload · submit/approve bar (MOB-13)
Review Queues
/review
Scope-filtered submission queues with approve/reject/redo (W-SYS-040)
Dashboards
/dashboards
§4 widgets; approved-only default

7. Non-Functional Requirements
Requirement
Criterion
W-NFR-001 Performance
List endpoints p95 < 500 ms at 10k rows (server pagination); dashboard aggregates p95 < 1.5 s; SPA route-level code splitting, initial bundle < 300 KB gz
W-NFR-002 Concurrency
Absorb the architecture's P-QA-8 sync burst without web degradation beyond 2× latency
W-NFR-003 Security
Per architecture §9.1; plus: upload MIME/type/size validation, signed URLs ≤ 15 min, CSP, rate-limited auth endpoints
W-NFR-004 Accessibility
WCAG 2.1 AA on all capture and review screens; full keyboard support in RepeatableGrid
W-NFR-005 i18n
UI strings externalized (en now, ha-ready); reference data bilingual fields honoured
W-NFR-006 Auditability
P-QA-7 provenance: any dashboard number → contributing approved records in ≤ 5 min via Audit Explorer
W-NFR-007 Testing
Backend: pytest, ≥ 85% on services (ScoringService 100% branch); import-linter in CI; Frontend: vitest + Testing Library on shared components; Playwright happy-paths for the 6 core flows
W-NFR-008 Deployability
No new containers beyond the architecture's compose profile; SPA built in CI and baked into the Django image

8. Extension: Monitoring & Reporting Components
The Monitoring and Reporting workbooks will arrive later and this SRD will be revised (v1.1, v1.2) rather than replaced. The extension mechanics are fixed now so nothing built for Mobilization needs rework:
	•	New tools follow the same encoding: DESIGN CHOICE → platform split; field tables; W-<TOOL>-nnn requirements; models as relational-anchor + schema-validated JSONB rows; endpoints under /api/v1/… mirroring §5.3 patterns.
	•	Known forward links already stubbed: DIP tally-sheet execution data (Monitoring) will link to DIPDayPlan; supportive-supervision and field-activity tools will reference Community and DIP entities; Reporting-component templates will consume the reporting module's facts builder (architecture §7.3).
	•	The community hub gains Monitoring and Reports tabs; the dashboard gains monitoring widgets. *Superseded 2026-08-26:* navigation was restructured after all — ten flat tabs became one tab per component (W-SYS-021). The tools did not move; their rank did.
9. Traceability
Tool → primary requirements → architecture anchors: every MOB-nn section above traces to P-ADR-004 (forms as configuration) and §7.5 (review) where mobile-captured; MOB-03 → W-SYS-003/010 → architecture §6.2 Identity/refdata; MOB-06/09 computations → W-BE-010/011 with shared-constant distribution via the sync schema stream (P-QA-5); exports → W-SYS-030..032 → reporting module. The PRD and build plans should cite requirement IDs from this document; IDs are stable across revisions.

Appendix A — Option List Inventory (Reference Data seed)
Every dropdown/multi-select in the workbook, extracted from cell comments and embedded enumerations, consolidated as the seed content of the Option List registry (W-SYS-010). The machine-readable companion commr_option_lists_seed.json ships with this SRD and loads as a Django data migration. Lists marked 'Other' expect a free-text companion field. Hierarchical registries (Countries, States, LGAs, Wards, Settlements, Regulatory Authorities, Organizations, Health Facilities) are separate models — Nigeria's geo hierarchy seeds at install; the regulatory-authority seed values appear below.
Option list (code)
Used by
Options
yes_no
many
Yes · No
sex
MOB-05, MON-04
Male · Female
age_category
MOB-05
18-24 years · 25-34 years · 35-44 years · 45-54 years · 55-64 years · 65+ years
employment_type
MOB-01
Full-Time · Contract
qualifications  (+other text)
MOB-01, MOB-02
SSCE · NCE/OND · HND/BSC · Post Graduate (PDG/MSC) · Others
trainings
MOB-02
Community Mobilization · Monitoring and Evaluation · Stakeholder Engagement & Management · Program Management · Report Writing and Documentation · Strategic Planning
languages_spoken  (+other text)
MOB-02
Hausa · Igbo · Yoruba · Pidgin English · Fulfulde · English · Others
core_skills
MOB-02
Information Technology · Inter-Personal Communication · Decision Making · Analytical Skills · Problem Solving Skills
it_skills
MOB-02
MS Word · MS Excel · MS PowerPoint
data_applications
MOB-02
Kobo Collect · COMM-CARE · Survey CTO · ODK · DHIS
experience_band
MOB-02
1-5 Years · 5-10 Years · 10-15 Years · 15-20 Years
registration_type
MOB-03
Business name · Private company (LTD) · Public company (Plc) · Company limited by Guarantee (Ltd/Gte) · Incorporated Trustees · Limited Liability Partnership (LLP) · Limited Partnership
board_roles
MOB-03
Chairman of the Board · Secretary of the Board · Trustee Member
executive_roles
MOB-03
Legal Adviser · Board of Trustees (BoT) · Board of Directors · Executive Director/CEO · Program Director/Country Lead · Chief Finance Officer
governance_documents
MOB-03
Constitution · Memorandum · Articles of Association · CAC Status Report · Terms of Reference (ToR) · Delegation of Authority Matrix (DoA) · Code of Conduct/Ethics
regulatory_authorities_seed  [registry seed]
MOB-03
Corporate Affairs Commission (CAC) · Securities and Exchange Commission (SEC) · Financial Reporting Council of Nigeria (FRC) · Nigeria Revenue Service (NRS) · Central Bank of Nigeria (CBN) · NDIC · National Pension Commission (PenCom) · State Ministry of Justice (SMoJ)
licenses_permits  (+other text)
MOB-03
CAC Certificate of Incorporation/Status Report · Tax Identification Number (TIN) · Tax Clearance Certificate (TCC) · Other
thematic_areas  (+other text)
MOB-03
Health · WASH · Humanitarian · Education · Security · Climate/Environment · Others
target_population
MOB-03
Youth · Women · Children · Rural Communities · People with Disabilities (PWD)
accessibility_status
MOB-04
Hard to reach · Easy access · Accessible · Riverine
structure_type
MOB-04
Health Facilities · Traditional Institutions · Religious Institution · Security Agent/Vigilante group · Schools · Markets & Days · Financial Institutions
influencer_influence_level
MOB-04
High-Influence · Low-Influence
community_org_type
MOB-04
CBO · FBO
priority_sectors  (+other text)
MOB-04, MOB-09
Health · Education · WASH · Livelihoods · Protection · Others
influence_level
MOB-05
High · Low
interest_level
MOB-05
High · Low
engagement_strategy  (+other text)
MOB-05, MOB-16, MOB-17
Meetings · Awareness/Sensitization · Mobilization · Demand Creation · Media engagement · Others
resource_functional_status
MOB-07
Functional · Non-Functional
plan_activity_status
MOB-08, MON-01, MON-03, MON-05
Planned · Ongoing · Completed
common_diseases
MOB-09
Malaria · Tuberculosis · HIV/AIDS · Cholera · Lassa Fever · Measles · Yellow Fever · Meningitis · Hepatitis
facility_functionality
MOB-09
Functional · Non-functional
sanitation_status
MOB-09
Improved sanitation · Basic sanitation · Limited sanitation · Unimproved sanitation · Open defecation
water_sources  (+other text)
MOB-09
Piped water · Borehole · Protected well · Unprotected well · Spring · Rainwater · Vendor water · Sachet water · Bottled water · Surface water · Other
water_reliability
MOB-09
Reliable · Unreliable
school_status
MOB-09
Functional · Partially Functional · Non-Functional · Closed Temporarily · Closed Permanently · Under Construction · Under Renovation/Rehabilitation · Relocated · Damaged by Disaster/Conflict
economic_activities  (+other text)
MOB-09
Agriculture (Crop Farming) · Livestock · Fishing · Trading · Salaried Employment · Skilled Labour/Artisan · Small Business · Mining · Oil & Gas · Unemployed · Other
food_sources
MOB-09
Own Crop Production · Own Livestock Production · Fishing/Aquaculture · Hunting/Gathering · Purchased from Market · Food Assistance/Relief Support · School Feeding Programme · Gifts
impact_level
MOB-10
Low · Medium · High
actionable
MOB-10
Yes · No
resource_availability
MOB-10
Available · Need
problem_category
MOB-12
Social · Institutional · Technical
priority_level
MOB-12, MON-05
High · Medium · Low
dip_round_type
MOB-13
IPD · SIPD · Mop-up
transport_type
MOB-13
Walk · Motorcycle · Car · Keke napep · Jeep · Boat
important_places
MOB-13
School - Quranic · School - Islamic · School - Nursery · School - Primary · Market · Mosque · Church · Motor Park · Playground · Water Point · Private Clinic · Government Clinic
market_frequency
MOB-13
Weekly · Daily · Evening
mobilization_strategies
MOB-14
Meeting · Community dialogue · Sensitization · Engagement · Advocacy · Communication
advocacy_stakeholder_type
MOB-15
Government · NGO · Donor organisation · Individual
advocacy_method  (+other text)
MOB-15
Meeting · Memo · Event · Others
progress_status
MOB-15
Pending · Ongoing · Completed
communication_channels  (+other text)
MOB-16, MOB-17
Radio · Television · SMS/Text Messages · Phone Calls · WhatsApp · Social Media · Community Meetings · Traditional Leaders · Religious Leaders · Community Health Worker · Door-to-Door Mobilization · Other
message_frequency
MOB-17
Daily · Weekly · Monthly · Quarterly · Semi-Annual · Annual
comms_languages  (+other text)
MOB-17
English · Hausa · Others
readiness_status
MOB-19
Yes · Partly · No
sustainability_areas  [fixed rows]
MOB-19
Community Ownership · Leadership & Governance · Funding & Resource Mobilization · Capacity Building · Government Engagement · Partnerships & Networking · Monitoring & Documentation · Resource Management & Maintenance · Community Contribution · Risk Management
supervision_status
MON-02
Done · Not done · Not applicable
supervision_focus_areas  [fixed rows]
MON-02
Community Mobilization Process · Adherence to workplan/Schedule · Participation of target groups (women, youth, etc.) · Stakeholder engagement & coordination · Communication & messaging accuracy · Visibility/branding of project · Timeliness of activity implementation · Resource use and availability · Challenges encountered · Mitigations · Community feedback captured · Safeguarding/Do No Harm compliance · Documentation and reporting (attendance, photos)
Governance: Instance admins may extend or relabel options (bilingual labels supported per W-SYS-012); codes are immutable once referenced by submissions, so historical data always resolves. Mobile receives the same lists via the reference sync stream — pickers are offline-complete (M-SYS-011).
