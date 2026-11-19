# Forms Rendering Contract — v1 (`rendering-v1`)

> **Frozen contract.** This document + the golden corpus at
> `modules/forms_engine/tests/golden/rendering/` are the build contract for the
> Flutter renderer and the web preview (P-ADR-004, SAD §7.2). Changes within v1
> are strictly additive (new optional keys, new widgets); anything breaking
> bumps the contract id to `rendering-v2` and ships as new document versions.
> Server enforcement: `forms_engine/rendering.py::validate_render` gates
> `publish` and `seed_form_schemas` — a schema cannot go live contract-invalid.

## 1. Document envelope

A published `FormSchema.document` has two halves in one JSON object:

| Half | Keys | Truth for |
|---|---|---|
| **JSON Schema** (draft 2020-12) | `$schema, type, title, properties, required, additionalProperties` | payload validation — server-side (`FormsEngineService.validate`) and the device's local mirror |
| **`render`** | see §2 | presentation — sections, ordering, widgets, labels, options, skip logic |

Validators ignore `render` (unknown JSON-Schema keyword); renderers ignore the
schema half except to mirror validation. Documents reach the device unchanged
via `/sync/schemas` (no sync-contract change); a submission binds permanently to
the document version it was captured under (P-QA-5).

"Mirror validation" means the keywords **inside `properties`** as well as the
top-level ones: `enum`, `minLength`, `minItems`, `minimum`/`maximum`, and
`pattern`. These are the field rules, and the device mirrors them so a field
worker is told offline, at the keyboard, rather than after a sync. `pattern` is
ECMA-262 — the same expression has to hold in Dart and in Python. A renderer that
does not yet mirror a keyword still captures and still syncs; the server rejects
the record on push with the rule in plain language (FR-M-050), so the rule is
never silently skipped, only reported later than it should be.

## 2. The `render` block

```jsonc
"render": {
  "contract": "rendering-v1",    // renderer MUST refuse unknown contract ids
  "tool": "MOB-02",              // display tool code (document `code` stays the slug)
  "title": {"en": "...", "ha": ""},
  "mode": "wizard",              // wizard | sectioned | form | system
  "sections": [ Section, ... ],  // ordering = array position
  "hidden": ["details"]          // properties deliberately not human-rendered
}
```

