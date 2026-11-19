# Phase 21 — REP-03 Payment Sheet + official-pool report surfaces

## Status: ☑ done (2026-07-27)

## Goal
The isolated, role-gated financial-PII tool: participant payment disbursement sheets prefilled from committed attendance sessions, with NUBAN validation, field-level masking, and full view/export audit. Plus the official-pool surfaces for approved reports (list, filters, exports, dashboard chips).

## Requirement IDs
W-REP-006, REP-03 field spec, FR-W-071.

## Depends on
Phases 17 (attendance) and 19 (reporting module patterns). Parallel with phases 20 and 22.

## Tasks
- [x] Models in `reporting`: `PaymentSheet` (attendance_session soft UUID ref, activity header auto from session, status), `PaymentRow` **relational** (attendee ref, name/designation auto, phone, account_name, account_number, bank_name, amount ₦ int, signature_present, excluded bool + exclusion_reason)
- [x] Prefill service: one row per attendee of the selected **committed** session via `monitoring.services` (FR-W-071); attendees are never deleted — mark excluded-with-reason so the session linkage stays complete
- [x] `validate_nuban` (10-digit) in `common/validators.py`; account fields required per paid row
- [x] Permission `MANAGE_PAYMENTS` + grant migration; the tool renders only for holders (W-UI-006), enforcement at the service layer
- [x] **Masking**: account numbers masked in every serializer path unless the caller holds `manage_payments` — the `view_pii` donor-guard precedent; masking is API-level, not UI-level
- [x] **Financial-PII audit class**: every list/detail view and every export emits an audit event (who, what, when) — W-REP-006 "every view and export audited"
- [x] XLSX/PDF export for finance via ExportService; totals computed; exports audited
- [x] Official pool: approved reports list with template/period/state filters, export menu; report dashboard chips (instances by template/state)
- [x] FE `features/payments/`: sheet list → new-from-session picker (committed sessions only) → row grid with NUBAN validation + totals; masked read view for non-finance roles never receives full numbers
- [x] **Evidence-link pickers (carried from phase 20).** Every narrative template declares an evidence element — REP-01 `mov`, REP-05 `mov`, REP-02 `photos_materials` — but nothing lets an author *choose* which MOVs the report cites: the element is inert, the editor filters `kind === "evidence"` out of the figures table, and the PDF prints every candidate from the facts document rather than a curated set. Build the picker (attendance sessions, supervision visits, media) over the phase-17 MOV machinery, store the selection as an override on the evidence path so it rides the existing provenance/audit route, and print only the selected items. Applies to all four templates, phase 19's weekly included
- [x] `make openapi` regenerated

## Acceptance
- [x] pytest: non-finance role gets masked account numbers from every endpoint shape and cannot export; finance role sees full values
- [x] pytest: NUBAN rejects non-10-digit; excluded rows require a reason and are retained
- [x] pytest: audit events for list view, detail view, and export; prefill matches the committed session's attendees exactly
- [x] pytest: sheets can only be created from committed sessions
- [x] pytest: an evidence selection is stored, survives a facts regeneration, and the PDF prints only the selected MOVs (not every candidate)
- [x] Manual: build a payment sheet from a seeded session, exclude one attendee, export XLSX, verify the audit trail — walked 2026-07-27 against `seed_demo` + a seeded MON-04 session: sheet prefilled 4 attendees, a 5-digit account number was refused inline, three rows completed (₦13,500), Hauwa Sani excluded with a reason and retained at ₦0, XLSX and PDF both rendered with the totals row and the exclusion reason, and the Audit Explorer showed Create · View (list) · View (detail) · Update ×2 · Export ×2 for `reporting.PaymentSheet`. Evidence picker and official-pool tab walked in the same pass.

