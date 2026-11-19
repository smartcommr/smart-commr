# Phase 36 — Field reporting: the review surface, filters, comments, Word and zip exports

## Status: ☑ done

## Goal
Phase 35 put a field officer's report into the Studio. This phase gives the web user
what they asked for around it (2026-09-03): a **Field Reports** view that lists who has
filed what, for which community, LGA and state, and when — filterable by template,
review state, geography, submitter, week, week range, month, month range, year or
dates; a reviewer who opens one sees the officer's words beside the facts panel, edits
them with provenance, leaves comments, approves; and exports the approved report to
**Word** as well as PDF, with letterhead, header, footer and page numbers — singly, or
as a **zip of Word documents** for a selection, a filter, or everything.

## Requirement IDs
**W-REP-009** (new — list, filters, facets, comments, edit provenance, close-out),
**W-REP-010** (new — .docx, zip bundle, approved-only), **FR-W-073** (review a field
report), **FR-W-074** (bulk export). Decision recorded 2026-09-03: **exports are
approved-only**, single and bulk; the bundle skips unapproved rows and says how many.

## Depends on
Phase 35.

## Tasks
- [x] `list_field_reports` — filters `template · project · report_state · state · lga ·
      community · submitted_by · week · week_from/to · month · month_from/to · year ·
      period_from/to`; `_period_window` resolves the period filters to one overlap
      window; `scope_queryset`; `limit`/`offset`; `comment_count` annotated
- [x] `field_report_submitters` / `field_report_communities` facets (each ignores its
      own dimension); `_summary` carries `source`, `community`, `submitted_by`,
      `submission_id`, `comment_count`, `has_enhancement`
- [x] `ReportComment`: `list_comments` / `add_comment` / `delete_comment` (author-only
      soft delete, audited, allowed on approved, refused on superseded); `_detail`
      carries `comments`, `field_grids`, `submission`, the widened `permissions`
- [x] `edited_after_submission` provenance; the first reviewer edit or comment **claims**
      the mirrored submission (`CLAIMED_IN_REPORTS_STUDIO`); approval **closes** it
      (`APPROVED_IN_REPORTS_STUDIO`) in the same transaction
- [x] `_render_context` shared by PDF and Word; `report_render.build_report_docx`
      (letterhead with the organization logo read once, header, footer with
      template · community/project · period · page X of Y, figures with edit notes,
      prefill grids, field grids, prose with its provenance line, evidence, approval
      stamp); `report.html` gains the same rows; `get_item` template filter
- [x] `export_docx`; `export_pdf` gains `?variant`; both approved-only
- [x] `field-reports` bundle resource: `bundle_summary` (`included`,
      `skipped_unapproved`, `capped`, `refused`), `build_field_report_bundle` (one .docx
      per approved report + `manifest.csv`), `ExportFormat.ZIP/DOCX`, `ExportJob.meta`,
      `EXPORT_ASYNC_BUNDLE_THRESHOLD`, `FIELD_REPORT_ZIP_MAX`; `start_export` honours a
      resource's `formats` and refuses an empty or oversized bundle before a job exists
- [x] Routes: `reports/field`, `reports/field/submitters`, `reports/field/communities`,
      `…/comments[/<id>]`, `…/export.docx`, `exports/field-reports` (ids or filters);
      `make openapi`
- [x] Web: Field Reports tab (URL-driven filters, State → LGA → Community cascade,
      submitter facet, period modes with week/month inputs and a Select fallback),
      `DataTable` selection, selection toolbar + `useExportJob`, editor additions
      (field header, export menu, edited badge, comments rail, field grids),
      `OfficialPoolPanel` download through `downloadBinary`, route permission widening,
      e2e 13
- [x] Docs: FR-W-073/074 flows in FRD-W

## Acceptance
- [x] Every filter narrows the list as named; every period filter is an **overlap**;
      `report_state` defaults to everything but superseded; a geo-scoped user sees only
      their communities' reports; pages are stable
- [x] A comment lands on the report or a section, counts on the list row, is removable
      only by its author (soft), and claims the submission on a field report in review
- [x] A reviewer's edit sets `edited_after_submission` and keeps `submitted_text`;
      approving closes the submission and publishes `submission.approved`; open flags
      still block
- [x] **Only an approved report renders to Word or PDF; a bundle of three with one
      unapproved yields two documents and `skipped_unapproved: 1`** — the export gate
      the user chose
- [x] The Word document is valid OOXML with letterhead, header, footer fields, the
      worker's grids, the prose with its provenance line and the approval stamp; a
      web-authored report renders too
- [x] An empty or oversized bundle is refused before a job exists; a large one goes
      async and a worker finishes it
- [x] On the web: filter, select, "Export selected as Word (zip)" downloads a zip and the
      toast names the skipped count; unapproved → export locked; comments post and
      delete; "Edited since submission" shows after an edit
- [x] `make test` (1432 → 1473), `make lint`, `make lint-imports` (17 kept),
      `make coverage` (86%), `make openapi`; `make fe-test` (109 → 128), `make fe-bundle` (177 KB gz of 300)

## Notes / decisions log

### `limit`/`offset`, not pages
The review queue and the audit explorer paginate this way; a third convention for the
same screen shape would have been a decision nobody needed. Default 25, ceiling 200.

### One render context for two formats
`export_pdf` built its context inline; `export_docx` would have copied it, and the two
documents would have drifted the first time somebody added a row to one. The context is
now one method, the PDF template and the Word builder read the same dict, and the
provenance lines ("Filed from the field by …", "Approved by …") are computed once.

### The logo is read once per bundle
`profile_render` omitted the logo because embedding it meant a network fetch
mid-request. For a zip of forty reports that would be forty fetches, so the service
reads the bytes once through the media seam and hands them to every document.

### The claim happens on the first touch, and it is where the correction window closes
A field officer can push a correction (§7.6) until a supervisor "claims" the record.
For a field report nobody claims from a queue, so the first reviewer edit or comment
does it. Deliberate: a correction landing while a reviewer is mid-edit would silently
replace what they are reading.

### Refuse before the job, not after
A bundle with nothing approved used to be a job that ran and produced an empty zip.
`bundle_summary` runs in `start_export` first and refuses with the reason ("None of
the selected reports is approved yet") — a `VALIDATION_ERROR` the client toasts.

### Left deliberately
**No `view_reports` role.** Both existing report permissions imply reading; a read-only
donor role is a role-seed change if eHA asks. **`OfficialPoolPanel` used `window.open`
on the presigned URL** — the exact failure the download route was written about; fixed
in passing on the web side.
