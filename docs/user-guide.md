# SMART CoMM-R — User Guide

A task-oriented guide to the web platform: what each screen is for, the order things
have to happen in, and why the system says no when it says no.

This guide describes the platform as it actually behaves. Where a screen is a
placeholder for a later phase, it says so.

**Companion documents.** `docs/deployment.md` for installing and operating an instance;
`docs/srd/` for the requirements the platform is built against; `docs/integration-contract-v1.md`
for the machine-to-machine seam.

---

## Contents

1. [What this platform is](#1-what-this-platform-is)
2. [Five concepts that explain everything else](#2-five-concepts-that-explain-everything-else)
3. [Signing in](#3-signing-in)
4. [Roles and permissions](#4-roles-and-permissions)
5. [Setting up a new instance — in order](#5-setting-up-a-new-instance--in-order)
6. [Reference data](#6-reference-data)
7. [Projects and communities](#7-projects-and-communities)
8. [The community hub — the mobilization tools](#8-the-community-hub--the-mobilization-tools)
9. [Detailed Implementation Plans (DIP)](#9-detailed-implementation-plans-dip)
10. [Campaign execution](#10-campaign-execution)
11. [Monitoring trackers](#11-monitoring-trackers)
12. [Reviewing submissions — the gate](#12-reviewing-submissions--the-gate)
13. [Dashboards](#13-dashboards)
14. [Reports](#14-reports)
15. [Payment sheets](#15-payment-sheets)
16. [Competency screenings](#16-competency-screenings)
17. [Programme dissemination](#17-programme-dissemination)
18. [Terms of Reference](#18-terms-of-reference)
19. [Integrations](#19-integrations)
20. [Audit Explorer](#20-audit-explorer)
21. [Exports and downloads](#21-exports-and-downloads)
22. [Troubleshooting](#22-troubleshooting)
23. [Not available yet](#23-not-available-yet)

---

## 1. What this platform is

SMART CoMM-R digitizes eHealth Africa's **CoMM-R** framework — **Co**mmunity
**M**obilization, **M**onitoring and **R**eporting. The Mobilization component is the
most complete; Monitoring and Reporting build on top of it.

There are two halves:

- **This web platform** — planning, review, dashboards, reports, and all administration.
- **A companion Android app** — offline-first field capture. Field workers record tools
  on a handset with no connectivity and sync when they get signal.

The web platform is where field data becomes **official**. Nothing a field worker
captures counts until somebody here reviews and approves it.

---

## 2. Five concepts that explain everything else

Read this section. Almost every "why can't I…" question is answered by one of these five.

### 2.1 The hierarchy: project → community → tool records

A **project** is a programme of work (e.g. "Polio Outreach Kano"). It carries a
programme type, optional start and end dates, and a status.

A **community** is a mapped settlement inside a project. Everything substantive hangs
off a community: its stakeholders, resources, needs, problems, plans, trackers, reports.

**Geography is separate from projects.** Country → State → LGA → Ward → Settlement lives
in Reference Data and is shared by every project. A community *points at* a ward or
settlement; it does not own it.

### 2.2 The review gate

This is the single most important rule in the platform:

> **Dashboards, exports, prefill, and reports compute from *approved* records only.**

Field capture arrives in an **operational pool** and sits there until a reviewer
approves or rejects it. Unapproved data is visible to reviewers but is excluded from
every official number by design.

You will see this everywhere:

- Dashboards show an **Approved Only** badge, with an **Operational** toggle that
  switches to "Includes unreviewed" and re-labels itself so you can never mistake one
  for the other.
- The community hub's Problem Analysis panel says, in as many words: *"Approve a
  mobile-captured Problem Analysis in the review queue to browse it here."*
- Report facts documents state: *"Unreviewed capture is excluded by design."*

If a number looks too low, the first question is always: **has it been approved?**

### 2.3 Versions, not edits

Several things are versioned rather than mutated, so history stays interpretable:

| Thing | Behaviour |
|---|---|
| **Form schemas** | Published, never edited. A change publishes a new version. Old submissions keep the version they were captured against. |
| **Scoring weights** | Editing publishes a new version. Past assessments keep the version they were scored with. |
| **Report facts** | Assembled from approved records into a numbered *facts document* (v1, v2 …). If facts are reassembled after you started writing, the report tells you and offers **Show what changed in v2**. |
| **Terms of Reference** | Versioned; the current version number is shown on the page. |
| **Reference data codes** | An item's `code` becomes immutable once anything references it. Relabel freely; the code is the contract. |

A report approved against facts v1 keeps saying "approved against facts v1" even after
facts move to v2. That is provenance working, not a bug.

### 2.4 Geo scoping

A user can be scoped to states, LGAs, wards, or projects. Every list they see is
filtered to their scope. An unscoped user, and any superuser, sees everything.

Scoping is enforced **server-side in the service layer**, not just hidden in the UI.

### 2.5 Everything is audited

Every write, review, export, and login lands in an append-only log, browsable in
**Settings → Audit Log**. Even a superuser's implicit access is recorded — as its own
`Superuser Bypass` action. Spreadsheet imports record the file's name and SHA-256.

---

## 3. Signing in

1. Open the instance URL. You land on **Sign in**.
2. Enter email and password. Forgotten password → **Forgot your password?** sends a
   reset link.
3. On the very first sign-in of a brand-new instance you are sent to **Set up your
   organization** (see §5).

**About your session.** The access token lives in memory only and is short-lived; a
rotating refresh token lives in an httpOnly cookie. In practice: a page refresh keeps
you signed in, closing the browser eventually signs you out, and the app silently
renews your token in the background.

**Downloads.** Because the token is held in memory, exports are fetched by the
application rather than as plain links. Always use the in-app export buttons — copying a
file URL into a new tab will fail with "unauthorized".

---

## 4. Roles and permissions

A **role** is a bundle of permissions. Users get roles in **Settings → Users**; roles are
defined in **Settings → Roles**. A user may hold several.

### Seeded system roles

| Role | Permissions |
|---|---|
| **Instance Super Admin** | Everything: `manage_users`, `manage_roles`, `manage_reference_data`, `manage_organization`, `manage_projects`, `manage_forms`, `manage_tor`, `edit_community_mapping`, `review_submissions`, `manage_reports`, `approve_reports`, `manage_payments`, `manage_integrations`, `view_dashboards`, `view_audit`, `view_pii` |
| **Programme Manager** | `manage_projects`, `manage_organization`, `manage_forms`, `manage_tor`, `edit_community_mapping`, `review_submissions`, `manage_monitoring`, `manage_reports`, `approve_reports`, `view_dashboards`, `view_pii` |
| **Supervisor / Monitor** | `edit_community_mapping`, `review_submissions`, `manage_monitoring`, `manage_reports`, `view_dashboards`, `view_pii` |
| **Donor / Observer** | `view_dashboards` only — PII-free by construction |
| **Field Worker (CSO)** | No web permissions. This is the mobile capture role. |

System roles can be edited but not deleted. Roles you create yourself can be deleted
once no user holds them.

### Permissions worth calling out

- **`manage_payments`** is the only permission that can see unmasked bank account
  numbers or export a payment sheet. Everyone else sees them masked.
- **`view_pii`** governs personal data on screenings and stakeholders. The
  Donor/Observer role deliberately lacks it.
- **`review_submissions`** is what puts the **Reviews** tab on a project.
- **`manage_integrations`** lets you mint machine tokens. It grants no data of its own —
  it lets you delegate a *narrower* slice of your existing scope to a machine.

> **Note on superusers.** A Django superuser passes every permission check by bypass, but
> holds no role. The Home page's "Your access" panel reads "No permissions assigned
> yet." for such an account, which is misleading — assign the *Instance Super Admin*
> role to see an accurate list.

---

## 5. Setting up a new instance — in order

The order matters: later steps depend on earlier ones.

### Step 1 — Organization

**Set up your organization** appears automatically on first sign-in. Enter the
organization name and save. That unlocks the rest of the platform.

Then, at your leisure, **Settings → Organization**:

- Upload a logo (PNG or JPEG, ≤ 2 MB) — it appears on exported documents.
- Work through the **Government Recognition compliance** checklist: **18 elements**
  covering acronym, registration number, date and type, Board of Trustees, executive
  leadership, governance documents, organogram, regulatory authorities, and more. The
  page shows a live count and percentage (e.g. `2/18 · 11%`). Partial completion is fine.

  Each element takes free text **and supporting documents** — its *means of verification*.
  Click an element, enter the detail, attach the evidence, and save. The logo counts as
  one of the 18.

### Step 2 — Reference data

Load geography and vocabularies before anything else, because every dropdown in the
platform reads from here. See §6 — this is the step with the most work in it.

### Step 3 — Roles

**Settings → Roles.** The five system roles above are seeded. Create additional roles if
your organization's structure needs them.

### Step 4 — Users

**Settings → Users → Invite user.** Assign roles, and geo scope where the person should
only see part of the country.

### Step 5 — Forms

**Settings → Forms** lists the published form schemas the mobile app renders. It is
**read-only** in the UI — schemas are published as part of a release, not authored here.
Confirm the tools you expect are present and note their versions.

### Step 6 — Scoring weights

**Settings → Scoring Weights** sets the needs-deficit weights used by Needs & Priorities. Confirm
them with your programme team *before* assessments start, because changing them
publishes a new version and past assessments keep the old one.

### Step 7 — Projects

**Projects → Create project.** Now you can start mapping communities.

---

## 6. Reference data

**Settings → Reference Data.** Three tabs: **Option Lists**, **Geography**, **Registries**.

Every entry everywhere shares the same shape: a **code**, an English name, an optional
Hausa name, an **active** flag, and a **sort order**.

### 6.1 Codes

The `code` is the machine-readable identity. It is what submissions store, what exports
carry, and what external systems (the DHIS2 middleware) key their crosswalks on. Labels
are for humans and can change; **codes are the contract**.

You may leave `code` blank when creating an entry — the platform derives one from the
name:

- Geography: prefixed with the parent's code, e.g. a ward named *"Ajingi Test Ward"*
  under LGA `NG020001` becomes `NG020001-AJINGI-TEST-WARD`. The prefix makes it globally
  unique and visibly locally-minted, so it can never be confused with a code from the
  vendored national dataset.
- Registries: the slug alone, in the same style, e.g. `CORPORATE-AFFAIRS-COMMISSION`.
- Option items: `lower_snake_case`, e.g. *"Open Defecation"* becomes `open_defecation`
  — the convention every seeded vocabulary already uses, so your own additions are
  indistinguishable from the ones that shipped.
- A collision gets a numeric suffix, after the same separator: `…-2` / `…_2`.

> Items added before this convention landed keep the codes they were given
> (`OPEN-DEFECATION`). Codes are the contract — devices have cached them and
> submissions may already reference them — so nothing rewrites them retroactively.
> Relabel freely; if a legacy spelling bothers you and the item shows **0 refs**,
> delete it and re-add it.

If you type a code yourself, it is used verbatim — and a duplicate is an error, never
silently renamed.

### 6.2 Sort order

`sort_order` controls the order entries appear in dropdowns: ascending, ties broken
alphabetically by English name. **Leave it blank** unless you want specific entries
pinned to the top — everything then sits at 0 and sorts alphabetically. Gaps and
duplicates are fine; `10, 20, 30` leaves room to insert later.

> Note: for geography and registries, the import spreadsheet is currently the only place
> to set `sort_order`. Only option items have a drag-to-reorder control.

### 6.3 Deactivate, don't delete

An entry that anything references cannot be hard-deleted — **deactivate** it instead. It
stops appearing in dropdowns but existing records keep resolving. The table shows a
referenced count so you can tell which entries are safe to remove. Entries marked
**System** are relabel-only: they cannot be deactivated or deleted, because scoring and
structure depend on them.

### 6.4 Geography

Four linked columns: **States → LGAs → Wards → Settlements**. Click a state to load its
LGAs, and so on.

Nigeria's 36 states + FCT (37 level-1 areas) and all 774 LGAs are seeded at install, from
Open Admin Data's Nigeria Administrative Divisions dataset (CC-BY-4.0) — so the codes are
that dataset's stable IDs, e.g. `NG020001`. **Wards and settlements are not seeded** —
they are yours to load, and there are two ways.

**Adding one at a time.** With an LGA selected, click **+ Ward**, type the name, press
Add. Same pattern for settlements under a selected ward. A code is derived for you.

**Loading many — the spreadsheet route.** This is the practical path for real data.

1. Select the state (for wards) or the LGA (for settlements) you are loading, so the
   template comes back scoped to it.
2. Click **Import wards** (or **Import settlements**) → **Download template (.xlsx)**.
3. Open the workbook. It has two sheets:
   - **`wards`** (or `settlements`) — the sheet you fill in. Columns: `lga_code` (or
     `ward_code`), `code`, `name_en`, `name_ha`, `sort_order`.
   - **`lga_codes`** (or `ward_codes`) — every valid parent code with its name and
     parent, for reference.
   The parent-code column carries a **dropdown** sourced from the second sheet, so you
   pick a real code instead of guessing one.
4. Fill in one row per ward. `name_en` is required; leave `code` blank to have one
   derived; `name_ha` and `sort_order` are optional.
5. Save, then **Choose file…** and select it.
6. **Validate (dry run)** — nothing is written. You get `N valid · M error(s)` with a
   row-by-row list, and a **Download errors** button that gives you the list as CSV.
7. Fix the flagged rows and re-validate until clean, then **Import**.

**Import is all-or-nothing.** A commit with any error writes nothing. The **Import**
button stays disabled until a dry run comes back clean.

`.csv` is also accepted, UTF-8. `.xls` (the pre-2007 binary format) is not — re-save as
`.xlsx`.

### 6.5 Registries

Three flat registries, each on its own sub-tab:

| Registry | Its own columns |
|---|---|
| **Regulatory Authorities** | `acronym` |
| **Organizations** | `acronym` |
| **Health Facilities** | `facility_type`, and an optional `lga_code` |

**Add entry** creates one by hand. **Import** works exactly like geography: download the
template, fill it, dry-run, commit. The Health Facilities template carries the
`lga_codes` reference sheet and a dropdown on its `lga_code` column, since a facility
sits in an LGA. That column is optional — leave it blank and the facility is simply
unassigned; put an unknown code in it and you get a row error.

Registry codes are unique **across the whole registry**, not per parent.

### 6.6 Option Lists

The vocabularies behind every dropdown in the tools — 58 lists are seeded from SRD
Appendix A. Select a list to see its items with their codes, referenced counts, and
active state. You can add items, relabel them, toggle active, and drag rows to reorder.

**An item's code is immutable once a submission references it**, and system items are
relabel-only. Submissions store the code, not the label — which is exactly why you can
fix a typo in a label without breaking historical data.

---

## 7. Projects and communities

### Projects

**Projects** lists every project with its status and community count.
**Create project** to add one. Opening a project gives you five tabs:

**Overview · Communities · DIP · Campaign · Reviews**

(*Reviews* only appears if you hold `review_submissions`.)

**Overview** is the project-scoped dashboard — the same widgets as the global
Dashboards page, filtered to this project.

### Communities

**Communities** tab → **Map community** to add one. You will need its geography (state →
LGA → ward → settlement), estimated population, accessibility, and GPS if you have it.

The table shows settlement, population, accessibility and volunteer count, with summary
tiles above and an **Export** button. Click a row to open the **community hub**.

> **When filling in cascading geography**, pick each level in order — state, then LGA,
> then ward. Changing a parent resets its children.

---

## 8. The community hub — the mobilization tools

The community hub is where the CoMM-R tools live. Ten tabs:

### Profile
Settlement, estimated population, accessibility, security situation, volunteer count,
GPS. Below: **Gatekeepers & influencers** and **CBOs / FBOs**.

### Stakeholders
The stakeholder register. Filter by quadrant (**All · Keep Satisfied · Key Players ·
Monitor · Keep Informed**). Each row carries name, role, influence, interest and its
computed quadrant, with inline **Edit** and delete.

- **Add stakeholder** to capture one on the web.
- **Export** for the data; **Analysis PDF** for the narrative document.

### Matrix
The influence/interest 2×2, rendered from the register — Key Players (high/high), Keep
Satisfied (high/low), Keep Informed (low/high), Monitor (low/low). Export as **JPEG** or
**PDF**. The matrix renders on a light canvas so it prints and pastes cleanly, even when
the app is in dark mode.

### Resources
The community resource inventory. Filter by **status** (functional / non-functional) and
**availability**. Summary chips count each. **Export** for the list.

### Needs & Priorities
Each assessment row shows the date, the top priority, the **weight-set version** it was
scored against, and its source (Web or Mobile). Below, the prioritized needs.

The weight-set column is the important one: it tells you which version of the scoring
weights produced these numbers.

### Problems
Two panels: the **Problem tree** and **Problem analysis**, the latter
filterable by category and priority with an **Export**.

Problem Analysis is mobile-captured. If the panel is empty, the reason is stated on
screen: approve one in the review queue and it appears here.

### Plans
Seven plan families, each with its own sub-tab and a status of **Draft** or **Final**:

**Action · Deployment · Communication · Resource mobilization · Advocacy · Transition ·
Sustainability**

**Overview** summarises all seven with row counts and statuses. Each family is a
spreadsheet-style grid — for Action: activity, objective, responsible person/team,
resources needed, partners/stakeholders, timeline, expected outcome.

Working in a plan:

- **Add row** appends a row; edit cells in place.
- Status chips count **Planned / Ongoing / Completed**.
- **Save draft** keeps working. **Finalize** marks the plan Final — the state
  dashboards count as "plans finalized".
- **Export** for the data, **PDF** for the document.

Grid columns are schema-driven, so eHA can adjust them without a database migration.

### Monitoring
The living trackers for this community — see §11.

### Reports
Weekly reports for this community. Figures come from its **approved** records for the
chosen week. **New weekly report** to start one.

### Activity
A placeholder: *"This tool arrives in a later phase of the rollout."*

---

## 9. Detailed Implementation Plans (DIP)

**Project → DIP** lists the DIPs with round, team, day count, status and sign-off count.
**New DIP** creates one. Click a row to open the planner.

The planner has three tabs:

- **Day plans** — a day selector on the left (Day 1, Day 2 …), and for the selected day:
  date, settlement/area, distance from the team meeting point, estimated travel time,
  transport, start/via/end landmarks, team meeting point, households planned, vaccine
  doses required, vials given, safety boxes, and more.
- **Place listing** — settlement by settlement: Islamic, Quranic, Nursery, Primary,
  Market, visit timing, target.
- **Catchment map** — an attached catchment-area map, if one has been uploaded.

**Sign-off.** Pick a role (Team Supervisor, Group Supervisor, WFP) and click **Sign off**.
Sign-offs accumulate against the DIP.

**Export Excel** produces the eHA-format DIP workbook: the organization header, the
transposed day grid (each field is a row, Day 1..N are columns), sign-offs, the catchment
map placeholder and the place listing.

An **Approved** DIP is read-only. Its day plans are also what gates campaign capture —
field teams can only tally against an approved DIP day.

---

## 10. Campaign execution

**Project → Campaign.** Approved house-to-house tallies and non-compliance revisits for
this project, set against their DIP day plans. Three tabs:

- **Tally sheets** — date, settlement, team, households, immunized, coverage %,
  revisits pending, sign-offs.
- **Non-compliance** — households, children absent, non-compliant, resolved,
  pending, and the reasons recorded (e.g. refusal, travelled).
- **Plan vs actual** — the accountability view. Per DIP day: households planned versus
  visited, the **variance** (coloured when short), vials given/used, children immunized.
  Days with no tally yet are badged **No Tally** rather than shown as zero, so a missing
  return never reads as a failed one.

Everything here is approved data only.

---

## 11. Monitoring trackers

Available from the community hub's **Monitoring** tab. Four living trackers:

| Tracker | What it tracks |
|---|---|
| **Implementation** | Activities from finalized plans, carried forward as they progress |
| **Supervision** | Supervision visit checklists |
| **Transition** | Transition-phase activities |
| **Attendance** | Attendance sessions and their participants |

These are **living** documents: rows are updated in place as work progresses rather than
re-submitted. Status chips count **Planned / Ongoing / Completed**, and **Add row** adds
to the tracker.

The Implementation tracker seeds itself from finalized plan activities — if it says *"No finalized source
activities to seed yet"*, finalize the relevant plan first.

Attendance sessions feed payment sheets (§15).

---

## 12. Reviewing submissions — the gate

**Project → Reviews.** Requires `review_submissions`.

Three tabs — **All open · Awaiting review · Under review** — plus a **Filter by tool
code** box. The queue lists tool, community, submitted by, state and received time.

The reviewing loop:

1. Open a submission. You see the captured payload rendered against the form schema
   version it was captured with.
2. **Approve** — the record becomes official. It now counts in dashboards, becomes
   available to exports and prefill, and appears in its community hub tab.
3. **Reject** — send it back with a reason. The reason reaches the field worker's device
   in plain language on their next sync.

Corrections from the field that supersede an earlier record are linked to what they
replace, so the chain stays auditable.

Every review action is audited with actor, timestamp and IP.

> **Known issue — submissions with no project anchor.** The review queue is scoped by
> project. A submission that arrives without a project anchor is stored with an empty
> project and is therefore **not visible in any project's queue**, so it can never be
> approved. It stays out of official figures (which is correct) but nothing surfaces that
> it is stuck. Only the two campaign tools (`rep07_tally`, `rep06_noncompliance`) derive
> their project automatically from the payload today. If field records seem to vanish
> after a successful sync, check for submissions with a null project directly before
> assuming they were never sent.

---

## 13. Dashboards

**Dashboards** (needs `view_dashboards`). Pick a project from the selector top-right.

### Filters
One row above everything, scoping every widget below:

- Presets: **All time · Last 30 days · Last 90 days · Last 12 months · Year to date**,
  or a custom **From**/**To** range.
- Interval for the time series: **Day · Week · Month**.
- **Operational** checkbox with a live badge: **Approved only** (green) flips to
  **Includes unreviewed** (amber).

### Sections

**Mobilization** — headline tiles (communities mapped, assessed, prioritized,
stakeholders, plans finalized, DIP approved, screenings); **Activity over time** with a
per-series legend you can click to toggle and a **Cumulative** option; **Coverage
funnel** (mapped → assessed → prioritized); **Stakeholders by quadrant**; **Plans
finalized** by family; **Community resources** functional vs non-functional; **DIP
micro-plans**.

**Monitoring** — tracker rows ongoing/completed, open follow-ups, supervision visits,
attendance sessions, attendees recorded.

**Campaign execution** — approved tallies, households visited, children immunized,
coverage %, zero-dose, out-of-house, revisits pending, AFP cases seen; children immunized
by settlement and by team; vaccine accountability (received / used / returned / balance);
non-compliance and revisits.

### Provenance — tracing a number

Click a **Stakeholders by quadrant** tile or a **DIP by status** tile and a provenance
panel opens beneath the charts:

> *Provenance — Key players (12 records). Computed from 12 approved
> `mobilization.Stakeholder` record(s).*

It lists the contributing record IDs and offers **Trace in Audit Explorer**. This is how
you answer "where did this number come from?" in a review meeting.

> Note: the page description says "Click any number to trace its contributing records",
> but only the quadrant and DIP-status tiles are wired to the provenance panel today. The
> seven headline tiles at the top are display-only.

---

## 14. Reports

**Reports.** Narrative reports whose figures come from approved records only. Two tabs:
**Studio** (drafting) and **Official pool** (approved).

### Templates

| Template | Contents |
|---|---|
| **Weekly Report** | A week's activities, targets vs achieved, feedback, next-week recommendations |
| **Activity Report** | One tracked implementation activity: header, budget vs spent, GESI participants, narrative |
| **Monthly Narrative Report** | The month's activities, target vs achievement, five-part narrative |
| **Program Handover Form** | Transition closure: key objectives, deliverables grid, both signatories' acknowledgement |

The instances table shows period, project, state (**Drafting** / **Approved**), the
**facts version**, flag count and author.

### Writing one

1. **New weekly report** (or pick a template, then create). Choose project and period.
2. The platform **assembles a facts document** from approved records for that period and
   numbers it (v1, v2 …). The panel states plainly: *"Assembled from approved records
   for <period>. Unreviewed capture is excluded by design."*
3. **Figures** are prefilled from the facts. Editing a target, achieved figure or
   participant count **requires a justification**, and the original value is kept for
   provenance.
4. Write the prose sections. Sidebar panels show locations covered, planned target and
   target achieved.
5. **Submit**, then **sign off** to approve. Approval is blocked until the facts document
   is ready and any flagged number is resolved — and the reason is always stated on
   screen rather than left to guesswork.
6. Approved reports move to the **Official pool**, become read-only, and can be exported
   as PDF.

### Facts drift

If facts are reassembled after your report was approved — because more records got
approved in the meantime — the report keeps its approved version and shows **Show what
changed in v2**. Nothing is rewritten behind your back.

### The AI drafting affordance

If the optional AI tier is enabled on your instance, a **draft from the facts** button
appears. It writes a first draft from the facts document only. It is off by default
(`AI_TIER=none`), and when off the affordance simply is not there — nothing else changes.
An AI draft is a starting point; you remain the author, and approval is still yours.

---

## 15. Payment sheets

**Payment Sheets** (needs `manage_payments`). Participant disbursement sheets, prefilled
from a **committed attendance session**.

The page states its own rules up front: account numbers are masked for every role except
this one, an attendee who is not paid is **excluded with a reason** rather than removed,
and finalizing freezes the sheet as the disbursement record.

### Working a sheet

1. **New from session** — pick a committed attendance session. Attendees are prefilled.
   A sheet may also arrive **from the field**: typed on a handset, or photographed at the
   venue for finance to transcribe (below).
2. Fill each payable row: account name, a **10-digit NUBAN**, bank, amount. Tick the
   signature box as each participant signs.
3. To exclude someone, exclude them **with a reason** — never delete the row. The count
   of excluded attendees stays visible.
4. **Finalize** freezes the sheet. It is blocked until every payable row is complete, and
   the blocker is spelled out: *"3 payable rows still need an account name, a 10-digit
   NUBAN, a bank and an amount before this sheet can be finalized."*
5. Export as **XLSX** or **PDF**.

Tabs filter **All / Drafts / Finalized**. Every view and every export of a sheet is
audited — this is financial personal data.

### Transcribing a photographed sheet

A sheet photographed at a venue waits in **Pending paper sheets** above the sheet list.
Open it and the photographs sit beside the grid.

**A sheet is usually more than one page.** A real disbursement runs to continuation
sheets — the Dambam WDC deployment is 160 payees over sixteen of them — so a bundle is
handed in and reviewed as **one** record: one grid running 1 → 160, one commit, one
payment sheet.

- The **page rail** above the image steps through the pages, and each shows how many rows
  came off it. Clicking a row in the grid brings up that row's page, so you are always
  checking a number against the photograph it was read from.
- **Add pages** appends a page found later, or one a handset could not upload before the
  signal went. **Re-photograph** replaces a single page — only that page's rows are
  re-read, and your corrections on every other page stay. **Remove** drops a page
  photographed twice.
- **Check every row**, not just the flagged ones. The commit is refused by the server
  until you have, and it says what is left. A confidently misread digit carries no flag,
  which is the whole reason the review exists.
- Watch the **serial numbers**. If the sheet numbers its rows, the platform checks they
  run on across the pages and tells you when they do not: a page that starts too high is
  a page missing from the bundle, and one that starts too low is a page photographed
  twice. On forms that print no totals — which is most of them — this is the only check
  that a page has not gone astray.
- Where the sheet prints a **payee count** or a **naira total**, type them in. The
  running sum sits beside the total, and a disagreement is the only thing that catches
  ₦4,500 read as ₦45,000 in a row that is otherwise perfectly valid.
- A photograph nobody can read should be **rejected with a reason**, which asks the
  officer to re-shoot it. No sheet is created.

Committing runs the same attendance check a field-filed sheet goes through: the payees
must be on the attendance for that activity. Matched, the sheet becomes a draft; if the
attendance has not arrived yet, the sheet is **held** and checked again automatically
when it does.

---

## 16. Competency screenings

**Screenings.** Core competency screenings captured on the web or synced and
approved from mobile.

Summary tiles: total screened, by qualification, by LGA, by experience band. Filters for
state, LGA, ward, qualification, language, experience, plus free-text search over name
and phone. The table shows each screenee with their **Source** (Web or Mobile).

**New screening** captures one here; **Export** downloads the filtered set.

Phone numbers are validated as 11-digit Nigerian numbers (e.g. `08012345678`) on both
the web form and, from `mob02_screening` **v2**, on the handset. A device still on v1
will let a malformed number be captured offline; the server rejects it on sync and the
field worker sees the rule on their next pull. Screenings already captured under v1
keep their numbers — tightening a rule never rewrites history.

---

## 17. Programme dissemination

**Dissemination.** The living dissemination checklist: add activities, then
update status and comments inline as they progress. Status chips count **Planned /
Ongoing / Completed**. **New checklist** creates one; **Add activity** adds rows.

> Note: checklist cards currently render without a visible title, so several checklists
> on one page look identical. Until that is addressed, keep the number of open checklists
> small, or distinguish them by their activities.

---

## 18. Terms of Reference

**Terms of Reference.** The Community Mobilizer ToR: position title, employment
type, reporting line, and key responsibilities (House-to-House Mobilization, Tracking
Missed Children, Inter-Personal Communication, Routine Immunization, Community
Engagement, Disease Surveillance).

**Edit** revises it — which publishes a **new version**, shown under the title.
**Export PDF** produces the signable document.

---

## 19. Integrations

**Settings → Integrations** (needs `manage_integrations`). Machine access to this
instance. Three tabs:

- **Tokens** — scoped API tokens for external consumers such as the DHIS2 middleware or a
  BI tool. **Issue token** mints one; the table shows what each token *acts as*, its
  scopes, last use and status. A token can only ever carry a **narrower** slice of the
  issuing user's scope.
- **Webhooks** — outbound notifications fired on approval events. A dead endpoint can
  never roll back an approval; failures are retried with backoff and then marked failed.
- **Delivery log** — every delivery attempt, with the ability to requeue a failed one.

External consumers read from `/api/v1/public/*`, a deliberately frozen contract
documented in `docs/integration-contract-v1.md`. The org-unit codes it publishes are this
platform's own reference-data geo codes — which is why §6.1 insists codes are the
contract.

---

## 20. Audit Explorer

**Settings → Audit Log** (needs `view_audit`). Every write, review, export and login,
append-only.

Filter by **action**, **actor email**, **entity type** (e.g. `mobilization.Stakeholder`),
**entity ID** (a record UUID), and a **From**/**To** window. Rows show when, action,
actor, entity, entity ID and IP.

Two things to know:

- A superuser's implicit access is logged as its own **Superuser Bypass** action, so
  bypasses are visible rather than invisible.
- Spreadsheet imports record the uploaded file's name and **SHA-256**, so an import can
  be tied back to the exact file that produced it.

Arriving here from a dashboard's **Trace in Audit Explorer** link pre-fills the filters
for the records behind that number.

---

## 21. Exports and downloads

| Where | Button | Format |
|---|---|---|
| Project → Communities | Export | data |
| Community → Stakeholders | Export / Analysis PDF | data / PDF |
| Community → Matrix | JPEG / PDF | image / PDF |
| Community → Resources | Export | data |
| Community → Problems | Export | data |
| Community → Plans (each family) | Export / PDF | data / PDF |
| Project → DIP → planner | Export Excel | XLSX (eHA format) |
| Screenings | Export | data |
| Reports | PDF | PDF |
| Payment sheet | XLSX / PDF | XLSX / PDF |
| Terms of Reference | Export PDF | PDF |
| Reference Data → import wizards | Download template / Download errors | XLSX / CSV |

Always use these buttons. A copied file URL opened in a new tab will fail
authentication, because the access token is held in memory rather than in a cookie.

Large exports are produced in the background and are audited like everything else.

---

## 22. Troubleshooting

**"This field cannot be blank." when adding a ward**
Fixed. Codes are now derived from the name. If you see this on an older build, type a
code explicitly.

**My import was rejected and nothing was written**
By design — imports are all-or-nothing. Read the row list, use **Download errors** to
take it away, fix, and re-validate. Common causes: a parent code that does not exist
(use the template's dropdown), a duplicated code you typed yourself, a non-numeric
`sort_order`, or a value longer than its column allows.

**My `.xls` file will not upload**
Only `.xlsx` and UTF-8 `.csv` are accepted. Re-save from Excel as `.xlsx`.

**A number on a dashboard looks too low**
Check the **Approved only / Includes unreviewed** badge. Approved-only is the default and
excludes everything still in the review queue. Then check the date filter and the
project selector.

**Field data synced successfully but I cannot find it**
Look in **Project → Reviews** first — it is waiting for approval. If it is not there
either, see the known issue in §12: a submission with no project anchor is invisible in
every project queue.

**A re-pushed mobile batch returns old rejections**
Sync batches are idempotent, keyed on device ID plus batch number. Re-pushing a batch
number replays the **original** outcome byte-for-byte — including its rejections — which
is the guarantee that a retry on a flaky connection can never double-post. It also means
a genuine retry needs a *new* batch number. If a device seems stuck on stale rejections,
that is why.

**"Session is not bound to this device."**
A mobile session is bound to the device ID it signed in with. Sign in again from that
device.

**I cannot finalize a payment sheet**
The banner names the missing fields. Every payable row needs an account name, a 10-digit
NUBAN, a bank and an amount.

**I cannot approve a report**
Approval is blocked until the facts document is assembled and every flagged figure is
resolved or justified. The blocking reason is shown above the actions.

**An approved report says "facts v1" but the panel says v2**
Correct and intentional. The report is pinned to the facts it was approved against;
**Show what changed in v2** tells you what has moved since.

**I cannot delete a reference-data entry**
Something references it. Deactivate it instead. Entries badged **System** can never be
deleted.

**A dropdown is missing an option**
Check **Settings → Reference Data → Option Lists** — the item may be deactivated. Note
that mobile devices pick up reference changes on their next sync, not instantly.

**Home says I have no permissions but I can do everything**
You are a superuser without a role. Assign **Instance Super Admin** for an accurate
listing.

---

## 23. Not available yet

Honest about the current state:

- **Community hub → Activity tab** — a placeholder for a later phase.
- **Dashboard headline tiles** — display-only; provenance drill-down works on the
  stakeholder-quadrant and DIP-status tiles.
- **Geo import** covers the ward and settlement tail of the hierarchy, keyed on the
  parent's code. There is no single four-level `state,lga,ward,settlement` file, and
  imports **create** rows — they do not update existing ones.
- **Sort order** for geography and registries can only be set via import, not in the UI.
- **Dissemination checklist cards** render without titles.
- **AI drafting and attendance-sheet extraction** are optional and off by default.

---

*Questions this guide does not answer belong either in `docs/deployment.md` (running the
instance) or `docs/srd/` (why the platform behaves as it does).*