**Modes → capture shell:** `wizard` = one section per linear step with progress
dots (M-UI-002, e.g. MOB-02's 9 steps); `sectioned` = section list with
completion ticks, sections open full-screen (M-UI-003, e.g. MOB-04, MOB-09);
`form` = single screen; `system` = never rendered (machine-composed records,
e.g. `mon01_row_update` — carries no sections, every property hidden).

**Section:** `{"id", "label": {en,ha}, "pictogram"?, "voice_help"?, "fields": [Field,...]}`.
`pictogram` is a key into the shared pictogram registry (assets bundled in the
app for v1); `voice_help` an audio asset key (`mob02_bio_data.ogg` style).

## 3. Field entries

```jsonc
{
  "id": "qualifications",              // matches a JSON-Schema property (see `property`)
  "widget": "select_multi",
  "appearance": "tiles",               // widget-specific variant (§4)
  "label": {"en": "...", "ha": ""},
  "help":  {"en": "...", "ha": ""},    // optional inline hint
  "pictogram": "certificate",          // optional
  "voice_help": "mob02_q.ogg",         // optional
  "options": { ... },                  // §5 — required for select_one/select_multi/reference
  "visible_when": { ... },             // §6 — declarative skip logic
  "constraints": {"min": 0},           // §7 — per-widget numeric/geo/media constraints
  "keyboard": "numeric",               // numeric | phone | email | text (hint only)
  "item_label_field": "name",          // repeatable_group: child field titling each card
  "property": "sections",             // group/repeatable_group only: bind a different
                                       //   JSON-Schema property — several groups may share
                                       //   one object property (MOB-09's A–G over `sections`)
  "fields": [ Field, ... ],            // group/repeatable_group children (same shape)
  "rule": "needs_scoring_v1"           // computed only: the shared rule id
}
```

Required-field rendering: a field whose id is in the JSON-Schema `required`
array renders as required (and may not be `hidden` or conditionally visible in
v1). Whole-field coverage is machine-checked: every property appears exactly
once across `sections[].fields ∪ hidden`.

## 4. Widget vocabulary

Machine-readable: `tests/golden/rendering/widget_matrix.json` (generated from
`rendering.py`; CI fails on drift).

| Widget | JSON-Schema type | Appearances | Flutter behaviour (M-SYS-041: ≥48dp targets) | Web preview |
|---|---|---|---|---|
| `text` | string | — | single-line input | text cell |
| `longtext` | string | — | multiline + voice-note affordance [S] | textarea |
| `integer` | integer | `stepper` | numerals keypad; `stepper` renders a large −/+ target (REP-07 counter cards, M-REP-001) | number cell |
| `decimal` | number/integer | — | numerals keypad | number cell |
| `phone` | string | — | phone keypad; NG 11-digit local mirror | text cell |
| `email` | string | — | email keyboard | text cell |
| `date` | string (ISO date) | `month` | date picker; locale display, ISO stored. `month` is one `YYYY-MM` value (REP-02's reporting month) | date cell |
| `datetime` | string (ISO) | — | datetime picker | datetime cell |
| `date_range` | object {start,end} | `month` \| `week` | Two halves of one answer, so a control can refuse an end before its start. `month` is `YYYY-MM` granularity (MOB-18's timeline); `week` is one ISO week picked in one tap and **stored as its Monday and Sunday** as full dates (REP-01's period) — the payload is indistinguishable from a plain range; absent, full dates | "start – end" text |
| `select_one` | string (+enum) | `segmented` (2–3 opts) \| `tiles` \| `dropdown` | large segmented control / toggle tiles / dropdown | badge |
| `select_multi` | array of enum string | `tiles` | large toggle tiles, one column, pictogram per option (M-MOB02-020) | badge list |
| `yes_no` | boolean or string enum | — | large two-way segmented control | Yes/No |
| `geo_point` | object {lat,lng,accuracy_m,captured_at} | — | auto-fix on open, live accuracy readout, Accept ≤ `accuracy_m`, "Use anyway" stores a degraded flag — never blocks (§9.5) | lat/lng text |
| `photo` | string (media ref) | — | camera/gallery; EXIF policy §10.3 | filename |
| `voice_note` | string (media ref) | — | recorder, `max_seconds` cap | filename |
| `signature` | string (media ref) | — | signature pad | present/absent |
| `reference` | string (entity id) | — | entity picker over cached reference data; `parent_field` cascades (state→lga→ward→settlement) | entity chip |
| `repeatable_group` | array of object | `card_list` (default; add-card per FR-M-010) \| `step_per_item` (one item per wizard step, MOB-10) \| `preset_items` (rows pre-created from `options`, MON-02's 13 areas) \| `counter_sequence` (auto-numbered one-card-per-item counter flow with a persistent running-totals bar, REP-07 households — M-REP-001; **children-driven** since phase 47: the `n` child is auto-numbered, every `integer` child with appearance `stepper` is a large −/+ target, any other child renders below the steppers with its own widget and honours `visible_when` — REP-07 v2 sites carry a `select_one`, and the NC-1 reason unfolds once a child was missed) | card list / step flow / counter cards | nested table |
| `group` | object | — | inline field cluster; with `property`, several groups merge into one payload object | nested table |
| `computed` | any | — | read-only, device-computed by the named shared `rule` (constants ride the reference stream) | badge |

Degradation rule: an unknown widget (from a future additive v1.x) renders as
`text` (scalar) or is skipped (structured) — never crashes capture.

## 5. Options sources

Option **labels are never duplicated into documents** — codes resolve against
reference data the device already syncs (M-SYS-040). Label resolution order:
device locale → `en` → raw code.

| source | shape | resolution |
|---|---|---|
| `option_list` | `{"source":"option_list","code":"qualifications"}` | bilingual labels **and codes** from the cached refdata OptionItems. A bound property carries **no** JSON-Schema `enum` — the list is the validation truth (see §5.1) |
| `reference` | `{"source":"reference","entity":"settlement","parent_field":"ward"}` | entity picker over the reference stream; `entity` ∈ widget-matrix list; `parent_field` filters by the named sibling field; `entity:"submission"` adds `"tool":"mob09_needs"` (locally-linked source records, client_uuid remap per M-DATA-004); `entity:"dip_day"` picks from the cached `dip_schedule` inbox payload (REP-06/07); `entity:"dip"` picks a plan **header** from the cached `dip_plans` inbox payload, every status (MOB-13 day plan, sync contract §7.15) |
| `inline` | `{"source":"inline","items":[{"code":"x","label":{en,ha}}]}` | tiny non-refdata sets only; validator-warned |

### 5.1 A bound property carries no `enum` (since 2026-08-27)

The `enum` used to be the validation truth for a bound field's codes, with the option
list supplying only labels. That could not hold, because the two halves have different
lifetimes: a published document is immutable (P-QA-5) and an option list is editable at
runtime by design (W-SYS-013). So the moment an admin edited a vocabulary the two
disagreed, and the disagreement was silent in both directions —

* a code they **added** was dropped by the renderer (it is not in the `enum`) and
  refused by the server on push, so the new option simply did not exist;
* a code they **retired** was still in the `enum`, so the renderer *re-appended* it
  with a machine-humanised label and no `label_ha`, and the server still accepted it.

Now: `seed_form_schemas` strips the `enum` from every property whose render field binds
`options.source == "option_list"`, and the server checks those values against the live
list (`forms_engine.bound_options`). A renderer therefore shows exactly the list's
active items, and nothing else.

What did **not** change: the shape is still the schema's business. `type`, `minItems`,
`minLength` and the rest stay, and only the vocabulary moved. Nor did the contract id:
eleven bound fields already carried no `enum` before this, so a renderer that reads the
bound list — which every conforming one must, for labels — needs no change at all. A
renderer that treated a missing `enum` as "no options" was already wrong.

Retired items still ship, with `active: false`, and a picker must exclude them while a
*display* must still be able to name one — last month's answer has to read as words.

## 6. Skip logic (`visible_when`)

Declarative only (§7.2 "no arbitrary code"). Leaf:
`{"field": "<render field id>", "op": <op>, "value": <json>}` with
`op ∈ eq | ne | in | not_in | gte | lte | contains | is_answered`.
Combinators `{"all":[...]}` / `{"any":[...]}` nest **one level** in v1.

Semantics — normative test set: `tests/golden/rendering/skip_logic_cases.json`
(the backend's `rendering.is_visible` and the mobile evaluator must reproduce
every case): missing answers evaluate as null; unknown ops fail closed; a
hidden-by-condition field's value is **cleared from the payload before submit**;
scope — a top-level field references top-level fields, a repeatable/group child
references sibling child fields only. A JSON-Schema-required field may not
carry `visible_when` (v1); conditional requiredness is the reserved
`required_when` (v2).

## 7. Constraints

`constraints` keys are widget-scoped (validator-enforced): `accuracy_m`
(geo_point; default 50 m, degraded capture flagged not blocked), `max_seconds`
(voice_note), `min`/`max` (integer/decimal/date/datetime), `max_length`
(text/longtext), `max_field` (integer/decimal; phase 47 — the id of a **sibling**
field whose current value caps this one, e.g. `children_immunized` ≤ the same
card's `children_u5`; a renderer that knows it clamps the control at the source,
one that does not ignores it and the server's cross-check refuses the record
at submit — M-REP-002).

## 8. i18n

Every `label`/`help`/`title` is `{"en": "...", "ha": "..."}`. `ha` currently
ships **empty pending eHA translation** — renderers fall back to `en`; the
validator's `UNTRANSLATED` warnings track coverage. Kanuri/Fulfulde arrive as
additive keys (no contract change, arch §9.4). Western Arabic numerals
throughout; dates ISO-stored, locale-displayed.

## 9. Conformance

`modules/forms_engine/tests/golden/rendering/` is shared **verbatim** with the
mobile repo (scoring-corpus discipline):
- `documents/<code>.v<n>.json` — every published document version (25 files across
  22 tools; `mob02_screening`, `mob04_community` and `mon04_attendance` each have v1 and v2), byte-pinned
  by backend CI (snapshot test); render them and you have rendered production. An
  earlier version's file never changes — records captured under it still validate
  against it. The count is worth keeping current: it was stale by two tools and two
  files for three phases, having been walked past each time.
- `skip_logic_cases.json` — must pass on both platforms.
- `widget_matrix.json` — the vocabulary as data.

## 10. Evolution

Additive within v1: new optional field keys, new widgets/appearances/ops (with
degradation per §4), new option sources. Breaking (rename/retype/remove,
semantics changes): `rendering-v2` + new document versions — devices keep
rendering in-flight v1 submissions under v1 (P-QA-5). **Reserved keys** (shown
in the SAD §11.1 example; do not repurpose): `quality_rules`, `capture_roles`,
`phase`, `required_when`. (`date_range` was on this list until MOB-18 used it as intended — populating a reserved slot, which is the opposite of repurposing one.)

### Additive changelog

| When | Change | Degradation for an older renderer |
|---|---|---|
| Phase 18 (REP-06/07) | `reference` entity `dip_day`; `repeatable_group` appearance `counter_sequence`; `integer` appearance `stepper` | unknown appearance falls back to the widget's default (`card_list` / keypad); unknown entity renders as a text id — capture still completes |
| 2026-08-27 (W-SYS-013) | **Bound properties lose their `enum`** — the option list becomes the validation truth for its codes (§5.1). Every published document is reconciled in place; the contract id is unchanged | none: a *loosening*, so no stored payload can become invalid, and any renderer that already read the bound list for labels behaves identically. A renderer that relied on the `enum` to enumerate options shows nothing until it reads the list — which §5 always required |
| 2026-08 (MOB-02) | **`mob02_screening` v2**: `properties.phone` gains `pattern` `^0[789][01]\d{8}$` — the 11-digit Nigerian number the field's own label already promised. Schema half only; `render` is byte-identical to v1 and the contract id stays `rendering-v1` | a renderer that does not mirror `pattern` captures as before; the server rejects on push with the rule in plain language. Devices adopt v2 on their next `/sync/schemas` pull (highest version wins); records already captured under v1 keep validating against v1 |
| 2026-08-31 (MOB-18) | **`date_range` populated** — reserved in v1 and used by nothing until MOB-18's timeline. One property holding `{start, end}`, plus one appearance, `month` (`YYYY-MM`). No new keyword, no shape change to anything already published, and the contract id stays `rendering-v1`: this fills a reserved slot rather than repurposing one | an older renderer already treats `date_range` as not-answerable and shows the deferred tile it shows for `photo` — an honest "not on this build", never a crash and never a silent drop. It resolves itself on the next app release; the answer is optional in MOB-18, so nothing is blocked meanwhile |
| 2026-09-03 (REP-01/02/05) | **Three reporting documents** (`rep01_weekly`, `rep02_monthly`, `rep05_activity`, category `reporting`) and two appearances: `date_range` gains `week` (one ISO week, stored as its Monday and Sunday — full dates, so the payload shape does not change) and `date` gains `month` (a single `YYYY-MM`). New option list `report_activity_source`. Contract id unchanged | unknown appearance falls back to the widget's default control (a full-date range picker / a day picker) — the worker can still answer, and the server accepts any dates; the appearance is a convenience, not a rule. The three documents are ordinary one-shot tools: an older build that has pulled them renders them with the widgets it knows |
| 2026-09-19 (REP-07 v2 / REP-06 v2, phase 47) | **`rep07_tally` v2** — the campaign day as a sectioned workspace: household cards gain zero-dose (0–11 / 12–59) and missed-children (absent / non-compliant) steppers with the NC-1 reason and head of household unfolding by skip logic; `out_of_house_sites` is a second `counter_sequence` (one card per site, `select_one` site type + stepper); `revisits` carries the same-day revisit outcomes; `day_summary` is a `computed` field on rule `rep07_day_summary_v1`. `zero_dose`, `out_of_house` and `revisit_summary` leave the document (the server derives them on approval). **`rep06_noncompliance` v2** becomes the revisit tool (`origin_tally_household_n`, the reason split into `absent_reason_code` / `noncompliance_reason_code`, `who_intervened_code`). New constraint **`max_field`** (§7); `counter_sequence` defined as children-driven (§4). Four option lists: `child_absent_reason_codes`, `revisit_intervener_codes`, `out_of_house_site_types`, and `noncompliance_reason_codes` filled from the NC-1 form's own codes. Contract id unchanged | v1 of both documents stays published and every record captured under it validates against it (P-QA-5). An older renderer ignores `max_field` (the cross-check still blocks at submit) and renders the extra `counter_sequence` children with their default widgets; a `select_one` it cannot place inside the counter card falls back to the card list — capture still completes |
