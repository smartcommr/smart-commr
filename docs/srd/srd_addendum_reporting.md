SMART CoMM-R
SRD & FRD Addendum — Reporting Component
Completes the requirement set to v1.2 · applies to SRD-W/SRD-M/FRD-W/FRD-M v1.1
Document:  ADD-REP v1.0 (elevates the four v1.1 documents to v1.2 jointly) · amended v1.3 on 3 September 2026 — field-captured REP-01/02/05 (W-REP-008..011, M-REP-005..007, FR-W-073..075, FR-M-052/053), source *Reporting Component_WORKING.xlsx* (3 sheets: Weekly, Monthly, Activity) · amended v1.4 on 6 September 2026 — REP-01/REP-02 generated as roll-ups of the approved Activity Reports (W-REP-012, FR-W-076); Open Item 2 closed · amended **v1.5** on 9 September 2026 — REP-03 gains a field leg validated against the activity's attendance (W-REP-013, M-REP-008, FR-M-054), and an attendance sheet names the activity it is a sheet *for* (W-MON-04-040), which is what an Activity Report cites as its MOV and prints as a table · amended **v1.6** on 10 September 2026 — REP-03 gains a **paper** leg: the physical sheet is photographed at the venue and transcribed by finance, with Tier-B assistance, against the same attendance control (W-REP-014, M-REP-009, FR-M-055) · amended **v1.7** on 10 September 2026 — a photographed sheet is a **bundle of pages**, because the real form runs to continuation sheets: `1.1.9 Dambam WDC Deployment payment Form` is 160 payees over sixteen of them for one activity. One bundle is one record (W-REP-014 and W-MON04-100 amended, W-MON-04-030 extended across the bundle, M-REP-009 / M-MON04-030 amended) · amended **v1.8** on 15 September 2026 — an Activity Report cites **both** of an activity's signed sheets: a finalized REP-03 payment sheet joins the attendance session in the MOV picker and prints its payees and its photographed pages (W-REP-015), with W-REP-006's masking suspended for that surface by explicit decision and its audit class retained (W-REP-015.1) · amended **v1.9** on 16 September 2026 — both signed sheets export to Excel in eHA's supplied payment template, as the committed record and as the transcription under review, the latter watermarked as uncommitted (W-REP-016, W-REP-016.1)
Date:  23 July 2026 (v1.3: 3 September 2026 · v1.4: 6 September 2026 · v1.5: 9 September 2026 · v1.6: 10 September 2026)
Prepared by:  Autopsies Forensic Consult Ltd — Engineering
Source of record:  Reporting_Component.xlsx (7 sheets; reviewer comments)
Governing architecture:  Holistic SAD v1.0 — §7.3 report drafting, §13 attendance pipeline, Integration seam
Usage with Claude Code:  Load alongside the four v1.1 documents; ID ranges W-REP/M-REP and FR-W-07x/FR-M-05x are the reserved extensions

Table of Contents


Right-click → Update Field in Word for page numbers.

1. Component Analysis — Two Classes, One Lifecycle
The Reporting workbook contains two fundamentally different kinds of artifact, and the incorporation depends on keeping them distinct:
	•	NARRATIVE REPORT TEMPLATES (REP-01 Weekly, REP-02 Monthly, REP-04 Handover, REP-05 Activity Report): documents whose figures are prefilled deterministically from platform data and whose prose sections are drafted by the local LLM under the architecture's facts-grounded contract (SAD §7.3), then edited and approved by a human. These are the Reports Studio's content. v1.3: REP-01, REP-02 and REP-05 are also **captured in the field** (M-REP-005..007) — a field officer's report arrives as a Studio instance whose prose is the officer's own words and whose figures are compared with the facts; the lifecycle, the post-check and the approval gates are identical (W-REP-008).
	•	FIELD EXECUTION CAPTURE (REP-06 Non-Compliance/Redo, REP-07 Tally Sheet): not reports at all — campaign data capture that FEEDS reports. The tally sheet is exactly the execution data the DIP specification deferred; it belongs on mobile, linked to DIP days, entering the standard offline→sync→review pipeline. Recommendation adopted: these two are mobile capture tools.
	•	OPERATIONAL RECORD (REP-03 Payment Sheet): prefilled from attendance sessions; financial PII; restricted role access. v1.5: **also captured in the field** (M-REP-008) — a field officer files who they paid and the server validates the sheet against the attendance for that activity: every payee must be on it, and there may not be more payees than attendees (W-REP-013). Finance still owns the sheet, the masking and the export; what changed is where a sheet can start.
1.1 The report lifecycle (binds every narrative template)
template selected + period/scope chosen
  → FACTS ASSEMBLY (deterministic SQL per template; versioned facts document)   — Reporting Engine
  → PREFILL (tables, headers, computed blocks e.g. GESI)                        — from facts
  → AI DRAFT of prose sections (optional; Tier A; facts-only guardrails)        — AI Gateway
  → HUMAN EDIT in the Reports Studio (facts panel side-by-side)
  → NUMERIC POST-CHECK (every numeral in prose must exist in facts)
  → APPROVE / SIGN-OFF (audited; ai_drafted flag, model tag, facts version)
  → official pool · PDF export (letterhead+logo) · DHIS2 facts where mapped
Instances without the AI tier: identical flow, prose sections start empty — human-written.
1.2 Facts-source mapping (what prefills what)
Template element
Deterministic source
Locations covered / basic info
Communities with approved activity in period; project & org profile
Activities tables
MON-01 tracker rows (activity, dates, status, location) updated in period
Participants & GESI counts
AttendanceRow aggregates: total, by sex, special_need vs not — per linked session
Planned target vs achieved
MOB-08 / DIP day targets vs approved REP-07 tally aggregates
Community feedback / challenges
MON-02 supervision rows (feedback, challenges, mitigations) + MON-01 comments
Handover deliverables
MON-03 transition tracker completed activities
MOV / photos
Attendance sessions + media store evidence links
Payment rows
Committed attendance session attendees (name, designation)
Architecture payoff: Every source above already exists in the v1.1 data model. The Reporting component adds no new capture on web — it adds the facts builders, four templates, and two mobile capture tools. This is the facts-document infrastructure the SAD's AI-drafting flow (§7.3) already required; it is built once and serves both AI and non-AI instances.

