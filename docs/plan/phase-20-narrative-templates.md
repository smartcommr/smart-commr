# Phase 20 — Narrative templates: REP-05 Activity, REP-02 Monthly, REP-04 Handover

## Status: ☑ complete

## Goal
The remaining three narrative templates on the phase-19 lifecycle, in the addendum's rising-complexity order: per-activity report with the GESI block, the flagship monthly narrative, and the transition-phase handover with dual acknowledgement and immutability.

## Requirement IDs
REP-05, REP-02, REP-04 field specs; W-REP-004 (template-specific gates); W-REP-005.

## Depends on
Phase 19. Parallel with phases 21 and 22.

## Tasks
- [x] `ActivityFactsBuilder`: header prefill from the selected MON-01 tracker row (title, dates, LGA/ward, status, period); budget vs spent with variance (`DerivedElement`, see notes); **GESI block computed from linked AttendanceRow aggregates** (total, by sex, special-need vs not — the attendance fields exist precisely for this); results facts
- [x] `MonthlyFactsBuilder`: basic info from project/session; activities prefill-grid from MON-01 rows + attendance participant counts; `program_performance` target-vs-achieved per activity/indicator (MOB-08 & DIP targets vs approved tally/tracker actuals); five prose sections declared (introduction, outcomes, challenges, lessons learned, recommendations)
- [x] `HandoverFactsBuilder`: deliverables grid prefilled from MON-03 completed activities / MOB-18 roadmap (deliverable auto-suggest, responsible, receiving institution, handover date); key-objectives prose from roadmap milestones
- [x] Template registry entries with their gates (W-REP-004): Monthly — sign-off block (name, role, date) as an audited approval action; **Handover — dual acknowledgement: both signatories (handing-over + receiving) must sign before the instance finalizes, then it becomes immutable** (server-enforced; further writes rejected `INVALID_TRANSITION`) — the DIP sign-off pattern
- [x] GESI counts editable-with-justification (computed value retained, W-REP-005); program_performance cell edits require justification
- [→] Evidence-link pickers (photos/materials, attendance sheets, supervision visits) reusing the phase-17 MOV machinery — **moved to phase 21**: the evidence elements are declared and the builders assemble MOV candidates, but no picker was built, so a report cannot record which MOVs it cites. Cross-cutting (REP-01 too), so it is scoped in 21 rather than retrofitted here
- [x] FE: three template editors on the Studio shell (prefill grids, GESI block, sign-off/acknowledgement UX); PDF templates with org logo header per template
- [x] `make openapi` regenerated

## Acceptance
- [x] pytest: GESI block matches attendance fixtures exactly (total, by sex, special-need split); edit requires justification and retains the computed value
- [x] pytest: program_performance derives targets from MOB-08/DIP and actuals from approved tallies/trackers only
- [x] pytest: handover immutable after the second acknowledgement — PATCH/approve/facts-regenerate all rejected; both sign-offs audited with name/designation/date
- [x] pytest: per-template gates enforced server-side (a monthly cannot approve without its sign-off block)
- [x] Manual: author all three against seeded data; export PDFs with letterhead

## Notes / decisions log
- Order within the phase is Activity → Monthly → Handover (rising complexity, per ADD-REP §6); each lands as its own commit citing its REP ID.

