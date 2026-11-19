# Rendering-contract golden corpus (rendering-v1)

Shared **verbatim** with the mobile (Flutter) repo — the same discipline as the
needs-scoring corpus. Both the Flutter renderer and the web preview must render
these documents per `docs/rendering-contract-v1.md`; the backend CI pins them.

| Artifact | Contract |
|---|---|
| `documents/<code>.v<n>.json` | The full published document (JSON Schema + `render`) per tool **version**, byte-identical to what `/sync/schemas` ships. Backend CI fails if the seeded document drifts from its fixture — schema changes must consciously update the fixture. A published version is immutable: a rule change adds `.v<n+1>.json` and leaves the earlier file exactly as it is, because records captured under it still validate against it (P-QA-5). |
| `skip_logic_cases.json` | Normative `visible_when` semantics. `forms_engine.rendering.is_visible` and the mobile evaluator must reproduce every case. |
| `widget_matrix.json` | The widget vocabulary as data (widget → JSON-Schema types, appearances, constraints). Generated from `forms_engine/rendering.py`; CI fails on drift. |

Rules: add files/cases — never mutate existing ones casually. A deliberate
contract change updates the fixture and the spec doc in the same commit, and is
communicated to the mobile team.

## Revisions made in place, before pilot

`mob04_community.v1.json` was **edited rather than superseded** on 2026-08-07:
`settlement_name`'s label became "Community name" (it holds the community's name,
not a settlement's — it is `Community.__str__` and half the duplicate key), and
`security_situation` became a `select_one` over the new `security_situation`
option list, its schema half moving from `minLength: 1` to an `enum`.

Edited in place again on **2026-08-11**, on the same reasoning and the same
pre-pilot licence: the "Accessibility & transport" section's two fields stopped
being free text. `road_accessibility` became a `select_one` over a new
`road_accessibility` list, and `transport_means` a `select_multi` over the
already-seeded-but-unbound `transport_type` — with `transport_means` moving from
`string` to `array`, which is the more disruptive half. Reported from the field:
prose cannot be counted, filtered or relabelled into Hausa, so "motorbike",
"Motorbike only" and "okada" reached the dashboard as three different answers.

That contradicts the immutability rule above, and it was a deliberate call taken
while the fleet was one bench handset: `seed_form_schemas` reconciles a published
row via `.update()` precisely for pre-pilot revisions, and the alternative — a v2 —
could not carry a *different render block*, since `build_documents()` attaches one
`RENDERS[code]` to every version of a code.

The cost, so nobody has to rediscover it: a capture already queued on a handset
under v1 with free-text security ("Stable") now fails validation on push, because
`WorkflowService.create_submission` validates against the submission's own
`form_version`. Outboxes were drained first. **Once real workers hold this app,
this route is closed** — a rule change then needs a v2, which needs
`build_documents()` taught to carry per-version renders first.

## Phase 39 (2026-09-09) — corpus 21 → 23

Two documents, both by the rules above rather than around them:

* **`mon04_attendance.v2.json`** — the session header gains the activity anchor
  (`activity_source_kind`, and `activity_source_id` for the two planned sources,
  cleared by skip logic for the third). v1 is **byte-for-byte unchanged** and still
  published: a record captured under it still validates against it (P-QA-5). Only the
  `session` section forks — the attendee card list is derived from v1 by
  `_with_section`, so that is true by construction rather than by promise.
* **`rep03_payment.v1.json`** — the payment sheet's field leg (W-REP-013). Its
  `session` section is the *same* field list MON-04 v2 renders, from one shared
  builder, because the server validates a payment sheet against the attendance for the
  same activity and the two must identify it identically.

## Phase 44 (2026-09-16) — corpus 23 → 24

* **`mob13_day_plan.v1.json`** — the Detailed Implementation Plan's field leg
  (W-MOB13-050): one day filed against a web-authored header. Introduces the
  reference entity `dip` (a plan *header*, from the `dip_plans` inbox key, sync
  contract §7.15); `widget_matrix.json` moves with it. Every field id is the
  `DIPDayPlan` column it lands in, so the materializer copies rather than maps.
  Nothing existing changed.

## Phase 45 (2026-09-17) — corpus 24 → 25

* **`mob13_day_outcome.v1.json`** — the day outcome (W-MOB13-060), a **system-mode**
  document like `mon01_row_update`: no sections, every property hidden, the schedule
  card is the UI and this is the wire shape (sync contract §7.16). `status` carries its
  enum because it is the model's fixed vocabulary, not an option list; `reason_code` is
  a plain string checked live against `day_outcome_reasons`.

## Phase 55 (2026-10-14) — corpus 27 → 28

* **`mob02_screening.v3.json`** — the screening asks for the discipline studied: an
  optional `discipline`, a `select_one` dropdown in the qualification step bound to the new
  `disciplines` option list (no enum pinned; W-SYS-013). Only the `qualification` section
  forks (`_with_section`); v1 and v2 are byte-for-byte unchanged.
