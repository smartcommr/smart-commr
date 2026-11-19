# Phase 22 — AI Gateway Tier A: facts-grounded report drafting

## Status: ☑ complete

## Goal
The optional local-LLM drafting tier on the seams phase 19 built: the AI Gateway becomes the single choke point for prompts, guardrails, model pinning, and draft jobs; the Reports Studio gains per-section "Draft with AI". The model writes sentences; the database writes numbers (SAD §7.3). Instances without the tier lose the buttons and nothing else.

## Requirement IDs
SAD §7.3, P-ADR-006; AI arms of W-REP-001/003 and FR-W-070; ai_gateway README ADR shape.

## Depends on
Phase 19 (facts + post-check + Studio). Parallel with phases 20 and 21.

## Tasks
- [x] `ai_gateway` fleshed at its ADR-fixed shape: Ollama HTTP client (localhost sidecar, internal-only bind), `AI_TIER` env (none|a|b), pinned model tag env, `capabilities()` service + `GET /api/v1/ai/capabilities`
- [x] Versioned prompt templates (per report template/section): facts-only, no arithmetic, omit absent topics, follow template structure and language; stored versioned so audit can cite `prompt_version`
- [x] `AIDraftJob` model (report soft UUID ref, section, status, model_tag, prompt_version, facts_version, error); `draft_section(facts_doc, section_spec)` as a Celery job; `ai_gateway` added to `TASK_PACKAGES`
- [x] `reporting` calls **down** into `ai_gateway.services` (ai_gateway never imports reporting); drafts land in the section body watermarked `{ai_drafted: true, model_tag, prompt_version, facts_version}` (FR-W-070 step 3)
- [x] The phase-19 numeric post-check becomes the mechanical enforcement on `ai_drafted` sections — every numeral must literally occur in the facts document; unresolved flags block approval (W-REP-003)
- [x] Approval audit extends with the AI provenance: facts version, prompt-template version, model tag, approver (P-QA-7)
- [x] Compose `ai` profile: Ollama sidecar, volume-persisted model pulled from a configurable mirror on first enablement, version-pinned (SAD §8.3); no new mandatory containers (W-NFR-008)
- [x] Graceful degradation wired end-to-end: `AI_TIER=none` ⇒ capabilities empty, draft endpoints return `SERVICE_UNAVAILABLE`, FE renders no AI affordances (W-UI-006-style gating driven by the capabilities endpoint)
- [x] FE: per-section "Draft with AI" button, job progress, machine-drafted watermark banner beside the facts panel, re-draft after facts regeneration
- [x] `make openapi` regenerated

## Acceptance
- [x] pytest: with `AI_TIER=none`, the entire phase-19/20 reporting suite passes unchanged (degradation is a test, not a hope) — and the root conftest now *pins* the tier off, so a developer's own `AI_TIER=a` cannot make the baseline drift
- [x] pytest: with a stubbed Ollama, a draft lands watermarked with full provenance; audit on approval records facts/prompt/model/approver
- [x] pytest: a stubbed draft containing a numeral absent from facts is flagged and blocks approval until edited or justified
- [x] pytest: guardrail contract — prompt payload contains only the facts document + section spec (no raw submissions, no PII fields beyond facts content)
- [ ] Manual: enable the `ai` profile, draft a weekly report section against a live model, edit, approve — **outstanding**, and gated on the model choice below (see phase 25)

## Notes / decisions log

- **The gateway sits *below* its callers, not above.** The README shipped in phase 1 described `ai_gateway` as a top layer importing downwards. That is the wrong direction for this feature and has been inverted: `ai_gateway` now sits between `identity` and `refdata | media_svc` in the import-linter layers, so `reporting` calls **down** into it and the gateway is structurally incapable of importing `reporting`. Consequence, and it is the good kind: the gateway cannot write a draft into a report. It records the text on an `AIDraftJob` and the calling surface collects it — which is the honest shape for a suggestion that has to pass a permission check, a post-check and a review gate before it counts. Records are referenced by soft UUID (`surface` + `subject_id`), so Tier B's attendance sheets ride the same table without a second mechanism.
- **Two new import-linter contracts**: `ai_gateway.models is private`, and `the inference client is the gateway's alone` (nothing outside the module may import `ai_gateway.client` or `ai_gateway.prompts`). The second is redundant with the layering today; it is there so a violation reads as the rule it breaks — SAD §5.5's "no other module talks to the inference server" — rather than as a generic layering error.
- **Collection is a poll, not a callback.** `POST /reports/{t}/{id}/draft` queues; `GET` on the same route collects whatever finished, lands it, and re-runs the post-check. The Studio polls it only while something is in flight. When no broker is reachable the gateway drafts inline (the facts-build precedent) and `draft_section` lands the result before returning, so the flow completes on a bare `make run` without a worker.
- **`prompt_version` is a citation, so prompt text is immutable.** `prompts.PROMPTS` resolves `<template>.<section>` → `<template>` → `default`; each entry carries a version and a job stores both the resolved identifier and the literal payload sent. Editing a template's wording means **bumping its version** — an approved report names the instructions that produced it, and rewriting them retroactively makes the citation a lie. Same discipline as a published form schema.
- **`ai_drafted` survives a human rewrite.** Editing a machine-drafted section sets `edited_after_draft: true` and leaves `ai_drafted: true`. Provenance is a record of what happened, not a claim about the current text's authorship; the approval stamp carries both flags per section.
- **A draft that lands after approval is discarded, not applied** — an approved report is the official-pool artifact (W-REP-004). The job's provenance is kept either way, and the section shows why.
- **Model not yet chosen.** `AI_TEXT_MODEL` defaults to `qwen2.5:7b-instruct-q4_K_M` as a working placeholder. The actual selection still needs the P-ADR-009 licence audit and the SAD §14 Hausa-quality check (English fallback + human edit loop initially). `AI_MODEL_SOURCE` lets an instance pull from a mirror and re-tag locally, so provenance records one stable tag whatever the source. Nothing about the codebase changes when the choice is made — it is an env var.
- **"NONE" is the guardrail's escape hatch.** A model that finds nothing in the facts for a section answers `NONE` and the gateway lands an empty draft. Rule 3 (omit absent topics) needs a way to say "nothing", or the model invents one.
- **Forward-looking sections are told to write no figures at all** (`weekly.recommendations_next_week`, `monthly.recommendations_next_steps`, `activity.lessons_recommendations`). Recommendations describe what has not happened, so no fact can ground a number there — a numeral in one would flag on every save with nothing to correct it to.
- Tests run against a stubbed inference endpoint (`ai_gateway/tests/factories.StubClient`); the live-model smoke test is the manual acceptance item above. CI must not require a GPU.
- **Discovered work for phase 25**: the capability probe caches reachability for 30 s in the shared cache — fine for a single instance, worth a look when the release phase reviews cache keys. And `AIDraftJob` rows keep the full prompt (facts document included) forever; phase 25's retention pass should decide how long that provenance is worth its disk.