### REP-05 Activity (landed)
- **Attendance carries no FK to a tracker row**, so "linked attendance sessions" had to be *defined*: a session belongs to the activity when it is in the activity's community and its date falls inside the activity's own start/end window. A row with only one date is that single day; a row with **no** dates falls back to the whole reporting period, because undated rows are routine and a one-day window would silently report nobody. The sessions counted are listed in the facts document so the author can audit the match, and the GESI figures are editable-with-justification precisely for when it is wrong (REP-05 already required that).
- **Manual prefill elements.** REP-05's `amount_budgeted`/`amount_spent` have no source anywhere in the data model, and the instance has nowhere to put arbitrary author-entered numbers. Rather than add a second mechanism (an `inputs` JSONB), they are declared `manual=True` prefill elements: same dotted-path/override machinery, deterministic value `None`. A manual figure is therefore stored, audited and printed exactly like an edited one — and no justification is demanded, since there is no deterministic value to depart from. `PrefillElement.minimum` enforces the spec's ₦ ≥ 0.
- **Scope anchors are validated at creation** (`_validate_scope_anchors`): a template may declare a `scope_fields` anchor its facts are meaningless without, resolved through the owning module's scoped seam so an out-of-reach activity reads `NOT_FOUND` rather than confirming it exists. Choosing the activity also pins its community into `scope`, so downstream narrowing and the community-hub filter work without a re-lookup.
- New `GET /api/v1/reports/{template}/scope-options?project=` feeds the create dialog's activity picker — there was no project-wide MON-01 row listing (every tracker route is per-community), and the Studio needs one before an instance exists.

### REP-02 Monthly (landed)
- **Prefill-grids reuse the scalar override machinery.** A grid cell is addressed by extending the row-list path with the row index and column key (`program_performance.rows.2.achieved`), which is a plain dotted path — so `prefill_overrides`, the justification rule, the audit entry and the numeric post-check's allowed-numeral set all work on grid cells with no second concept. `TemplateSpec.prefill_element()` resolves such a path to a synthetic element carrying that column's rules, which is the single place grid and scalar edits converge.
- **MOB-08 has no numeric target column** (its rows seed MON-01's *activity list*, not figures), so the only deterministic targets in the data model are approved DIP day plans. `program_performance` therefore pairs DIP targets with approved tally/attendance actuals on the indicator rows, and leaves the per-activity target cells blank for the author to supply with a justification. Worth raising with eHA: if per-activity targets are wanted deterministically, MOB-08 needs a target column.
- Each activity row's participant count reuses the REP-05 attendance-linkage rule (community + the activity's own date window), since the same missing FK applies.
- **The sign-off block is `signatory_name`/`signatory_role` on the approval stamp**, defaulting to the acting user — REP-02 wants name/role/date printed, and W-REP-004 makes it a recorded action, so there is deliberately no signature image anywhere in the flow. REP-04's dual acknowledgement will use the same two fields on its two gates.

### REP-04 Handover (landed)
- **The deliverables grid is deliberately not period-filtered.** Every other builder windows its sources; a handover closes a *phase*, so filtering deliverables to the stated period would silently omit what was handed over earlier — the one unforgivable gap in a closure document. The prose sources stay period-bounded. Pinned by `test_deliverables_are_not_period_filtered`.
- MON-03 is the single read for deliverables: MOB-18's roadmap already seeds those trackers via the existing MON-03 prefill path, so reading the tracker covers both sources the spec names without a second query.
- **`GridColumn.manual`** extends the REP-05 manual concept to grid cells: receiving institution, handover date and notes have no platform source, so they take the author's value with no justification demanded and the editor stops claiming a computed figure exists.
- **Dual acknowledgement needed no lifecycle change** — phase 19's gates already record one at a time and flip to `approved` only when every declared gate is stamped. Handover just declares two. `requires_grid_rows` adds the REP-04 `deliverables ≥ 1` precondition at submit time, so a handover with nothing to hand over cannot reach review.
- **Illegal report transitions now return `INVALID_TRANSITION`, not `VALIDATION_ERROR`** (across all four templates). The phase file asked for it on Handover specifically, but the code was wrong everywhere: `INVALID_TRANSITION` is the established code for this in `mobilization` (DIP sign-off) and `workflow` (submission state machine), and a caller cannot distinguish "your input was bad" from "that is not a legal move" otherwise. Changed in phase 20 rather than left inconsistent; phase 19's assertions were updated with it.