## Notes / decisions log
- Single-role approval assumed for v1 (ADD-REP Open Item 3); if eHA finance requires a second-person step before export, it slots in as a status transition on `PaymentSheet` without model changes — record the decision here when confirmed. Shipped as `draft → finalized`: finalizing freezes the sheet (no edit, no delete) but keeps it exportable, and a second-person state drops between the two.
- **Two-tier read, one-tier write.** `manage_payments` is the tool: create, edit, finalize, export, and the only way to see a full account number. A report author (`manage_reports`) may list sheets and open one with every account number and phone masked, so the programme side can reconcile an activity without holding bank details. Without either code the API answers `FORBIDDEN`. This is what gives the masking layer a real caller instead of making it decoration — W-REP-006's "masked outside the role" is now a tested path, not an unreachable branch.
- **`manage_payments` is granted to the Instance Super Admin only** (migration `identity/0010`). Finance is not one of the five seeded roles, and quietly handing bank-detail access to Programme Manager / Supervisor would be the opposite of "restricted role access" — eHA's finance officer gets a purpose-made role at runtime (W-SYS-002).
- **"Committed session" = the session row exists and has attendees.** There is no separate committed flag on `AttendanceSession`: web entry, mobile venue capture and the Tier-B paper path (W-MON04-100) each create one only once the capture is confirmed, so existence *is* commitment. An empty session is refused (nothing to pay), and `attendance_session_id` is `unique` — two sheets over one session would be two disbursement records for the same people, which is a control worth enforcing in the schema rather than in a service check a retry can race.
- Excluding an attendee **zeroes the row's amount**. The row is retained with its reason (FR-W-071), but an excluded attendee is not paid, so leaving an amount behind would let the sheet's total disagree with what is disbursed. Totals are always computed from the payable rows, never stored.
- Audit metadata records *which* fields changed on which row and never their values — an audit log that quotes account numbers has copied the PII it exists to protect. `AuditVerb.VIEW` was added for this phase: reads are not normally audited (the log would drown), and it exists for the financial-PII class only.
- `PaymentRow` is deliberately **not** registered in the Django admin. The admin has no masking layer, so an inline of bank details would be a second, unaudited way to read financial PII.
- **Discovered defect, fixed here: `?format=` never reached our views.** DRF's content-negotiation `URL_FORMAT_OVERRIDE` claims the `format` query parameter and answers its own bare 404 for any value that is not a registered renderer — so `?format=png`, `?format=jpeg` and `?format=pdf` were silently 404ing the problem-tree and stakeholder-matrix downloads the FE already ships (`features/problems/api.ts`, `features/stakeholders/api.ts`), and would have done the same to the payment-sheet export. Fixed by setting `URL_FORMAT_OVERRIDE: None` in `config/settings/base.py` (the parameter is ours; nothing relied on DRF's version) with a regression test in `test_payment_endpoints.py`.
- The official pool's tabular export is **approved-only whatever the caller filtered by** (`ReportService._export_qs`) — an export leaves the platform (§7.5). `_RESOURCES` entries now accept an optional `permissions` any-of gate, used to keep `exports/reports` behind the Studio's own permissions rather than mere authentication.
- Report chips are gated on `manage_reports`/`approve_reports`, not `view_dashboards`: an unsigned report's existence is programme information, and the donor dashboard has no business knowing what is still in review.
- Added `MediaService.describe(media_id)` — metadata without minting a signed URL. `get()` always signs, so validating a cited file would have cost a round trip to object storage and failed when MinIO was unreachable; a signed URL is only needed when somebody opens the file.
- Payment-sheet exports are routed as `?format=xlsx|pdf` on one `…/export` path rather than the `export.xlsx` / `export.pdf` literals used elsewhere — viable only because of the `URL_FORMAT_OVERRIDE` fix above, and kept because the sheet has exactly one shape in two renderings.

### Evidence pickers
- **Evidence pickers arrived here from phase 20.** They were listed as a phase-20 task and wrongly ticked: the `evidence` prefill elements exist and the facts builders assemble MOV *candidates*, but no selection UI or storage was ever built, so a report cannot record which means-of-verification it cites. Moved rather than retrofitted under a closed phase because it is cross-cutting — it changes REP-01 (phase 19) as much as the phase-20 templates. Discovered 2026-07-27 while auditing the phase-20 checkboxes.
- **A selection is a prefill override on the evidence path**, so it rides the provenance/audit route every other edited element rides — no second storage concept, and `templates_registry` needed no new field (the picker is driven off `TemplateSpec.evidence_elements`, i.e. any element of `kind="evidence"`).
- Each selected item is stored as a **self-describing snapshot** (`{kind, id, label, date}`) rather than a bare id. That is what makes a selection survive a facts regeneration: the label prints from the selection itself, so a record the newest facts document no longer offers is still named in the PDF (and shown as `attached` in the picker) instead of vanishing.
- **The PDF now prints the selection only.** Previously it printed every candidate in the facts document — which asserted that a report verified itself with every session in its period, something no author had claimed. No selection ⇒ no MOV section (REP-02's `photos_materials` is ≥0), and an empty selection is stored as a decision distinct from "never chosen".
- **Three templates carry a picker, not four.** REP-01, REP-05 and REP-02 declare an evidence element; REP-04's field spec (ADD-REP §2) declares none — `key_objectives`, `deliverables`, `acknowledgement` — so it gets no picker rather than an invented requirement. The mechanism is template-agnostic, so one appears the moment the spec adds one.
- **Media leg**: REP-02 asks for photos and flyers, and no facts builder can enumerate them — nothing in the data model anchors a `MediaObject` to a project or period. So a `media` item is validated against `media_svc` instead of against the candidate list, and the FE attaches an upload directly. If eHA later wants a browsable media library per project, that is a media_svc anchoring change, not a picker change.