2. SRD-W Additions (Web)
	•	W-REP-001 Reports Studio: template gallery (Weekly, Monthly, Activity, Handover) → instance list per template with state chips (drafting / in review / approved) → editor with facts panel side-by-side; prose sections show 'Draft with AI' when Tier A is enabled, empty rich-text otherwise.
	•	W-REP-002 Facts builders: one versioned SQL set per template (mapping table §1.2); facts documents stored immutable on the report instance; regeneration creates a new facts version with a visible diff.
	•	W-REP-003 Numeric post-check: on save of any AI-drafted section, every numeral must occur in the facts document, else the sentence is flagged inline; approval blocked while flags remain unresolved (edit or justify-and-override, audited).
	•	W-REP-004 Approval/sign-off: template-specific gates — Monthly sign-off block; Handover dual acknowledgement (both signatories) then immutable; all sign-offs are audited actions, not images.
	•	W-REP-005 Prefilled-value edits require justification text (targets, achieved figures, GESI counts) — the deterministic value is retained alongside for provenance.
	•	W-REP-006 Payment Sheet: manage_payments permission gates the tool; account numbers masked outside the role; NUBAN 10-digit validation; every view and export audited (financial-PII class). v1.5: a sheet **filed from the field** cannot be finalized until its payees have been checked against the activity's attendance (W-REP-013) — the masking, the audit class and the export gate are unchanged.
	•	W-REP-007 Tally & Non-Compliance web surfaces: review queues (standard workflow), per-DIP-day detail views with cross-check panels (vials arithmetic, immunized ≤ u5), and campaign aggregates feeding dashboards and DHIS2 mapping.
	•	W-REP-007.1 Tally report (v1.10, 2026-09-19): approved tallies consolidated over a filter — state, LGA, ward, team, one field user, a date range — in the blocks of eHA's paper OPV tally sheet (totals, marks by site, zero-dose bands, vaccine accountability, surveillance, the Revisit Strategy block, sign-offs), one row per tally, and an Excel in the paper's geometry: the 10×10 household grid with the derived mark beside each number when the filter resolves to one tally, the summary blocks plus Tallies / Households / Sites / Revisits (NC-1) sheets otherwise. Approved-only; audited; scoped through the DIP day.
	•	W-REP-008 Field-report ingest and ownership (v1.3): a `rep01_weekly` / `rep02_monthly` / `rep05_activity` record accepted on the sync batch becomes a ReportInstance (source = field, state = in_review) in the same transaction — prose sections marked field-authored with the submitted text retained; header figures (budget, GESI counts, status, location) recorded as justified prefill overrides; the author's grid rows kept as field grids that never ground prose numerals; the activity anchored to a MON-01 row, a MON-03 row or an unplanned title (exactly one). The submission is reviewed only in the Studio: the generic queue hides it, its state mirrors the report's (claimed on first edit/comment, approved with the report), a pre-approval correction (`supersedes`) retires the earlier report. Community is required for the activity report and optional for weekly/monthly; a deferred community links when it materializes.
	•	W-REP-009 Field-report list and review (v1.3): a Field Reports view listing submitters with community/LGA/state, period, state, facts state and comment count; filters by template, report state, state → LGA → community, submitter, week / week range / month / month range / year / custom dates (all period filters are overlaps); geo-scoped, paginated; submitter and community facets. Reviewers may edit sections (provenance `edited_after_submission`) and leave comments (per report or per section; soft-deletable by their author); every action audited.
	•	W-REP-010 Exports (v1.3): approved reports render to Word (.docx) as well as PDF with letterhead (logo + organization), project, period, approval stamp and page numbering; the Field Reports view exports a selection or a filter as a zip of one .docx per **approved** report (unapproved rows skipped and counted), through the export-job machinery. v1.5: a cited **attendance session** prints its attendees as a table (#, full name, sex, designation, organization, phone, signature) under its line in the Means of verification section, in Word and in PDF — a line saying a sheet exists verifies nothing; the people who were there is the evidence. The roster travels on the immutable facts document, so an export does not depend on who pressed it.
	•	W-REP-012 Roll-up generation (v1.4): a web-authored REP-01 Weekly or REP-02 Monthly is **generated over the period's approved Activity Reports** (REP-05, filed from the field or authored in the Studio — never an AI synthesis) for a scope of the whole project, one state, one LGA, chosen communities, or one field officer (combinable with any geography); the three geographic keys are mutually exclusive and every id resolves through the owning module or is refused (`NOT_FOUND`); a human scope label is written once at creation and printed in lists, the editor and the export letterhead. The facts document carries the digest (one entry per report: community, officer, period, status, the figures as reviewed, plain-text sections), the sums over it (activities reported/completed, ₦ budgeted/spent, GESI participants derived from the officers' 2×2), the communities covered and the communities in scope that filed nothing; the Monthly additionally carries the month's approved Weekly reports whose scope meets its own as narrative context. Campaign figures (DIP targets vs tally) are not part of the roll-up. A **source preview** reports, before creation, how many approved activity reports the scope and period match, how many are still in review and which communities have reported; the editor shows how many activity reports were approved after the facts were built so the author regenerates. Every list labels a report's source (generated · filed from the field · AI synthesis). The Activity Report is the first card in the Reports Studio.
	•	W-REP-013 REP-03's field leg, held on attendance (v1.5): a `rep03_payment` record filed from a handset becomes a payment sheet whose payees are **validated against the attendance for the activity it names** — every payee must be on that attendance sheet, and the sheet may not pay more people than attended. A payee is matched on normalised name + phone digits, else on a normalised name carried by exactly one unclaimed attendee; an ambiguous name is refused rather than guessed, and each attendee backs at most one payee row. A sheet whose attendance has not arrived is **held** (`awaiting_attendance`) and checked when the session commits; a sheet the attendance does not account for is **rejected, naming the rows**, and kept with its reasons. The sheet is reviewed in the payments tool, never in the generic review queue — bank details must not pass in front of reviewers who are not finance, and a record must not be approvable from two screens. Finalizing requires `draft`; the officer who filed a sheet gains no read of it; every creation and flip is audited in the financial-PII class (W-REP-006) and no audit row quotes an account number.
	•	W-REP-014 REP-03's paper leg (v1.6): the physical payment sheet — the page people actually signed for their money — is **photographed at the venue** and becomes a `PaymentExtract`, which finance transcribes beside the image and commits as an ordinary `PaymentSheet` (`source = paper`). Tier B may propose the rows; **the reviewer is the only defence and the commit is server-locked until every row and every flagged cell has been visited** (P-ADR-007). Two deterministic cross-checks carry the weight confidence cannot, because the placeholder VLM reports full confidence on cells it reads wrong: the payee **count** and the **naira total** printed on the page, the latter being the only check that catches an amount misread in a row that is otherwise valid in every way. NUBAN and NG-phone shape, in-sheet duplicates, and payees absent from the activity's attendance are flagged per row; a missing name or amount is refused outright. Committing runs W-REP-013's matcher unchanged — a paper route must not be a way around the attendance control — so the sheet lands `draft`, `rejected` with the rows named, or **held** until its attendance arrives. Handing the photograph in needs neither `manage_payments` nor an AI tier and grants no read; everything after it is finance-only, masked outside the role, and audited in the financial-PII class (W-REP-006).

	•	**v1.7 — a photographed sheet is a bundle of pages, not a page.** A real disbursement runs to continuation sheets: the form this was drawn from, `1.1.9 Dambam WDC Deployment payment Form` (Bauchi/Dambam, 17–18/10/2025), is **160 payees over sixteen photographs of one activity**, each page re-copying the same header by hand, with `S/No` running unbroken 1 → 160 and **no total printed on any page**. So an extract holds many pages and **one bundle is one `PaymentSheet`, matched once**. This was not cosmetic: sixteen extracts meant sixteen sheets for one disbursement, and since a sheet is matched against an attendance session no other sheet has claimed, the first took the activity's one session and the remaining fifteen were held in `awaiting_attendance` for ever — 150 people unpayable by the route built to pay them. Three consequences. **The page is the unit of work**: one vision job per page (a model asked for 160 rows in one response is being asked for the answer most likely to be truncated), its own state, and re-photographing page 7 of sixteen costs page 7 alone while the reviewer's corrections on the other fifteen survive. **The serial numbers become the completeness check**, and on this form they are the *only* one, since the two totals v1.6 rests on are absent: a page opening out of sequence is a page missing (its payees unpaid) or a page shot twice (its payees paid twice), and the two are reported differently because they need different actions. **The checks that matter span pages** — the same payee and account on sheet 3 and sheet 11 is now visible, which sixteen separate extracts made structurally impossible. The form's **Gender** column is read as well and reaches the committed row; until v1.7 the column contract had no `sex`, so a sheet held for attendance that had not arrived discarded the one GESI datum printed on the page.
	•	**W-REP-015 Both signed sheets reach the Activity Report (v1.8).** An activity leaves two pieces of signed paper — the register people put their names on to say they were there, and the sheet they put their names on for their money — and REP-05 cites both. A **finalized** `PaymentSheet` anchored to the activity is offered in the MOV picker beside its attendance session, pre-selected on the same anchor (W-MON-04-040), and a cited sheet prints its payees as a table under its line in Means of verification, in Word and in PDF, beside the photographed pages it was transcribed from — the twin of what W-REP-010 v1.5 does for the attendance roster. Only `finalized` is offered: a `draft` is still being corrected, `awaiting_attendance` has not passed the W-REP-013 control and `rejected` failed it, so the review gate (SAD §7.5) admits none of the three. The payee table travels on the immutable facts document, so an export does not depend on who pressed it.

	•	**W-REP-015.1 The masking rule does not apply inside a report, and this is a deliberate override.** The payee table prints **in full and unmasked** — full name, sex, designation, phone, account name, account number, bank, amount, signature — to every reader of the report, and W-REP-006's "account numbers masked outside the role" and W-REP-013's "bank details must not pass in front of reviewers who are not finance" are **suspended for this surface** by an explicit product decision taken on 15 September 2026. Three consequences are accepted rather than mitigated, and are written here because none of them is reversible by a later code change alone: (a) `ReportFacts` is immutable by design, so an account number written into a facts version is kept for the life of that version and can only be superseded, never redacted; (b) the report detail payload already carries the whole facts document to the SPA, so the payee rows reach every reader of the report, not only the evidence endpoint; (c) `manage_payments` ceases to be the sole boundary for bank details, since `manage_reports` now reaches the same data. What is **retained** is the other half of W-REP-006: every view of a payment sheet as report evidence and every export of a report citing one is audited in the financial-PII class, and **no audit row quotes an account number or a phone number**.
	•	**W-REP-016 The digitized sheets export as Excel (v1.9).** Both of an activity's signed sheets export to `.xlsx`, in **both** of the states worth exporting: the **committed** records (an `AttendanceSession`, a `PaymentSheet`) and the **transcription under review** (an `AttendanceExtract`, a `PaymentExtract`). The layout is eHA's own *Payment template*, followed closely — a gutter column, the title at D3, a medium-ruled header box of label/value rows naming Organization, Activity Title, Activity Location and Activity Date(s), then a thin-ruled grid whose first column is `SN` — and the attendance register borrows the same geometry, since the supplied template covers the payment sheet only. Two columns are added that the template does not print, and only two: **Gender**, because the real eHA form prints it and W-REP-014 v1.7 put `sex` in the payment contract for exactly that GESI datum; and **Status**, because FR-W-071's alternate flow requires an excluded payee stay on the sheet *with their reason* rather than vanish from it. Every export is audited — the payment ones in the financial-PII class (W-REP-006), the register as a PII read (W-SYS-002).

	•	**W-REP-016.1 A transcription export announces that it is not the record.** An extract export is unreviewed data leaving the platform, which the review gate (SAD §7.5) keeps out of every dashboard, prefill and report. It is allowed out as a file a reviewer asked for — checking 160 rows against sixteen photographs is work people do in a spreadsheet, and refusing would push them to retype it — on three conditions: the workbook's first row is a **DRAFT TRANSCRIPTION — NOT COMMITTED** warning repeated in its footer; every row carries the **page** it was read from and any **flag** still open, tinted, so a row can be traced back to the photograph that produced it; and the payment transcription requires `manage_payments`, writing account numbers in full because a masked NUBAN cannot be checked against a photograph. The naira total on a payment transcription is summed from the transcribed cells, never from the header's printed total — the two disagreeing is the check, not an error to hide.
	•	W-REP-011 AI over field reports (v1.3, Tier A only): a Project Synthesis Report template whose facts document is the digest of the approved field reports in scope plus the platform facts, drafted section by section (or all at once) under the same guardrails and post-check; and an "enhanced narrative" of one field report — the officer's text expanded into prose grounded in the facts — kept beside, never over, the author's sections, numeric-checked, exportable as a variant once approved.