### Manual walkthrough (2026-07-27)
Verified in the browser against seeded Dashboard Demo data:
- Gallery lists all four templates as available, with section counts and no "later phase" locks.
- **REP-05**: the activity picker populates from the new `scope-options` endpoint and is gated on choosing a project first; period labels follow the cadence; the header prefills from the tracker row (activity, dates, community, status, responsible) and the **GESI block reads 3 / 2F / 1M / 1 special need**, matching the seeded attendance exactly. Budget rows render blank and editable.
- **REP-02**: basic info prefills (program name, "July 2026", locations); the **activities grid** shows the activity with its headcount of 3; the **target-vs-achievement grid** renders indicator rows; participants read 7 / 4F / 3M across both seeded sessions.

**Found and fixed during the walkthrough:** the facts side panel was hardcoded to the *weekly* document shape, so REP-05/02/04 showed columns of dashes for blocks their documents carry under different keys (REP-05 names its participants block `gesi`, not `participants`). The panel now renders the blocks the document actually has and omits the ones it does not, instead of showing empty rows.

**Not verified in the browser:** REP-04's dual acknowledgement, immutability and PDF, and the PDF output of REP-05/REP-02. All are covered at the service layer (10 handover tests including both acceptance criteria, plus `%PDF-` assertions per template), but nobody has watched them in the UI. Also noticed: the `project_month` cadence has no entry in the FE's period-label map, so Monthly's date fields read the generic "Period starts / ends" rather than "Month starts / ends" — cosmetic, left as-is.

**REP-04 completed in the browser (2026-07-27).** Deliverables grid rendered both MON-03 rows with their responsible persons and the three author-supplied columns blank; filling "Receiving institution" showed the manual-cell wording ("No platform record holds this figure") with justification optional. Sending for review then recording the **first** acknowledgement left the report **in review** with "Sign-off recorded; the remaining gates are still open", the gate line reading `Handing-over signatory ✓ · Receiving signatory`, and the button advanced to the second gate — one acknowledgement is not a handover. The second flipped it to approved, frozen (fields disabled, edit and Regenerate gone).

**PDFs (all three, letterhead + grids + sign-offs).** Rendered server-side rather than downloaded. Activity 41.6 KB, Monthly 44.3 KB, Handover 43.1 KB, all valid `%PDF-`. Monthly prints both grids (the activity with its headcount of 3; indicator rows with `Participants reached — 7`) and a sign-off block with name, role, timestamp and facts version. Handover prints all seven deliverable columns with the edited cell marked, and **both** acknowledgements — `handing_over L. Ibrahim / Outgoing field coordinator` and `receiving Dr. S. Mohammed / PHC Director` — each with its own date and facts v1. No Python-repr leakage in any of them.

Activity and Monthly were approved through the service layer to reach their PDFs (export is approved-only); Handover's dual acknowledgement was driven entirely through the UI.

### Checkbox audit (2026-07-27)
Two phase-20 tasks were ticked before they were true. Found by re-reading the task list against the code rather than against the commit messages.

- **Variance was never implemented** — the task says "budget vs spent **with variance**" and nothing computed the difference. Now built as a declared `DerivedElement`: variance cannot come from a facts builder because it depends on the *effective* amounts, which only exist at serialization time. It resolves twice — `value` from the effective figures and `deterministic_value` from the facts figures alone — so a reviewer sees both the variance the report asserts and the one the platform's numbers imply. It is read-only: there is nothing to justify about a subtraction, and a variance that drifted from its operands would make the report lie about its own arithmetic. Missing operands give `None`, not a misleading zero.
- **Evidence-link pickers were never built** — moved to phase 21 (see the task line above and that phase's notes).
- One deviation, deliberately kept: the task says "PDF templates with org logo header **per template**"; there is one shared `report.html` that renders the letterhead and logo for all four. Per-template files would duplicate the letterhead four ways for no gain. The logo path (`{% if org.logo_url %}`) is still unexercised because the dev organization has no logo uploaded.
