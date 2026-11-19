# Phase 27 — Submission payload display resolution

## Status: ☑ done

## Goal
A reviewer opening a submission sees the record the way its own tool presents it,
not the way Postgres stores it: the form's sections, the form's labels, and every
option code, entity id and media id resolved to the name a human recognises. The
raw payload stays on the wire beside it, unchanged, for the machine consumers that
depend on it. Discovered work (review session, 2026-08-18), follows phase 26 —
phase 5 shipped FR-W-040's detail drawer as a raw JSONB dump and the phase closed
with the requirement's step 2 unmet.

## Requirement IDs
W-SYS-040, FR-W-040 (step 2), W-SYS-002 (detail scoping), W-SYS-013, P-ADR-004,
P-QA-5; arch §7.2, §7.5.

## Depends on
Phases 5 (forms engine + review workflow), 17b (rendering contract v1).

## Tasks
- [x] `refdata.services.names_by_ids(entity, ids)` + `option_labels(list_codes)` —
      batch, unscoped/ungated reads with the reasoning `states_by_ids` documents;
      `option_labels` deliberately includes deactivated items, so an answer
      captured against a since-retired option still reads as the label the
      capturer saw
- [x] `projects.services.CommunityService.names_by_ids(ids)`
- [x] `media_svc.services.MediaService.describe_many(ids)` — batch `describe`, no
      signing (a review drawer must render when object storage is down)
- [x] `modules/forms_engine/display.py` — `describe_payload(tool_code,
      form_version, payload)`, re-exported as `FormsEngineService.describe_payload`.
      Three passes (pure walk → batch resolve → fill), so the query count does not
      grow with the payload. `rendering.py` stays pure; the I/O lives here
- [x] Entity-resolver registry: `register_entity_resolver(entity, fn)` with
      batch `fn(ids) -> {id: label}`. Down-layer entities (geo, organization,
      health_facility, community) seeded through the same dict as the up-layer
      ones, so there is one code path and one degradation story
- [x] `workflow.services.submission_labels` + `register_workflow_display_resolvers()`
      from `WorkflowConfig.ready()`; `mobilization.services.stakeholder_labels` /
      `dip_day_labels` + `register_mobilization_display_resolvers()` from
      `MobilizationConfig.ready()`
- [x] `workflow._serialize(detail=True)` gains `display` beside the untouched
      `payload`; `list_queue` and `approved_delta` deliberately unchanged
- [x] **`get_submission` is now geo/project-scoped** — see Notes
- [x] `scripts/coverage_gate.py`: `EXTRA_FLOOR` holds `display.py` to the same 85%
      statement floor as a `services.py`
- [x] FE: `DisplayTree` types in `features/review/api.ts`; new
      `features/review/SubmissionAnswers.tsx`; `ReviewPage`'s drawer becomes an
      **Answers | Raw JSON** tab pair; `pickLabel()` added to `render-contract.ts`
- [x] `make openapi` — no serializer changed, `schema.d.ts` unmoved

## Acceptance
- [x] pytest: every one of the 15 golden documents renders, with no payload key
      left unaccounted for
- [x] pytest: mob09's six groups over the single `sections` property render all 24
      children and produce no spurious extras; a key no binder claims still surfaces
- [x] pytest: version binding — a v1 submission renders v1's labels after v2
      publishes with the field reworded (P-QA-5)
- [x] pytest: query count identical for a 1-row and a 40-row repeatable payload
- [x] pytest: unregistered entity, a resolver that raises, and a dangling id all
      degrade to the raw id; unknown widget renders as a scalar; a missing schema
      reports `unavailable` with the payload intact
- [x] pytest: `0` and `False` are answered, not empty; a hidden field that kept a
      value is shown and marked
- [x] pytest: queue rows carry neither `payload` nor `display`; `approved_delta`
      payload byte-equal
- [x] pytest: supervisor A cannot fetch supervisor B's submission by id
- [x] vitest: unresolved reference keeps its raw id; repeatable renders one card per
      row; system/extra values reachable, never dropped
