# Phase 5 — Forms Engine + Review Workflow

## Status: done

## Goal
Versioned form schemas validate payloads server-side; submissions move through the review state machine; supervisors get scope-filtered queues. This is the gate everything mobile-captured passes through.

## Requirement IDs
P-ADR-004, W-SYS-040, W-SYS-022 (completion), W-SYS-041 (review actions audited); architecture §7.2, §7.5.

## Depends on
Phases 1, 2, 4.

## Tasks
- [x] `forms_engine`: `FormSchema` model (code, version, JSON document, published_at; **immutable once published**); publication service; jsonschema server-side payload validation bound to the submission's capture version
- [x] Author + seed schema documents for the mobile-captured tools — MOB-02, 04, 05, 07, 09, 10, 11, 12 (MOB-05 fully encoded from its field table; the rest seeded as permissive skeletons, fleshed out in their own phases)
- [x] **Decide + record the materialization boundary per tool** (see Notes)
- [x] `workflow`: `Submission` model — (`device_id`, `client_uuid`) unique pair, tool_code, form_version, project/community FKs, payload JSONB, state enum `captured → queued → synced → under_review → approved | rejected | redo_requested`, review metadata (reviewer, reason code, ts), `supersedes` self-link
- [x] `workflow`: transition service — illegal transitions rejected (`error_code=INVALID_TRANSITION`); every review action carries a reason code and writes an audit event; `supersedes` link for edit-after-rejection (M-DATA-003 shape)
- [x] `workflow`: scope-filtered queue queries (supervisor sees own geo/project scope only)
- [x] FE: `/review` — queues with tool/state filters, detail drawer rendering the payload, approve / reject / request-redo with reason (W-SYS-040)
- [x] `make openapi` regenerated

## Acceptance
- [x] pytest: every legal transition passes; illegal transitions rejected with `error_code`
- [x] pytest: payload validation errors carry field paths; submission binds to its capture version even after a newer schema publishes (P-QA-5)
- [x] pytest: published schema cannot be mutated; new version required
- [x] pytest: queue scoping — supervisor A cannot see supervisor B's geography
- [x] Manual: review flow verified end-to-end via the test client (queue → detail → reject → 409 on re-review); FE `/review` builds

## Notes / decisions log
- **The detail drawer shipped as a raw JSONB dump** — FR-W-040 step 2 asks for a "sectioned read view of the payload", and the task above ("detail drawer rendering the payload") satisfied only the literal wording. A reviewer saw raw property keys, option *codes* and bare entity UUIDs. The human rendering — the form's sections and labels, every code and id resolved to a name — is **phase 27**, which also carries the scoping fix for `get_submission` (this phase scoped the queue but never the detail).
- **Layering correction: `workflow` moved above `forms_engine`** (was same-layer siblings). `workflow.services` must call `forms_engine.services.validate` to check a submission payload against its captured schema version, and same-layer siblings may not import each other. `forms_engine` is the lower/foundational piece (schemas + validation); `workflow` consumes it. Updated `pyproject.toml` layers and the `CLAUDE.md` diagram. (Same pattern as the Phase-2 identity move.)
- **New permission `manage_forms`** (form publication is a Programme Manager capability, SRD §1.4) added to `identity.enums.Permission` and granted to Instance Super Admin + Programme Manager via `identity/0006_grant_manage_forms`.
- **State machine (architecture §7.5)** implemented as a fixed transition graph in `workflow.services.ALLOWED_TRANSITIONS`: `captured→queued→synced→under_review→{approved|rejected|redo_requested}`; terminals have no outgoing edges. Review actions require `review_submissions`, require a reason for reject/redo, and are audited (verb `review`). A `synced` submission is auto-claimed into `under_review` before it is resolved, so both edges are legal transitions. Illegal transitions return `error_code=INVALID_TRANSITION` (HTTP 409).
- **Version binding (P-QA-5)**: `FormSchema` is immutable once `published_at` is set (model `save()` refuses document/version/code changes); `validate(code, version, payload)` always resolves the exact published version, so a submission keeps validating against its capture version after newer versions ship. A submission records `form_version` and never rewrites it.
- **Idempotency (P-QA-2)**: `(device_id, client_uuid)` is unique; `create_submission` returns the existing row on a repeat, so retried pushes cannot duplicate. (The full sync idempotency-key handling lands in Phase 6.)
- **Materialization boundary (per SRD §5.2 hybrid model).** A submission's payload is schema-validated JSONB. On **approval**, a per-tool materializer (registered via `workflow.services.register_materializer(tool_code, fn)` in that tool's phase; empty in Phase 5) promotes the payload. The decision per mobile-captured tool:

  | Tool | On approval → | Storage |
  |------|---------------|---------|
  | MOB-02 Mobilizer Screening | typed `MobilizerScreening` row | relational columns + arrays |
  | MOB-04 Community (mobile create) | typed `Community` row (+ influencer/org children) | relational (Phase 4 model) |
  | MOB-05 Stakeholder | typed `Stakeholder` row (quadrant derived + stored) | relational |
  | MOB-07 Resource Mapping | typed `ResourceMappingEntry` + `ResourceItem` rows | relational |
  | MOB-09 Needs Assessment | typed anchor row; `sections`/`sector_scores` stay **schema-validated JSONB** | hybrid |
  | MOB-10 Needs Prioritization | typed `NeedPrioritization` (+ `items[]`) | relational + JSONB items |
  | MOB-11 Problem Tree | typed anchor; `causes`/`effects` trees stay **JSONB** | hybrid |
  | MOB-12 Problem Analysis | typed `ProblemAnalysisEntry` rows | relational |

  Rule of thumb (from §5.2): anchor/query fields (community, status, dates, derived scores used in dashboards) become relational columns; grid/variable content stays schema-validated JSONB (migration-free when eHA adjusts columns). Only **approved** submissions are ever materialized — the un-reviewed pool never reaches dashboards/exports/prefill.