REP-01 — Weekly Reporting Template
Design decision: Web report template: facts prefilled deterministically for the selected week; short prose sections optionally AI-drafted (facts-grounded, SAD §7.3); human edits and approves. v1.4: the web-generated weekly is a **roll-up of the week's approved Activity Reports** in the chosen scope (W-REP-012) — the prefill sources below read accordingly; the field-filed weekly (M-REP-005) is unchanged.
Field specification
Field
Type
Widget / prefill source
Validation & rules
period_week
date-range
Week picker
required; drives all facts queries
locations_covered
prefill+editable
Auto: communities of the approved activity reports in scope (v1.4)
editable
summary_of_activities
prose
AI-draftable from facts (v1.4: the digest of approved activity reports — one entry per report with community, officer, status and reviewed figures)
human-approved
planned_target
prose (v1.4)
The team's own words; the deterministic half is `activities.*` (reported, completed), `budget.*` (₦ budgeted, spent, variance) and `participants.*` (GESI, summed from the activity reports), plus the `activities.rows` grid — one row per report
editable with justification if changed
target_achieved
prose (v1.4)
The team's own words against the sums above; DIP targets and tally actuals are no longer part of the weekly (they cannot follow a community, LGA or officer scope) and live on the campaign dashboard
editable with justification if changed
community_feedback
prose
AI-draftable from supervision-visit feedback rows
human-approved
successes
prose
AI-draftable
human-approved
mov
evidence-links
Picker: attendance sessions, media, supervision visits
≥0
challenges
prose
AI-draftable from MON-02 challenges + MON-01 comments
human-approved
recommendations_next_week
prose
AI-draftable
human-approved
prepared_by
auto+text
Session user
required
REP-02 — Monthly Narrative Report
Design decision: The flagship narrative template (the architecture's report-drafting flow was designed around exactly this document): org logo header, basic info, activities table prefilled, performance target-vs-achieved, and five prose sections (introduction, outcomes, challenges, lessons learned, recommendations) drafted by the local LLM from the facts document and edited/approved by a human. v1.4: the web-generated monthly is a **roll-up of the month's approved Activity Reports** for its scope (W-REP-012), and its facts carry the month's approved Weekly reports as narrative context (chosen over "digest the weeklies": one provenance hop for every figure, no gap when a week was never generated, no ISO week straddling a month end).
Field specification
Field
Type
Widget / prefill source
Validation & rules
basic_info
group
Program name, reporting month, location, prepared by, submission date
prefill from project/session; editable
introduction
prose
AI-draftable overview of the month
human-approved
activities_table
prefill-grid
Rows auto from the month's approved activity reports (v1.4): activity, date, location, status, participants as reviewed, the officer's overview as description; editable
≥0 rows
program_performance
prefill-grid
Indicator rows summed from the month's approved activity reports (v1.4): activities reported / completed, participants reached / female / male / with a special need, ₦ budgeted / spent, then one row per activity — the achieved side deterministic, the target the author's to set with a justification
editable with justification
outcomes
prose
AI-draftable
human-approved
challenges
prose
AI-draftable
human-approved
lessons_learned
prose
AI-draftable
human-approved
recommendations_next_steps
prose
AI-draftable
human-approved
photos_materials
evidence-links
Media picker: photos, flyers, attendance sheets
≥0
sign_off
group
Name, role, signature (sign-off action), date
approval gate
REP-03 — Payment Sheet
Design decision: Operational record: participant payment disbursement for an activity. Name and designation auto-populate from the linked attendance session (per comments). Contains financial PII (bank details) — restricted role access.

v1.5 — the field leg (W-REP-013, M-REP-008). A sheet may also be **filed from a handset**, where nobody has picked a session: it names its activity with the same anchor MON-04 v2 uses (`activity_source` + `activity_row_id`, or an unplanned title) and the server finds the attendance itself. Three outcomes, and the middle one is the reason the status vocabulary grew:

	•	the attendance is here and accounts for every payee → the sheet is a `draft` with each row linked to the attendee it pays;
	•	the attendance has not arrived yet → the sheet is held as `awaiting_attendance` and checked automatically when the session commits (refusing would cost the worker a re-file for something that resolves itself in minutes);
	•	the attendance is here and does not account for the payees → the record is **rejected, naming the rows**, and the worker reads why in their outcomes.

A payee is matched on normalised name + phone digits first, then on a normalised name alone when exactly one unclaimed attendee carries it; an ambiguous name is refused rather than guessed. Each attendee backs at most one payee row. A rejected sheet is kept with its reasons so finance sees the verdict; `revalidate` re-runs the check by hand.

v1.6 — the paper leg (W-REP-014, M-REP-009). A **third** route, and the one the paper actually takes: the signed sheet is photographed at the venue and finance transcribes it beside the image, with Tier B proposing the rows where the tier is on. The commit is locked until every row and every flagged cell has been checked against the photograph, and the sheet's own printed totals — the payee count and the naira total — are read as cross-checks, because the naira total is the only thing that catches an amount misread in a row that is valid in every other respect. Committing then runs the same matcher above, so the paper route reaches the same three outcomes and is not a way around the attendance control. The committed sheet carries `source = paper`.

v1.7 — the paper leg carries **bundles**. Sixteen photographs of one register are one extract, one review and one sheet; the serial numbers printed down the first column are what says a page is missing, since the real form prints neither of the totals v1.6 leans on.

v1.8 — the finalized sheet **leaves finance** and is citable as report evidence (W-REP-015). A disbursement record that no report can point at makes the Activity Report claim an activity happened while the strongest proof that it did — the paper people signed for their money — stays in a tool most readers cannot open. So a finalized sheet joins the MOV picker beside its attendance session, pre-selected on the same activity anchor, and prints its payees and its photographed pages. The rows print **unmasked**, which suspends W-REP-006's masking for this one surface by explicit decision; W-REP-015.1 states what that costs and what is kept.
Field specification
Field
Type
Widget / prefill source
Validation & rules
attendance_session
reference(attendance_session)
Select committed session (web); resolved from the activity anchor (field)
required for a web sheet; **null while a field sheet is held**, then set to the session it matched
activity_header
auto
Title, location, dates from the session
auto
activity_source / activity_row_id
enum + reference
The activity anchor (`report_activity_source`), as MON-04 v2 and REP-05
required from the field; how a held sheet finds its attendance
status
enum
`awaiting_attendance` · `draft` · `rejected` · `finalized`
forward-only, with one exception: a rejected sheet a re-check finds clean reopens to `draft` (its submission stays rejected)
source
enum
`web` · `field` · `paper`
provenance, never eligibility. `paper` is distinct from `field`: there is no submission behind it to mirror a verdict onto, and a reviewer's eye stood between the page and the record
validation
auto
The verdict: counts, the session matched, and the unmatched payees by name and position
written on every check; never quotes a bank detail
rows
prefill-grid
One row per attendee (name, designation auto from session; **as typed** on a field sheet, with the attendee linked by id): phone, account_name (text), account_number (integer, NUBAN 10-digit), bank_name (text), amount (integer ₦), signature_present
account fields required per paid row **before finalizing**; not required on push, so a worker who does not hold the bank details can still file who was paid
REP-04 — Program Handover Form
Design decision: Transition-phase closure document: key handover objectives (prose), deliverables grid prefilled from the Transition Tracker (MON-03) / Roadmap (MOB-18), acknowledgement sign-offs.
Field specification
Field
Type
Widget / prefill source
Validation & rules
key_objectives
prose
AI-draftable from transition roadmap milestones
human-approved
deliverables
prefill-grid
Rows: deliverable (auto-suggest from MON-03 completed activities), responsible_person, receiving_institution (text), handover_date (date), notes
≥1
acknowledgement
group
Handing-over + receiving signatories (sign-off actions with name/designation/date)
both required to finalize
REP-05 — Activity Reporting Template
Design decision: Per-activity report: header prefilled from the tracker activity, budget vs spent, prose sections AI-draftable, and a GESI (Gender Equality & Social Inclusion) participants block computed from attendance rows — the attendance sex and special-need fields exist precisely to feed this.
Field specification
Field
Type
Widget / prefill source
Validation & rules
activity
reference(tracker_row)
Select MON-01 activity
required; prefills header
header
auto+editable
Title/number, start/end dates, LGA, ward, status, reporting period
prefill
amount_budgeted
integer
₦
≥0
amount_spent
integer
₦
≥0; variance shown
intro_overview
prose
AI-draftable
human-approved
activity_brief
prose
AI-draftable (objectives, target, strategies)
human-approved
results_accomplishments
prose
AI-draftable from facts
human-approved
challenges_mitigation
prose
AI-draftable
human-approved
lessons_recommendations
prose
AI-draftable
human-approved
gesi_block
computed
Participants from linked attendance sessions: total, by sex, disability-inclusion vs non-disability counts
computed; editable with justification
Data model & endpoint additions
MODELS  ReportInstance(template, period, scope, state, facts JSONB versioned, body sections JSONB,
          ai_drafted flags, model_tag, approvals[]) · PaymentSheet(+rows relational, PII class) ·
          TallySheet(dip_day FK, households JSONB, counters, accountability, visits) ·
          NonComplianceRecord(dip_day FK, rows JSONB, revisit aggregates)
ENDPOINTS  CRUD /api/v1/reports/{template} · POST …/{id}/facts · …/draft-section · …/approve
           CRUD /api/v1/payment-sheets (role-gated) · GET prefill?session={id}
           CRUD /api/v1/tallies · /non-compliance (mobile-synced; review actions)
           GET /api/v1/dashboards/campaign/{project} (tally aggregates)

3. SRD-M Additions (Mobile)
Two capture tools reach mobile — the recommendation the workbook invited. Both link to the team's DIP day, enter the standard offline→sync→review pipeline, and are optimized for capture-while-walking.
REP-06 — Non-Compliance / Child Absent Redo Form
Design decision: FIELD EXECUTION CAPTURE, not a report (the 'reverse of the tally sheet'): revisit tracking for child-absent and non-compliant households during IPDs. Mobile capture by teams during/after campaign days, linked to the DIP day; web review + aggregation into reports.
Field contract
Field
Type
Widget / prefill source
Validation & rules
dip_day
reference(dip_day)
Select from my team's DIP schedule
required
implementation_date
date
Date
required
rows
repeatable-group
Per household: settlement (text/ref), household_number (text), head_name (text), location_street (text), children_absent_count (int), children_noncompliant_count (int), reason_code (option list — codes TBC with eHA), revisited (Yes/No), revisit_date (date), children_immunized_on_revisit (int), children_not_immunized (int), who_intervened (text)
≥1
REP-07 — House-to-House Tally Sheet (OPV)
Design decision: THE campaign execution capture the DIP section deferred — now specified. Mobile-first numeric capture per team per day: household-by-household under-5 counts and immunized counts, out-of-house immunizations, zero-dose, AFP/guinea-worm surveillance signals, vaccine accountability, supervisor visit log, revisit summary. Links to the DIPDayPlan; the digital equivalent replaces the 1–100 paper grid with an incremental counter UX.
Field contract
Field
Type
Widget / prefill source
Validation & rules
dip_day
reference(dip_day)
Select from my team's schedule
required
identifiers
auto+text
State/LGA/settlement/team from DIP; vaccinator, recorder names; first/last household landmark (text)
required
households
counter-sequence
Per household (auto-numbered): children_u5 (int stepper), children_immunized (int stepper ≤ children_u5)
≥1; running totals live
out_of_house
counters
Children immunized on streets/parks/schools/water points/social events
≥0
zero_dose
counters
0–11 months and 12–59 months zero-dose immunized
≥0
surveillance
group
AFP cases seen (int), guinea worm seen in 12 months (Yes/No)
required
vaccine_accountability
group
nOPV2 & bOPV: vials received, used, returned unused (ints; used+returned ≤ received)
required
supervisor_visits
repeatable
Visit: household number at meet/leave, supervisor name, time (sign-off style)
0..n
revisit_summary
computed+editable
Child-absent & non-compliance households identified / revisited-resolved / pending (auto from REP-06 where linked; editable)
computed
sign_offs
group
Team supervisor, VWS, WFP, settlement head — recorded as review actions on approval
on review
REP-07 v2 field contract delta (2026-09-19, phase 47). `households[]` items gain `zero_dose_0_11`, `zero_dose_12_59`, `children_absent`, `children_noncompliant` (int steppers), `head_name`, `location_street` (text, once a child was missed), `absent_reason_code` (`child_absent_reason_codes`), `noncompliance_reason_code` (`noncompliance_reason_codes`), `reason_other`; `children_immunized` carries `constraints.max_field = children_u5`. New `out_of_house_sites[]` {n, site_type (`out_of_house_site_types`), children_immunized} — one card per site, counter sequence. New `revisits[]` {household_number, revisited, revisit_date, children_immunized_on_revisit, children_not_immunized, who_intervened_code (`revisit_intervener_codes`), who_intervened} — the same-day revisit outcomes, each naming a household the tally flagged. New `day_summary` (computed, rule `rep07_day_summary_v1`; the server ignores it). `out_of_house`, `zero_dose` and `revisit_summary` leave the document — the server derives them on approval, and every reader of the v1 shape is unchanged. Cross-checks add ZERO_DOSE_EXCEEDS_IMMUNIZED, MISSED_EXCEEDS_UNIMMUNIZED, MISSED_REASON_REQUIRED, UNKNOWN_SITE_TYPE, REVISIT_UNKNOWN_HOUSEHOLD. The server derives a NonComplianceRecord from the flagged cards (so REP-06 aggregates, the revisit summary and the DHIS2 seam are unchanged) and stamps `team_code` and `field_user` (the DIP day's owner) on the tally for the report's filters. REP-06 v2: the revisit tool — rows gain `origin_tally_household_n`, the reason splits into `absent_reason_code` / `noncompliance_reason_code`, `who_intervened_code`; a household flagged on the tally and revisited through REP-06 the next day is ONE household in every count.
	•	M-REP-001 Tally counter UX: one household per card; two large steppers (children U5, immunized — capped at U5); swipe advances and auto-numbers; persistent running-totals bar; end-of-day sections (out-of-house counters, zero-dose, surveillance, vaccine accountability with live vials arithmetic).
	•	M-REP-002 Cross-check validation on device mirrors server: immunized ≤ u5 per household; used + returned ≤ received per vaccine; totals recompute live; violations block submit with plain-language messages.
	•	M-REP-003 Non-compliance rows offer 'revisit due' amber flags (same/next-day rule); revisit fields unlock when revisited = Yes.
	•	M-REP-004 Both tools appear on the Capture grid only when the user's team has an approved DIP day (context-gated tiles).
	•	M-REP-010 The campaign day as a workspace (REP-07 v2, 2026-09-19): the household card carries zero-dose 0–11 / 12–59 and children absent / non-compliant steppers, with the NC-1 reason and head of household unfolding on the card once a child was missed; out-of-house immunization is a second counter sequence of sites (one card per motor park, school, water point…, site type + children immunized); same-day revisits ride the tally; the derived mark (√ R N Rx —) shows on the card; a Day summary tile computes the paper's totals from the draft before one Submit. REP-06 becomes the revisit tool, prefilled from the device's own tally for the day.
	•	M-REP-005 Weekly Field Report (REP-01, `rep01_weekly`, v1.3): a project-level tool (community optional) with a one-tap ISO-week period (`date_range` appearance `week`, stored as Monday..Sunday), free-text locations covered, and the workbook's nine narrative rows; prepared-by is the session user. Never DIP-gated.
	•	M-REP-006 Monthly Narrative Report (REP-02, `rep02_monthly`, v1.3): ten sections — basic information (single `month`, location, prepared-by name/role prefilled from the session user), introduction, activities (card list: activity, date, location, participants, description), targets vs achievement (card list) with notes, outcomes, challenges, lessons, recommendations, materials named in text, and a name/role/date sign-off (never a signature image).
	•	M-REP-007 Activity Report (REP-05, `rep05_activity`, v1.3): community required; the activity comes from the community's Action Plan (a cached MON-01 row), its Transition Road Map (a cached MON-03 row) or nowhere — a picker card over the local plan rows fills the title, dates and status and writes `activity_source_id`, which skip logic clears when the activity is unplanned; ₦ budgeted/spent; the GESI 2×2 with a device-computed total the server re-derives; next steps (activity, DRI, timeline). LGA and ward are derived from the community on the server.
	•	M-REP-008 Payment Sheet (REP-03, `rep03_payment`, v1.5): community required and already known to the server; the activity comes from the same picker M-REP-007 uses (a cached MON-01 or MON-03 row, or an unplanned title) writing `activity_source_kind`/`activity_source_id`; then a card list of payees (full name required, designation, phone, account name, 10-digit NUBAN, bank, ₦ amount, signature present). Bank details are **optional on the handset** — finance completes them on the web — and the account number and amount are blocked on the device by the same rules the server applies. Where this device also captured the attendance for that activity, a card offers to **copy its people** (name, designation, phone, signature) into the empty payee list, which is what makes the server's match succeed rather than fail on a spelling. The device does not attempt the subset check itself: it holds only its own captures, and the sheet is checked against the server's committed session.
	•	M-REP-009 Paper payment sheet (REP-03, v1.6): a card in the payment tool — "Paid on a paper sheet?" — photographs the signed sheet and hands it in (`POST /api/v1/payment-sheets`, contract §7.14), instead of typing the payees. Mobile's role ends at the photograph, for the same reason it does on an attendance sheet and more so: a page of account numbers is not something to transcribe at a venue on a 5-inch screen. The activity and the community must be chosen first — they are what finance matches the sheet against — and the same capture screen MON-04 uses handles the camera, the gallery, the preview, the rotate, the crop and the sharpen toggle (mobile phase 20.1).

4. FRD Additions
FR-W-070 — Author a narrative report (lifecycle)
Actor(s)
Programme Manager
Trigger
Reports Studio → template → New for period/scope
Preconditions
Approved data exists for the period
Traces to
W-REP-001..005; SAD §7.3
Main flow
1. Manager selects template + period + scope; system runs the facts builder (async, progress shown) and prefills tables/headers/computed blocks.
2. Editor opens: prefilled elements editable-with-justification; prose sections empty or 'Draft with AI' (Tier A).
3. AI drafting (if used) runs per section as a background job; drafts land watermarked with the facts panel beside.
4. Manager edits; numeric post-check flags any numeral absent from facts; flags resolved by edit or justified override.
5. Approve/sign-off per template gate; report enters the official pool; PDF export with letterhead.
Alternate / exception — Facts regenerated after editing began
– New facts version with visible diff; affected prefilled values highlight; prose flags re-evaluate.
Alternate / exception — Tier A absent
– Identical flow; prose starts empty; no AI affordances render.
✓ ReportInstance approved with facts version, ai_drafted flags, model tag, approver — full provenance (P-QA-7).
FR-W-071 — Payment sheet from attendance
Actor(s)
Finance-permitted user
Trigger
Payment Sheets → New → select committed attendance session
Preconditions
manage_payments permission; committed session exists
Traces to
W-REP-006
Main flow
1. System prefills one row per attendee (name, designation from the session; header from the activity).
2. User completes bank fields (NUBAN-validated) and amounts; totals compute.
3. Save; XLSX/PDF export for finance; every view/export audited.
Alternate / exception — Attendee unpaid
– Row may be marked excluded with reason rather than deleted — the session linkage stays complete.
✓ Payment sheet stored under financial-PII controls; masked for non-finance roles.
FR-M-050 — Tally capture during house-to-house
Actor(s)
Team recorder
Trigger
Capture grid → Tally (context-gated to approved DIP day)
Preconditions
Team's DIP day cached; first-run sync done
Traces to
M-REP-001/002
Main flow
1. Select DIP day (identifiers prefill); enter first-household landmark.
2. Household cards: steppers for U5 and immunized; swipe → next auto-numbered card; running totals persistent.
3. End-of-day: out-of-house counters, zero-dose, surveillance questions, vaccine accountability (live arithmetic).
4. Supervisor-visit entries added as they occur; revisit summary auto-fills from linked non-compliance records.
5. Submit → outbox; enters review; approval triggers campaign aggregates + DHIS2 facts.
Alternate / exception — Cross-check violation
– Submit blocked with the specific rule in plain language (e.g. 'Immunized cannot exceed children under 5 in household 23').
Alternate / exception — Multi-day continuation
– A tally is per DIP day; next day starts a new tally against its day plan.
✓ Queued with client_uuid; day's plan targets vs actuals comparable on web once approved.
FR-M-051 — Non-compliance / child-absent revisit tracking
Actor(s)
Team recorder
Trigger
Capture grid → Non-Compliance (context-gated)
Preconditions
Team's DIP day cached
Traces to
M-REP-003
Main flow
1. Add household rows (settlement, household no., head name, counts by absent/non-compliant, reason code).
2. Unrevisited rows show amber 'revisit due' per the same/next-day rule.
3. On revisit: revisited = Yes unlocks date + immunized/not-immunized counts + who intervened.
4. Submit updates ride sync; aggregates feed the tally revisit summary and weekly report facts.
Alternate / exception — Reason codes pending eHA confirmation
– Option list ships as placeholder; codes editable in Reference Data without redeploy once confirmed.
✓ Records queued; pending/resolved aggregates visible per settlement on web.

FR-W-073 — Review a field report in the Studio
Actor(s)
Programme Manager / Approving officer
Trigger
Reports → Field reports (filters: template, review state, State → LGA → Community, submitter, week / week range / month / month range / year / dates) → open a row
Preconditions
A field officer's report has synced (W-REP-008)
Traces to
W-REP-008/009
Main flow
1. The list shows who filed what, where and for which period; filters narrow it; facets list the submitters and communities present.
2. The editor opens with the officer's words in the sections, the facts panel beside them, the officer's grids "as reported", and the comment thread.
3. The reviewer edits (recorded as edited-after-submission; the submitted text is kept), comments (whole report or a section), and approves; the handset's record is claimed on the first touch and approved with the report.
Alternate / exception — Figures the facts do not support
– Flagged, as for typed text; approval blocked until corrected or justified.
✓ Approved field report in the official pool; the submission reads `approved` on the handset.
FR-W-074 — Export field reports as Word documents
Actor(s)
Programme Manager
Trigger
Field reports → select rows → "Export selected as Word (zip)" / "Export all matching filters"; or a report's Export menu → Word / PDF
Traces to
W-REP-010
Main flow
1. Single: an approved report renders to .docx or PDF with letterhead, header, footer and page numbers.
2. Bulk: the selection or filter is bundled into one zip of .docx files plus a manifest; unapproved rows are skipped and counted; large bundles run as an export job the client polls.
Alternate / exception — Nothing approved in the selection / over the cap
– Refused with the reason before any job exists.
✓ Only approved reports leave the platform.
FR-W-075 — Generate a project synthesis with AI
Actor(s)
Programme Manager (Tier A instance)
Trigger
Field reports → "Generate project report (AI)" (prefilled from the current filters)
Traces to
W-REP-011
Main flow
1. Choose project, period and which field-report templates (and optionally community / LGA / state / submitter); the synthesis instance is created and its facts — the digest of the approved field reports in scope plus the platform facts — assemble.
2. "Draft all sections" drafts every section from the digest; the numeric post-check flags any figure the digest does not carry.
3. Edit, approve, export (Word / PDF) as any report.
Alternate / exception — More reports than the digest budget
– The newest are kept; the facts panel says how many were omitted.
✓ A Studio report whose every figure traces to an approved field report or platform fact.
FR-W-076 — Generate a weekly or monthly roll-up
Actor(s)
Programme Manager
Trigger
Reports Studio → Weekly Report | Monthly Narrative Report → "Generate weekly report" / "Generate monthly report"
Preconditions
Activity reports for the period have been approved (W-REP-008)
Traces to
W-REP-012; REP-01 / REP-02 field specifications (v1.4)
Main flow
1. Manager picks the week (one-tap ISO week) or the month, and the scope: whole project, one state, one LGA, chosen communities, or one field officer (combinable). The dialog says live how many approved activity reports that scope holds, how many are still in review, and how many communities in scope have reported.
2. Create → the facts assemble: the digest of the approved activity reports, the sums over them (activities, ₦, GESI), the locations covered, the communities without a report, MON-02 feedback and challenges; the monthly also gathers the approved weeklies whose scope meets its own.
3. The editor names the scope; the facts panel lists every source report with a link; prose sections are empty or "Draft with AI" (Tier A) under the roll-up brief; the numeric post-check grounds every numeral in the digest and the sums.
4. When an activity report is approved after the facts were built, the editor says so and offers Regenerate; the new facts version diffs against the old.
5. Approve → official pool; Word / PDF print the scope and "Rolled up from N approved activity reports".
Alternate / exception — Nothing approved in scope
– Creation is allowed with a warning; the figures stay empty until reports are approved and the facts regenerated.
Alternate / exception — Scope out of reach or contradictory
– A community not on the project, a state *and* an LGA, or an "officer" who never filed from the field is refused before anything exists.
✓ A weekly or monthly whose every figure traces to an approved activity report, labelled with the scope it was generated over and the source it came from.
FR-M-052 — File a field report (weekly / monthly / activity)
Actor(s)
Field officer / community mobilizer
Trigger
Capture grid → Reporting → Weekly Report | Monthly Report | Activity Report (not DIP-gated)
Preconditions
Active project; first-run sync done (the three documents and, for the activity report, the community's plan rows are cached)
Traces to
M-REP-005/006/007, W-REP-008
Main flow
1. Weekly: pick the week (defaults to this week), optionally a community, fill the narrative rows; Monthly: pick the month, add activity and performance cards, fill the sections and the sign-off; Activity: pick the community, say where the activity comes from, tap the plan row (header fills) or type the title, enter budget, GESI counts and next steps.
2. Send → outbox → sync batch; the server creates the Studio instance in the same transaction.
3. The inbox later reports `under_review` (a reviewer touched it) and `approved`.
Alternate / exception — Community not yet on the server
– Accepted; the report links to the community when it materializes.
Alternate / exception — Plan row unknown to the server
– The record alone is rejected with the rule in plain language: sync the plan and pick again, or mark the activity unplanned.
✓ One submission, one Studio instance in review; the officer's words are the report's first draft.
FR-M-055 — Hand in a paper payment sheet
Actor: field officer · Trigger: Capture → Reporting → Payment Sheet → "Paid on a paper sheet?" · Traces to: W-REP-014, M-REP-009
	1.	The worker fills the activity section — community, the activity from the plan (or unplanned), the title — then taps the paper card.
	2.	Refused with a reason if the activity or community is missing: without them finance has no attendance to check the sheet against.
	3.	The capture screen opens: photograph or choose from the gallery, then preview, rotate, crop and confirm — **once per page**. A real sheet runs to continuation pages (the Dambam bundle is sixteen), so the screen builds a page list the worker can reorder before handing it in, and the order they confirm is the page order.
	4.	The pages are queued, encrypted, and uploaded on the next sync (§7.14) as one bundle. The worker does **not** type the payees.
	5.	Postcondition — the sheet is held on the instance for finance to enter, as **one** record however many pages it has. The worker sees "Handed in" once every page uploads; a photograph nobody can read comes back rejected with a reason, on the same list.
Alternate / exception — the community is not yet on the server: refused, with the fix named. Storage full: refused before the vault write, and the form is never affected. **Signal lost part-way through a bundle**: the pages that uploaded are parked and the rest are appended when the connection returns — the worker never re-photographs a sheet because page 14 of 16 failed.

FR-M-054 — File a payment sheet from the field
Actor: field officer (any authenticated worker with an assigned project) · Trigger: Capture → Reporting → Payment Sheet · Traces to: W-REP-013, M-REP-008
	1.	The worker picks the community, then the activity — an Action Plan row, a Transition Road Map row, or an unplanned activity they name. A planned row fills the title and dates.
	2.	If this device captured the attendance for that activity, the payee list offers to copy its people; otherwise the worker adds payee cards by hand.
	3.	Per payee: name (required), designation, phone, and — where the worker holds them — account name, 10-digit NUBAN, bank and amount. A five-digit account number is refused on the card it belongs to.
	4.	Send queues the record; it rides the ordinary batch.
	5.	Postcondition — one of three, and the worker sees which in My Work: **accepted** (the sheet is a draft in finance's tool), **accepted and held** (the attendance for the activity has not arrived; nothing more is asked of the worker), or **rejected** naming the payees the attendance does not account for, to re-file.
Alternate / exception — the community is not yet on the server: refused with the fix named (a payment sheet must be matched against attendance, which cannot exist for a community the server does not hold). Bank details missing: accepted — finance completes them.

FR-M-053 — See a field report's verdict
Actor(s)
Field officer
Trigger
Sync (inbox `outcomes`)
Traces to
W-REP-008, sync contract §7.12
Main flow
1. `synced` while nobody has touched the report; `under_review` once a reviewer edits or comments; `approved` when the report is approved in the Studio.
2. A correction pushed before `under_review` supersedes the earlier record and starts again at `synced`.
Alternate / exception — Correction after a reviewer has claimed it
– Refused (`INVALID_TRANSITION`): the reviewer's edits are the correction path from then on.
✓ The handset's state for the record is always the report's state.

5. Reference Data Delta & Open Items
	•	New option lists (seed v1.2): vaccine_types (nOPV2, bOPV); noncompliance_reason_codes (PLACEHOLDER — workbook references 'code no shown below' without enumerating; confirm the standard NPHCDA codes with eHA; editable in Reference Data without redeploy).
	•	Reused: sex (REP-03 via attendance), plan/status lists as applicable.
	•	Open item 1 — Reason codes (above).
	•	Open item 2 — Weekly report cadence/scope: **closed in v1.4** — the cadence is the ISO week; the scope is the project, narrowable to a state, an LGA, chosen communities or one field officer (W-REP-012).
	•	Open item 3 — Payment approval: does finance require a second-person approval step before export? Assumed single-role for v1; flag for eHA finance policy.
6. Traceability & Claude Code guidance
W-REP-001..007 and M-REP-001..004 extend the v1.1 SRDs; FR-W-070/071 and FR-M-050/051 extend the FRDs; ID ranges are the reserved ones. v1.3 (2026-09-03) adds W-REP-008..011, M-REP-005..007, FR-W-073..075 and FR-M-052/053 for field-captured reports (backend phases 35–37, mobile phase 19); the option list `report_activity_source` joins the seed. v1.4 (2026-09-06) adds W-REP-012 and FR-W-076 — the web-generated REP-01/REP-02 are roll-ups of the approved REP-05 activity reports (backend phase 38) — and closes Open Item 2. Suggested build sequencing: (1) facts-builder infrastructure + ReportInstance lifecycle (it unblocks all four templates and the AI tier equally); (2) REP-07 tally + REP-06 mobile capture as one vertical slice with their review/detail surfaces (they complete the DIP execution loop and feed everything else); (3) the four narrative templates in order Weekly → Activity → Monthly → Handover (rising complexity); (4) REP-03 payments last (isolated, role-gated). The DHIS2 aggregate mapping should target approved tally aggregates first — it is the dataset the Integration Middleware exists for.
