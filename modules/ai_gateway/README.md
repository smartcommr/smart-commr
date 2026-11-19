# ai_gateway — the optional local-AI tier

**Status: Tier A shipped (phase 22). Tier B shipped (phase 23).**
**Off by default.** `AI_TIER=none` is a supported configuration, not a degraded
one: the instance loses the "Draft with AI" buttons and the "Digitize photographed
sheet" action, and nothing else.

## Purpose (P-ADR-006/007, SAD §5.5/§7.3)

A **single choke point** for every prompt the platform sends a model. All prompts,
guardrails, model pinning, redaction and job orchestration live behind this
module's `services.py`; no other module talks to an inference server, and
`make lint-imports` enforces that (`the inference client is the gateway's alone`).

- **AI is optional and self-hostable.** The tier targets a local model in an opt-in
  compose profile, so an instance runs with no external API dependency and no data
  egress (W-NFR-008: no new mandatory containers).
- **Privacy is one function, not a convention.** `prompts.build_prompt` whitelists
  what reaches a model. Everything is audited (`audit.services`, W-SYS-041).
- **AI output is advisory.** It never writes an approved record or bypasses the
  review gate (§7.5). Every draft passes the numeric post-check and a human.

## Layering — the gateway sits *below* its callers

```
reporting · monitoring  ──calls down──▶  ai_gateway  ──▶  media_svc · identity · audit
```

This is the inversion that makes the tier safe to reason about. `ai_gateway`
cannot import `reporting` or `monitoring`, does not know what a report or an
attendance sheet is, and **cannot write a draft or a transcription anywhere** — it
records the output on an `AIDraftJob` and the calling surface collects it. Records
are referenced by soft UUID (`surface` + `subject_id`), never by FK. Nothing in the
module imports another module's models (W-BE-001).

It sits one layer above `media_svc` for exactly one reason: a vision job must read
the photograph it was pointed at, and the sanctioned way to get bytes out of object
storage is `MediaService.read_bytes` (P-ADR-008). Nothing above it moved.

## Tier A: facts-grounded report drafting (SAD §7.3)

> The model writes sentences; the database writes numbers.

1. `reporting` computes every figure deterministically into a versioned facts
   document (W-REP-002) — this happens with or without AI.
2. `AIGatewayService.draft_section(...)` builds a prompt from **exactly two
   inputs**: the facts document, and the section's `{key, label, help_text}` brief.
   No submissions, no user record, no scope object.
3. The job runs on Celery (`run_draft_job`) against the Ollama sidecar.
4. `reporting` collects the finished draft, watermarks it
   (`ai_drafted`, `model_tag`, `prompt_version`, `facts_version`) and runs the
   **numeric post-check**: every numeral in the prose must literally occur in the
   facts document, or approval is blocked (W-REP-003).
5. Approval stamps the whole provenance chain (P-QA-7).

The four guardrails — only the provided facts, no arithmetic, omit absent topics,
follow the template's structure and language — are stated to the model in
`prompts.GUARDRAILS` **and** enforced by something that does not depend on the
model obeying them. That is the point: rules 1 and 2 are caught by the post-check,
rule 3 by the post-check flagging invented figures, rule 4 by the human edit gate.

### Versioned prompts

`prompts.PROMPTS` resolves most-specific-first: `<template>.<section>` →
`<template>` → `default`. Every template carries a version, and a job stores the
resolved `prompt_version` plus the literal payload that was sent. **Editing a
template's text means bumping its version** — an approved report cites the
instructions that produced it, and rewriting them retroactively makes the citation
a lie. Same discipline as a published form schema.

## Tier B: attendance sheet transcription (SAD §13, P-ADR-007)

> The model reads characters; validators and a human decide what is committed.

1. `monitoring` uploads a photograph through `media_svc` and calls
   `AIGatewayService.extract_table(media_id, contract)`. The **contract** is a list
   of `{key, label, type}` columns — the gateway is never told the sheet records
   attendance, and never sees the community, the project, or any expected roster.
   A model shown the answer reproduces it, which would make the transcription
   worthless.
2. The job (`run_extract_job`) preprocesses the image (`vision.preprocess` —
   deskew + contrast, OpenCV when installed, Pillow otherwise) and calls the VLM
   with `format: "json"` and temperature 0.1.
3. `tables.normalize` coerces the answer into `{rows: [{index, cells}], header}`
   with one confidence per cell. **A cell the model did not produce is null with
   confidence 0.0, never a guess.** Text is passed through verbatim: no case fixing,
   no phone reformatting — normalizing a transcription is how a misread becomes
   invisible.
4. `monitoring` collects it, runs its own deterministic validators (row count vs
   the sheet's stated total, the 11-digit NG phone regex, in-session duplicates),
   and locks the commit until a reviewer has been down every row (P-ADR-007).

The prototype's decisive finding governs the whole design: a misread name carried
**0.88 confidence**, above any sane threshold. Confidence highlights; it never
gates. That is why the lock is a full-sheet review rather than a score, and why the
validators catch what the model cannot — row 9's 10-digit phone was transcribed
*correctly*; the page itself was wrong.

## Running it

```bash
# envs/.env
AI_TIER=a                                  # or `b` for drafting + vision
AI_TEXT_MODEL=qwen2.5:7b-instruct-q4_K_M   # pinned; never a floating tag
AI_VISION_MODEL=qwen2.5vl:7b               # Tier B only; +12 GB RAM (SAD §8.1)

make docker-ai              # dev stack + the Ollama sidecar (pulls the model(s) once)
AI_EXTRAS=1 make docker-ai  # …and OpenCV, for Tier B's deskew (requirements-ai.txt)
```

`GET /api/v1/ai/capabilities` reports `{tier, drafting, vision, model_tag,
vision_model_tag, reachable, vision_reachable, …}` and drives every AI affordance
in the frontend. Tier B with a blank `AI_VISION_MODEL` advertises `vision: false` —
a half-configured tier must not offer a button that fails inside a worker. The sidecar binds
inside the compose network only — 11434 is never published.

Tests run against a stubbed client (`AIGatewayService.run_draft_job(job_id,
client=...)`); CI must never require a GPU or a model download.

## Before enabling a model

Audit its licence against P-ADR-009 (models are *pulled* under their own terms,
never bundled with this Apache-2.0 codebase), and for Tier B run the SAD §13.1
benchmark on real sheets before anyone quotes an accuracy number.
