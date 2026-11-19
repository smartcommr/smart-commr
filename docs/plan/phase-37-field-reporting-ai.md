# Phase 37 — Field reporting: AI project synthesis and enhanced narratives

## Status: ☑ done

## Goal
The two AI features asked for on 2026-09-03, both Tier A and both through the existing
gateway: a **Project Synthesis Report** generated over the approved field reports of a
project and period, and an **enhanced narrative** of one field report — the officer's
own text expanded into robust prose grounded in the facts. Neither invents a new AI
path: a synthesis is a Studio report whose facts document is a digest of the field
reports, drafted section by section under the same guardrails and numeric post-check;
an enhancement is a draft job with a different brief whose result lands *beside* the
author's sections, never over them.

## Requirement IDs
**W-REP-011** (new), **FR-W-075** (generate a project synthesis). Decision recorded
2026-09-03: the synthesis output is a Studio report instance (editable, approvable,
exportable), not a one-off document.

## Depends on
Phases 22 (Tier A), 36.

## Tasks
- [x] `ReportTemplate.PROJECT_SYNTHESIS` + `TemplateSpec` (seven sections, `sources.*`
      prefill, one gate); the gallery tile locks with the tier (`requires_ai`)
- [x] `SynthesisFactsBuilder` — approved field reports in scope, digested per report
      (community, LGA, period, submitter, justified figures, plain-text sections) under
      `SYNTHESIS_MAX_REPORTS` / `SYNTHESIS_SECTION_CHARS` / `SYNTHESIS_DIGEST_CHARS`,
      with `notes.truncated` and `meta.notes`; plus the period's platform facts
- [x] `create_report` for the synthesis template: scope = the list's filter (templates,
      community, lga, state, submitter), coerced and whitelisted; `source = synthesis`
- [x] `draft_all_sections` + `POST …/draft-all`
- [x] `JobSurface.REPORT_ENHANCE`; `enhance.<template>` prompts (the officer's text in
      the brief); `enhance_report` / `collect_enhancement` / `update_enhancement` /
      `discard_enhancement`; `…/enhance` POST/GET/PATCH/DELETE; `permissions.can_enhance`
- [x] Export `?variant=enhanced` (PDF + Word) — approved, enhancement ready/partial, no
      open flags; provenance line names model, prompt version, facts version, reviewer
- [x] `client.generate` passes `num_ctx` (`AI_TEXT_CONTEXT_TOKENS`, default 8192);
      `job_dict` keys the vision fields on the attendance surface only
- [x] `project_synthesis.*` and `enhance.*` prompt entries (append-only; library
      version unchanged)
- [x] Web: "Generate project report (AI)" from the Field Reports toolbar (dialog
      prefilled from the filters), "Draft all sections" in the synthesis editor,
      "Enhance with AI" + side-by-side narrative with flags + Discard, enhanced export
      variants in the export menu

## Acceptance
- [x] Without the tier the synthesis tile is locked, creation returns
      `SERVICE_UNAVAILABLE`, `can_enhance` is false, and the rest of the suite is unchanged
- [x] The digest holds **only approved field reports in scope**, attributed by community
      and period, and says how many it omitted when the budget bites
- [x] "Draft all" queues every draftable section; each draft's prompt carries the digest
      and the synthesis brief
- [x] An enhancement lands beside the author's sections (which are untouched), with the
      officer's text in the model's guidance; an invented figure is flagged; a reviewer
      can fix it; the enhanced export is refused while a flag is open and renders once
      approved; discard empties it
- [x] **The author's `sections` are never modified by an enhancement** — the assertion
      this phase exists to make
- [x] On the web: the synthesis dialog, draft-all, the side-by-side narrative
- [x] `make test` (1473 → 1484), `make lint`, `make lint-imports` (17 kept),
      `make coverage`, `make openapi`

## Notes / decisions log

### A synthesis is a report, so it needed no new machinery
Facts builder, template spec, `draft_section`, the post-check, approval, PDF and Word —
all existing. The only genuinely new thing is the digest, and the digest is a facts
document like any other, which is what lets every numeral in the synthesis be checked
against it.

### The digest is budgeted, and the budget is written down
A 7B model has a window. Forty reports × 600 characters per section ≈ 6k tokens fits
the 8k `num_ctx` this phase starts passing; a project with four hundred reports gets
the newest forty and a `meta.notes` line saying so, which the facts panel shows. Silent
truncation by Ollama — the head of the prompt, where the guardrails live — was the
failure to design against.

### The officer's text rides the section brief
The gateway whitelists exactly three section-spec fields; `help_text` is the one
free-text channel, and it already exists for exactly this — telling the model what the
section is for. Putting the officer's paragraph there means no new gateway input, no new
whitelist entry, and the guardrail statement ("only facts and a section brief reach the
model") stays literally true.

### Enhanced text lives in `enhancement`, never in `sections`
The author's words are the report until a reviewer says otherwise. An enhancement that
overwrote them would make "as reported from the field" false on every export. The
reviewer may adopt an enhanced paragraph by pasting it into the section — an ordinary
edit, recorded as one.

### Found by running it
`html.escape` turns an apostrophe into `&#x27;`, which the numeric post-check reads as
the numeral 27. Both the ingest and the enhancement now escape with `quote=False`.

### Left deliberately
**No automatic adoption** of enhanced text; **no synthesis over web-authored reports**
(the digest is field reports by definition; widening is one filter). **Live-model
acceptance** still waits on the text-model choice (phase 22's open item).