- **Seeded schemas** (`python manage.py seed_form_schemas`, idempotent): 8 tools published at v1. MOB-05 encodes the real field table (enums for sex/influence/interest, required set, `additionalProperties:false`); the others are permissive `{"type":"object"}` skeletons replaced in Phases 7–9. `quadrant` is intentionally absent from the MOB-05 payload — it is derived server-side (QuadrantService, Phase 7).
- Coverage: forms_engine.services 97%, workflow.services 94%; full suite 200 tests green (`make test`, `make lint`, `make lint-imports`, `make openapi`, fe typecheck/build).
- **Follow-up (tool display names + category):** `FormSchema` gained a `category` column (`ToolCategory`: mobilization/monitoring/reporting; all seeded tools = mobilization since this is the Mobilization Component) and each seeded schema now carries its **full workbook name** in `title` (e.g. `mob05_stakeholder` → "Stakeholder Identification and Mapping Tool"). The `code` stays the internal slug (URLs/payloads/materializer keys), so no reseed or submission migration was needed. Submissions serialize a `tool_name` (resolved from the schema title, batch-mapped in the queue) and the `/review` UI shows the full name with the code as a muted subtitle.

### First published second version — `mob02_screening` v2 (2026-08-06)

The version-binding machinery above (P-QA-5) had never actually been exercised: every
tool was seeded at v1 and the seeder was hard-coded to `version=1`. Publishing the NG
phone rule for MOB-02 is the first real use of it, so the mechanism grew the missing
pieces rather than a special case.

- **Why**: v1's `phone` asked only for a non-empty string, so a device could file a
  screening whose number nobody can ring — and the register links a Mobilizer *by
  phone*, so a junk number is a duplicate waiting to happen. The web serializer was
  tightened first (W-MOB02-030); this closes the same hole on the device.
- **Where the rule lives**: `properties.phone.pattern` in the JSON-Schema half — the
  contract's validation truth, which the device mirrors — **not** a render
  `constraints` entry. The render `constraints` vocabulary (`min`, `max`,
  `max_length`, `accuracy_m`, `max_seconds`) has no `pattern`, and adding one would be
  a rendering-contract change. As it is, the `render` block is byte-identical to v1 and
  the contract id stays `rendering-v1`.
- **One regex, two enforcers**: `common.validators.NG_PHONE_PATTERN` is imported by the
  seeder and used by `validate_ng_phone_number`, so the schema shipped to devices and
  the rule the web serializer applies cannot drift. It is ECMA-262-safe because the
  Flutter renderer evaluates it too.
- **Seeder now walks versions**: `SCHEMA_REVISIONS = {code: {version: document}}` and
  `build_documents()` is keyed `(code, version)`. v1 documents are untouched; the
  reconcile-during-development path still applies per version. Still idempotent.
- **Golden corpus** gained `documents/mob02_screening.v2.json`; the fixture test now
  pins `<code>.v<n>.json`. v1's fixture is unchanged, deliberately — a published
  version is frozen.
- **Rollout**: `/sync/schemas` ships every published row and the device caches by code
  with the highest version winning, so devices adopt v2 on their next pull with no
  sync-contract change. Records already captured under v1 keep validating against v1.
  A renderer that does not mirror `pattern` still captures; the server rejects on push
  with the rule in plain language (FR-M-050).
- **Communicated to the mobile team** through the additive changelog in
  `docs/rendering-contract-v1.md` §10, per the golden-corpus README's rule.
