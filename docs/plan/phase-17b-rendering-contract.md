# Phase 17b — Forms rendering contract v1

## Status: ☑ done

## Goal
The versioned rendering contract the SAD promises (§7.2, P-ADR-004) and the
Flutter build is blocked on: every published FormSchema document gains an
additive top-level `render` block — sections/wizard steps, field ordering,
widget hints, bilingual `{en,ha}` labels, pictogram/voice-help refs, option
sources, declarative skip logic — validated server-side at publication and
pinned by a golden corpus shared with the mobile repo. The web FormsPage
becomes the contract's reference preview. Discovered work (mobile build session,
2026-07-25), inserted between phases 17 and 18.

## Requirement IDs
P-ADR-004, arch §7.2/§9.4/§11.1, M-SYS-040/041, M-UI-002/003, FR-M-010/011,
W-MOB04-010..040 (full MOB-04 encoding + materializer).

## Depends on
Phase 17 (option lists incl. supervision lists; monitoring schemas).

## Tasks
- [x] `refdata.services.option_list_codes()` helper (option-list existence checks)
- [x] `modules/forms_engine/rendering.py`: contract vocabularies (20 widgets,
      appearances, constraints, keyboards, reference entities, skip ops) as
      constants; `validate_render(document, known_option_lists)` with machine
      error codes (RENDER_MISSING … BAD_LABEL); `is_visible(condition, answers)`
      reference skip-logic evaluator
- [x] Enforcement: `publish` requires a contract-valid render block; `create_draft`
      validates when `render` present (render-less drafts stay legal);
      `seed_form_schemas` validates all documents before writing (CommandError)
- [x] `docs/rendering-contract-v1.md` — the frozen spec (envelope, widget→behaviour
      table, option sources, skip-logic semantics, i18n, conformance, evolution +
      reserved keys)
- [x] All 11 seeded schemas enriched (`forms_engine/render_blocks.py`, attached by
      `build_documents()` in the seed command): mob02 (wizard, 9 steps A–I),
      mob05/07/11/12 (form + card lists), mob09 (sectioned A–H — groups sharing
      `property: "sections"` over the flat scorer object; section H computed via
      shared rule `needs_scoring_v1`; weightset_version/normalized hidden),
      mob10 (wizard, step_per_item), mon01 (mode system, all hidden), mon02
      (13 preset focus areas + additive item schema), mon04 (attendee card list +
      additive item schema)
- [x] **mob04 fully encoded from the skeleton** — real JSON Schema (7 sections,
      geo_point ≤50 m, 3 repeatable groups, option-list enums) + render block;
      payload validation now real (was accept-everything)
- [x] **mob04 materializer**: `projects.services.materialize_community` — approved
      submission → Community (+ influencers, organizations, profile JSONB),
      idempotent on new `Community.source_submission_id` (migration 0003);
      duplicate flagged not blocked (W-MOB04-040); savepoint +
      `SET CONSTRAINTS ALL IMMEDIATE` so unresolved geo never poisons the
      approval transaction; registered from mobilization's ready() (projects
      sits below workflow — it never imports it)
- [x] Golden corpus `modules/forms_engine/tests/golden/rendering/`: README,
      `documents/<code>.v1.json` (all 11), `skip_logic_cases.json` (27 cases),
      `widget_matrix.json` (generated from rendering.py)
- [x] `tests/test_rendering_contract.py` (32 tests): all documents pass
      validate_render + byte-match golden; widget matrix pinned; option-list refs
      resolve against seeded refdata; is_visible reproduces every golden case;
      render provably inert to payload validation; mob04 validates for real;
      negative fixture per error code; publish/draft gates; /sync/schemas ships
      render blocks
- [x] `tests/test_mob04_materializer.py` (4 tests): children created, idempotent,
      duplicate-flagged-not-blocked, unresolved geo never raises
- [x] FE: `features/forms/render-contract.ts` types + FormsPage **Rendered** tab
      (sections, bilingual labels, widget badges, option-source chips, skip-logic
      summaries) with SchemaFields fallback for render-less/system documents
- [x] `make openapi`; full `make test`/`lint`/`lint-imports`; browser check

## Acceptance
- [x] pytest: 11/11 documents pass validate_render with zero errors and match
      golden fixtures byte-for-byte
- [x] pytest: publish rejects render-less/invalid drafts (VALIDATION_ERROR with
      per-path errors); render-less drafts still creatable
- [x] pytest: pre-enrichment payloads still validate; schema violations still
      reject (render inert to Draft 2020-12)
- [x] pytest: skip-logic evaluator matches all 27 golden cases; every validator
      error code has a failing-fixture test
- [x] FE: enriched schema shows sectioned preview (browser-verified: MOB-02 as
      Wizard · 9 steps with pictograms, required badges, reference cascades);
      render-less/system documents fall back; typecheck + build green
- [x] Full suite green (**434 passing**); `make lint`, `make lint-imports` (13) green

## Notes / decisions log
- **Additive `render` key, JSON Schema untouched** — verified that
  `Draft202012Validator` receives the whole document and ignores unknown
  keywords; restructuring to the SAD §11.1 `fields[]` shape would have silently
  disabled payload validation. JSON Schema = validation truth; render =
  presentation truth; `validate_render` enforces their consistency.
- **Fields nest inside sections** (ordering = array position): no tool shares a
  field across sections; coverage checking removes the forgotten-field risk.
- **`property` on group fields**: MOB-09's scorer reads ONE flat `sections`
  object, but capture wants A–G screens — several render groups may bind slices
  of the same object property (each child key still covered exactly once).
- **Option labels never duplicated** — `option_list` sources resolve bilingual
  labels from the refdata stream (M-SYS-040); `ha` labels ship empty pending eHA
  translation (UNTRANSLATED warnings track coverage; renderers fall back to en).
- **Enriched documents shipped as updated v1** via the seed reconcile path (no
  production submissions exist); the golden snapshots make any future rewrite a
  conscious, reviewed act.
- REQUIRED_HIDDEN is waived for `mode: system` documents — machine-filled
  records are required-but-hidden by definition (mon01).
- Django Postgres FKs are INITIALLY DEFERRED — the materializer forces
  `SET CONSTRAINTS ALL IMMEDIATE` inside its savepoint so bad geo refs surface
  as catchable IntegrityErrors, not commit-time explosions.