- [x] Full suite green (**1173 passing** before this phase's additions);
      `make lint`, `make lint-imports` (17) green

## Notes / decisions log
- **The resolver lives in `forms_engine`, not `workflow`, and not the frontend.**
  It belongs beside the contract that defines the vocabulary it reads. Client-side
  resolution was rejected on three counts: the FE's `listFormSchemas()` returns
  only the latest published version per code, so a v1 answer would render through
  v2's labels (P-QA-5); `/refdata/geo/<kind>/<uuid>` implements `patch` only, so
  naming a 40-row repeatable's settlements would be 40 round trips; and the rule
  would then exist three times (web, Flutter, PDF) instead of once.
- **Registry rather than imports, for the same reason `projects` teaches
  `identity` how to name a project.** `stakeholder` and `dip_day` (mobilization)
  and `submission` (workflow) all sit above `forms_engine`. The resolvers are
  batch (`ids -> {id: label}`) because a repeatable group of 40 households each
  naming a settlement is otherwise 40 lookups. Registration happens in `ready()`
  and the registry is only ever read at call time — `forms_engine.ready()` runs
  first, so an import-time read would find it empty.
- **Nothing in `display.py` raises.** An unresolvable document, an unregistered
  entity, a resolver that throws, a storage outage — each degrades to the raw id
  or to `unavailable`, with the payload still on the response and HTTP still 200.
  A reviewer must be able to act on a record, including a broken one. Same
  discipline as `identity.resolve_projects`, which swallows resolver failures so a
  reporting seam can never break a login.
- **`display` sits *alongside* `payload`, never replacing it.** The raw view is the
  escape hatch for the first time a document renders wrong in production, and it is
  the fallback the FE shows when `unavailable` is set. `approved_delta` — the DHIS2
  middleware's feed, frozen under the phase-24 integration contract — was left
  strictly alone, with a byte-equality test guarding it.
- **`list_queue` was left alone too.** Its docstring records a measured 550 ms
  against a 500 ms budget at 50k rows; resolving 50 payloads to build a page would
  spend that budget twice over. A test asserts queue rows carry no `display`, so
  nobody later adds it as a convenience.
- **Falsy answers are answers.** `yes_no` binds `("boolean", "string")` and rep07
  is full of legitimate zeros, so the walk uses a `_MISSING` sentinel and
  `key in payload`, never truthiness. Getting this wrong shows a reviewer a dash
  where the capturer recorded a real "No" — the one bug here that could change a
  verdict.
- **Card titles are computed after resolution.** `item_label_field` may name a
  `select_one` (rep07 titles vaccine cards by one), so computing titles during the
  walk would give a column of headings reading `bopv, bopv, mopv2`.
- **Skip logic is evaluated per scope.** Contract §6: a group/repeatable child's
  condition names sibling children, not top-level fields. A hidden field whose
  value survived anyway is rendered and marked `hidden` rather than dropped —
  that discrepancy is precisely what review is for.
- **Security fix carried in this phase: `get_submission` was never scoped.** It
  checked `authorize(REVIEW_SUBMISSIONS)` and then fetched by id, unlike
  `list_queue` and `approved_delta` which both call `scope_queryset`; no test
  covered it. Any reviewer with the permission could read any submission in the
  instance. Resolving names does not widen the hole but makes it legible — a wall
  of UUIDs disclosed nothing readable, "Rurum ward, Kano" does — so the same
  `scope_queryset` call was added here, with the scoping test the queue already had.
- **The coverage gate only ever looked at `*/services.py`.** That is a good proxy
  for "where the logic is", but `display.py` is a whole feature in a file the gate
  would have measured by the aggregate alone. `EXTRA_FLOOR` now names it; the
  mechanism is there for the next such file.
- **Golden corpus deliberately not extended.** `tests/golden/rendering/` is shared
  verbatim with the mobile repo and is about *capture*; the display tree is a web
  review presentation. Adding a file there would imply the Flutter team owes an
  implementation of it. The relationship is the inverse — `test_display.py`
  *consumes* the corpus, asserting every shipped document renders.
- **Bilingual labels pass through; resolved values are English.** Field labels ride
  as the render block's own `{en, ha}` so the FE localizes them, but resolved value
  text is a single string: `ha` ships empty across the whole corpus today
  (contract §8) and there is no locale plumbing between FE and BE at all. Adding a
  `locale` argument to `describe_payload` is additive when Hausa labels land.
- **`Badge` capitalizes by default**, which would render an author's "bOPV" as
  "BOPV". Every badge on this screen carries `normal-case`; reference-data labels
  are shown exactly as they are spelled.

## Follow-up / discovered work
- [ ] The rest of FR-W-040 step 2, deliberately out of this phase's scope: the
      geotag on a **mini-map** with its accuracy radius (needs a map dependency
      weighed against the 300 KB gz bundle budget), **media inline** (thumbnails
      for `photo`, a player for `voice_note` — dormant until a document uses those
      widgets), and **validation flags surfaced** on the offending fields.
- [ ] `projects.CommunityService.export_rows` resolves geo FKs to names but leaves
      `accessibility_status` / `security_situation` as raw option codes in a CSV a
      human reads. `refdata.services.option_labels` now exists to fix that.
