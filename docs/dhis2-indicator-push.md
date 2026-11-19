# CoMM-R indicators → DHIS2: the daily push

> How SMART CoMM-R sends eHA's **CoMM-R Indicator Framework** to DHIS2 through the
> bundled DHIS2 middleware: what is sent, when, in what shape, and what the middleware
> does with it. Phase 58. Companion to the frozen
> [integration contract](integration-contract-v1.md) (§4a, §4b, §6).
>
> **Building the middleware?** Start with the hand-off guide,
> [`dhis2-middleware-developer-guide.md`](dhis2-middleware-developer-guide.md): access,
> the metadata and pull endpoints, a reference client and the recommended schedule.

## 1. Overview

SMART CoMM-R never calls DHIS2 itself. It computes the indicators and hands them to the
**DHIS2 middleware**, a separate open-source service (SAD §6.5–6.6) that ships as its
own Docker image and runs next to the platform in the same compose stack. The
middleware keeps the mapping from our codes to DHIS2 identifiers and publishes. Data
moves one way only, platform → middleware → DHIS2 (I-ADR-002). DHIS2 credentials live
only in the middleware's own env file.

```
 approved records only (§7.5)
 ┌──────────────────────────────────────────────┐
 │ projects · mobilization · monitoring · reporting│   each module reports its own
 └──────────────┬───────────────────────────────┘   approved "facts"
                │
        reporting.IndicatorService                   routes facts → CMR-IND-NN,
                │  snapshot (JSON)                    buckets by month, rolls up to settlement × project
                ▼
   ┌─────────────────────────────┐
   │ Celery beat  02:00 daily    │──┐
   │ "Push indicators now" button│──┤  integration: webhook event `indicators.snapshot`
   └─────────────────────────────┘  │  HMAC-signed POST, logged, retried
                                    ▼
          http://dhis2-middleware.commr.internal:8000/hooks/commr
                                    │
                    DHIS2 middleware (bundled container)
                    verify signature → map codes → UIDs
                                    │  POST /api/dataValueSets (CREATE_AND_UPDATE)
                                    ▼
                                  DHIS2

   backfill / reconcile:  middleware ── GET /api/v1/public/aggregates/indicators ──▶ platform
```

## 2. When it is sent

| Trigger | What happens |
|---|---|
| **Daily**, at `INDICATOR_PUSH_HOUR` (default `2`, i.e. 02:00 in `TIME_ZONE`, Africa/Lagos) | The Celery beat job `integration.tasks.push_indicator_snapshot` runs |
| **Push indicators now** (Settings → Integrations → *Indicators*) | Same snapshot, sent right away to every subscribed webhook |
| **Send indicators** on one webhook row | Same snapshot, sent to that endpoint only. Use it to test a mapping |

Every push:

- re-sends **the current and the previous month**. A record approved on 3 November
  for work done in October still reaches October. DHIS2's `dataValueSets` import is
  an upsert, so re-sending a month is safe.
- is computed **once**, however many webhooks subscribe, and **not at all** when none do.
- goes to every *active* webhook subscribed to the `indicators.snapshot` event.
- is audited as an `integration.IndicatorSnapshot` export event (actor, trigger,
  periods, value count, delivery ids).

A failed delivery is retried at 30 s, 2 min, 5 min and 15 min, five attempts in all.
After that it is marked failed in the **Delivery log**, where *Retry* re-sends the exact
same signed payload. The middleware has 15 seconds to answer `2xx`, so it should store
the payload and process it asynchronously.

## 3. The delivery

```
POST http://dhis2-middleware.commr.internal:8000/hooks/commr
Content-Type: application/json
User-Agent: smart-commr-webhook/1
X-CoMMR-Event: indicators.snapshot
X-CoMMR-Delivery: 019a2c41-7d3e-7b10-9a4f-3c2d1e0f9a88     ← stable across retries: dedup on it
X-CoMMR-Timestamp: 1793149200                               ← unix seconds
X-CoMMR-Signature: sha256=5f0c…e91a
```

### Verifying it (middleware side)

```python
import hashlib, hmac, time

def verify(raw_body: bytes, headers: dict, secret: str, max_skew: int = 300) -> bool:
    ts = headers["X-CoMMR-Timestamp"]
    if abs(time.time() - int(ts)) > max_skew:          # replay protection
        return False
    expected = hmac.new(secret.encode(), ts.encode() + b"." + raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, headers["X-CoMMR-Signature"].removeprefix("sha256="))
```

Sign over the **raw body bytes** exactly as received. Do not re-serialize the JSON
before checking. `secret` is the webhook's signing secret: `COMMR_WEBHOOK_SECRET` in
`envs/.env.middleware`, the same value as `DHIS2_MIDDLEWARE_WEBHOOK_SECRET` in
`envs/.env`.

## 4. Payload reference

Envelope (the same for every webhook event):

| Field | Type | Meaning |
|---|---|---|
| `event` | string | `"indicators.snapshot"` |
| `occurred_at` | ISO-8601 | When the delivery was queued |
| `data` | object | The snapshot, below |

`data`, the snapshot. The pull endpoint returns this same object:

| Field | Type | Meaning |
|---|---|---|
| `snapshot_id` | UUIDv7 | Identifies this computation. Every webhook in one push gets the same id; it is also the delivery's `entity_id` |
| `generated_at` | ISO-8601 | When it was computed |
| `catalogue_version` | string | Version of the indicator definitions (§6). Changes only when an indicator's *meaning* changes, so key your mapping on it |
| `period_type` | `"MONTHLY"` | Always monthly in v1 |
| `periods` | string[] | DHIS2 monthly ids (`yyyyMM`), newest first. The months this snapshot is **complete** for |
| `complete` | `true` | See §5 |
| `count` | int | `len(values)` |
| `values` | object[] | One per non-zero (indicator, period, org unit, project, category) |

Each entry in `values`:

| Field | Type | Meaning |
|---|---|---|
| `indicator` | string | `CMR-IND-NN` (§6). Permanent |
| `period` | string | `yyyyMM`, one of `periods` |
| `org_unit.level` | `"settlement"` (almost always), `"ward"` or `"lga"` | Values are reported per **settlement** (catalogue v2). A campaign day whose DIP names no ward is reported at the deepest level it has |
| `org_unit.code` | string | **The key to map.** A registered settlement's permanent code, e.g. `MLOS-985310`. A settlement typed into a form but not in the registry: `<ward code>/<normalized name>`, e.g. `KNSRAN05/unguwar rimi`. Otherwise the ward or LGA code |
| `org_unit.name` | string | The settlement's name, for humans |
| `org_unit.settlement_code` | string | The registry code, or `""` while the settlement is only typed |
| `org_unit.ward_code` / `lga_code` / `state_code` | string | The parents, e.g. `KNSRAN05` / `NG020032` / `NG020`. Map these too if DHIS2 stops above settlement level |
| `project.id` | UUID | The CoMM-R project. Map it to a DHIS2 **attributeOptionCombo** |
| `project.name` | string | For humans. Do not key on it |
| `category` | string | `""` (no disaggregation), `male`/`female`/`unknown` (sex), an option-list code (`water_sources`, `school_status`), `functional`/`existing` for indicator 06, or `in_house`/`out_of_house` for indicator 21 |
| `value` | int | The count or sum |

### Worked example

Two months; two settlements in one Kano ward (`KNSRAN05`, Rano LGA); two projects. It
includes a sex-disaggregated indicator (15), a category one (10, school status), the
indicator 06 numerator/denominator pair, a plain count (18), and the campaign
indicator 21 in its two site categories. Gidan Dutse is in eHA's Master List of
Settlements, so it is keyed on its permanent code; Unguwar Rimi was typed on the
campaign day and isn't in the registry, so it is keyed on ward + name (§4).

```json
{
  "event": "indicators.snapshot",
  "occurred_at": "2026-10-27T02:00:03.412+01:00",
  "data": {
    "snapshot_id": "019a2c41-7c90-7e55-b3d0-6a1f2e8c4d11",
    "generated_at": "2026-10-27T02:00:03.201+01:00",
    "catalogue_version": "2",
    "period_type": "MONTHLY",
    "periods": ["202610", "202609"],
    "complete": true,
    "count": 11,
    "values": [
      {"indicator": "CMR-IND-02", "period": "202609", "org_unit": {"level": "settlement", "code": "MLOS-985310", "name": "Gidan Dutse", "settlement_code": "MLOS-985310", "ward_code": "KNSRAN05", "lga_code": "NG020032", "state_code": "NG020"}, "project": {"id": "0199f0aa-1c2b-7d40-8e11-5b6a7c8d9e01", "name": "Kano Measles Campaign"}, "category": "", "value": 4},
      {"indicator": "CMR-IND-06", "period": "202609", "org_unit": {"level": "settlement", "code": "MLOS-985310", "name": "Gidan Dutse", "settlement_code": "MLOS-985310", "ward_code": "KNSRAN05", "lga_code": "NG020032", "state_code": "NG020"}, "project": {"id": "0199f0aa-1c2b-7d40-8e11-5b6a7c8d9e01", "name": "Kano Measles Campaign"}, "category": "existing", "value": 5},
      {"indicator": "CMR-IND-06", "period": "202609", "org_unit": {"level": "settlement", "code": "MLOS-985310", "name": "Gidan Dutse", "settlement_code": "MLOS-985310", "ward_code": "KNSRAN05", "lga_code": "NG020032", "state_code": "NG020"}, "project": {"id": "0199f0aa-1c2b-7d40-8e11-5b6a7c8d9e01", "name": "Kano Measles Campaign"}, "category": "functional", "value": 3},
      {"indicator": "CMR-IND-10", "period": "202610", "org_unit": {"level": "settlement", "code": "MLOS-985310", "name": "Gidan Dutse", "settlement_code": "MLOS-985310", "ward_code": "KNSRAN05", "lga_code": "NG020032", "state_code": "NG020"}, "project": {"id": "0199f0aa-1c2b-7d40-8e11-5b6a7c8d9e01", "name": "Kano Measles Campaign"}, "category": "functional", "value": 2},
      {"indicator": "CMR-IND-10", "period": "202610", "org_unit": {"level": "settlement", "code": "MLOS-985310", "name": "Gidan Dutse", "settlement_code": "MLOS-985310", "ward_code": "KNSRAN05", "lga_code": "NG020032", "state_code": "NG020"}, "project": {"id": "0199f0aa-1c2b-7d40-8e11-5b6a7c8d9e01", "name": "Kano Measles Campaign"}, "category": "damaged", "value": 1},
      {"indicator": "CMR-IND-15", "period": "202610", "org_unit": {"level": "settlement", "code": "MLOS-985310", "name": "Gidan Dutse", "settlement_code": "MLOS-985310", "ward_code": "KNSRAN05", "lga_code": "NG020032", "state_code": "NG020"}, "project": {"id": "0199f0aa-1c2b-7d40-8e11-5b6a7c8d9e01", "name": "Kano Measles Campaign"}, "category": "female", "value": 7},
      {"indicator": "CMR-IND-15", "period": "202610", "org_unit": {"level": "settlement", "code": "MLOS-985310", "name": "Gidan Dutse", "settlement_code": "MLOS-985310", "ward_code": "KNSRAN05", "lga_code": "NG020032", "state_code": "NG020"}, "project": {"id": "0199f0aa-1c2b-7d40-8e11-5b6a7c8d9e01", "name": "Kano Measles Campaign"}, "category": "male", "value": 12},
      {"indicator": "CMR-IND-15", "period": "202610", "org_unit": {"level": "settlement", "code": "MLOS-985310", "name": "Gidan Dutse", "settlement_code": "MLOS-985310", "ward_code": "KNSRAN05", "lga_code": "NG020032", "state_code": "NG020"}, "project": {"id": "0199f0bb-4e5f-7a60-9c22-1d2e3f4a5b02", "name": "Kano WASH Mobilization"}, "category": "female", "value": 3},
      {"indicator": "CMR-IND-21", "period": "202610", "org_unit": {"level": "settlement", "code": "KNSRAN05/unguwar rimi", "name": "Unguwar Rimi", "settlement_code": "", "ward_code": "KNSRAN05", "lga_code": "NG020032", "state_code": "NG020"}, "project": {"id": "0199f0aa-1c2b-7d40-8e11-5b6a7c8d9e01", "name": "Kano Measles Campaign"}, "category": "in_house", "value": 214},
      {"indicator": "CMR-IND-21", "period": "202610", "org_unit": {"level": "settlement", "code": "KNSRAN05/unguwar rimi", "name": "Unguwar Rimi", "settlement_code": "", "ward_code": "KNSRAN05", "lga_code": "NG020032", "state_code": "NG020"}, "project": {"id": "0199f0aa-1c2b-7d40-8e11-5b6a7c8d9e01", "name": "Kano Measles Campaign"}, "category": "out_of_house", "value": 37},
      {"indicator": "CMR-IND-18", "period": "202610", "org_unit": {"level": "settlement", "code": "MLOS-985310", "name": "Gidan Dutse", "settlement_code": "MLOS-985310", "ward_code": "KNSRAN05", "lga_code": "NG020032", "state_code": "NG020"}, "project": {"id": "0199f0bb-4e5f-7a60-9c22-1d2e3f4a5b02", "name": "Kano WASH Mobilization"}, "category": "", "value": 6}
    ]
  }
}
```

Read: in October 2026 the Kano Measles Campaign immunized 214 children house to house
and 37 at out-of-house sites in Unguwar Rimi (21). It identified 12 male and 7 female
stakeholders in Gidan Dutse (15), and 2 of its assessed communities reported a
functional school and 1 a damaged one (10). In September its mapped communities
recorded 5 health facilities, 3 of them functional (06): DHIS2 computes 3 ÷ 5 = 60 %.

## 5. Semantics the middleware must honour

- **Approved only.** Every value comes from the official pool (architecture §7.5):
  - records that exist only because a supervisor approved a submission (MOB-04/05/09/10, MON-02/04);
  - web plans marked FINAL (MOB-08/15/17);
  - approved reports (REP-05);
  - finalized payment sheets (REP-03).

  Nothing under review, drafted or rejected is ever counted.
- **Complete for its periods.** For each month in `periods`, the snapshot is the
  whole truth. An (indicator, org unit, project, category) you published for that
  month earlier but which is **absent now** has become zero, for example because a
  record was rejected after a redo. Send it as `0`, or delete the value. Months
  outside `periods` are untouched.
- **Monthly flows, not stocks.** Each value counts what happened *in that month*,
  bucketed by the date in §6. For the DHIS2 data element, set aggregation type `SUM`
  over time.
- **"Number of communities with …"** (aggregation `distinct`): a community counts
  **once** per month and category, however many records said so.
- **Rates are sent as their terms.** Indicator 06 arrives as `functional` and
  `existing`. Define the % as a DHIS2 *indicator* (numerator ÷ denominator × 100) so
  it stays correct when rolled up to State. Never average percentages.
- **Gaps are not sent.** Indicators with status `gap` appear in the catalogue but
  never in `values`.
- **Unplaceable records are skipped.** A record with no community, such as an
  attendance session typed without one, cannot be put on an org unit, so it is not
  sent.
- **Ignore unknown keys and unknown indicators.** New indicators and new keys are
  additive (contract §8). A change in an existing indicator's meaning bumps
  `catalogue_version`.

## 6. Indicator catalogue (`catalogue_version` 2)

These match eHA's *CoMM-R Indicator Framework* sheet (revised November 2026), numbered
1–30 as the sheet numbers them. Every indicator is broken down by **State / LGA / Ward /
Settlement / Project**: the `org_unit` and `project` fields. "Categories" lists any
further breakdown. The live list is also on Settings → Integrations → *Indicators*,
at `GET /api/v1/integration/indicators`, and for the middleware at
`GET /api/v1/public/indicators/metadata`.

| Code | Indicator | Source (approved) | Month taken from | Categories | Status |
|---|---|---|---|---|---|
| CMR-IND-01 | Total population (estimated) | MOB-04 community `estimated_population` (sum) | date mapped | — | available |
| CMR-IND-02 | Number of communities mapped | MOB-04 communities | date mapped | — | available |
| CMR-IND-03 | Number of community needs identified | MOB-10 prioritized needs | date captured | — | available |
| CMR-IND-04 | Number of community action plans developed | MOB-08, FINAL | last save | — | available |
| CMR-IND-05 | Number of communities with functional health facilities | MOB-09 `hf_available` = yes ∧ `hf_functional` = functional | `completed_date` | — | available |
| CMR-IND-06 | Health facility functionality rate (%) | MOB-04 `structures[]` of type `health_facilities` | date mapped | `functional`, `existing` | available |
| CMR-IND-07 | Number of communities with available health workers | MOB-09 `health_workers_available` | `completed_date` | — | available |
| CMR-IND-08 | Number of communities with functional water points | MOB-09 `safe_water_available` ∧ `water_sources[]` | `completed_date` | `water_sources` codes | partial¹ |
| CMR-IND-09 | Number of communities with functional schools | MOB-09 `schools_available` ∧ `functional` ∈ `school_status` | `completed_date` | — | available |
| CMR-IND-10 | Number of communities with schools status | MOB-09 `school_status[]` | `completed_date` | `school_status` codes | available |
| CMR-IND-11 | Number of communities with teachers available | MOB-09 `teachers_available` | `completed_date` | — | available |
| CMR-IND-12 | Prevailing source of food in the community | — | — | `food_sources` | **gap**² |
| CMR-IND-13 | Number of communities with vulnerable households | MOB-09 `vulnerable_households` > 0 | `completed_date` | — | available |
| CMR-IND-14 | Number of communities with protection issues | MOB-09 child-protection concerns ∨ GBV ∨ safety not adequate | `completed_date` | — | available³ |
| CMR-IND-15 | Number of stakeholders identified | MOB-05 stakeholders | date captured | `male`, `female`, `unknown` | available |
| CMR-IND-16 | Number of stakeholders engaged | MOB-15 rows ongoing/completed, FINAL plans | `date_of_engagement` | — | partial⁴ |
| CMR-IND-17 | Number of meetings, visits, memos or events | MOB-15 rows, FINAL plans | `date_of_engagement` | — | partial⁵ |
| CMR-IND-18 | Number of community meetings conducted | MON-04 attendance sessions | `activity_start` | — | available |
| CMR-IND-19 | Number of awareness campaigns conducted | MOB-17 objective rows, FINAL plans | plan `activity_start` | — | available |
| CMR-IND-20 | Number of community volunteers active | MOB-04 `volunteer_count` (sum) | date mapped | — | partial⁶ |
| CMR-IND-21 | Number of children immunized | REP-07 tallies: household `children_immunized`, and out-of-house sites | `implementation_date` | `in_house`, `out_of_house` | available⁷ |
| CMR-IND-22 | Number of non-compliance children | REP-06 households, merged per day | `implementation_date` | — | available⁷ |
| CMR-IND-23 | Number of child absent identified and recorded | REP-06 households, merged per day | `implementation_date` | — | available⁷ |
| CMR-IND-24 | Number of revisited and resolved | REP-06 absent children in households revisited with ≥ 1 child immunized on the revisit | `implementation_date` | — | available⁷ |
| CMR-IND-25 | Number of pending child absent | 23 − 24 | `implementation_date` | — | available⁷ |
| CMR-IND-26 | Number of activities tracked | MON-01 tracker rows | row `start_date` | — | available |
| CMR-IND-27 | Number of activities completed | MON-01 rows with status completed | row `end_date` (else `start_date`) | — | available |
| CMR-IND-28 | Number of supportive supervision visits | MON-02 visits | `visit_date` | — | available |
| CMR-IND-29 | Number of activity reports submitted | REP-05 activity reports, approved, with a community | `period_start` | — | available |
| CMR-IND-30 | Number of individuals paid during events | REP-03 payees on finalized sheets, not excluded | sheet `activity_start` | `male`, `female`, `unknown` | available |

1. MOB-09 records which water sources exist and whether safe water is available, but not whether each source works.
2. The `food_sources` option list is seeded, but no form captures it yet.
3. eHA's sheet defines 14 as a committee ratio, which does not match its name. The name is what is computed.
4. The sheet asks for Male/Female, but advocacy rows carry no sex, so there is no split yet.
5. `method_used` is free text, so there is no split by meeting / visit / memo / event yet.
6. This is the volunteer count recorded at mapping; no per-person "active" status exists.
7. Campaign indicators are counted in **children**, from approved tallies and REP-06 records. Those hang off a DIP day, not a community, so they are placed on the DIP's ward and the day's settlement name. A household filed twice (by the tally and again by a revisit) counts once.

The gaps are tracked as checkboxes in `docs/plan/phase-59-indicator-capture-gaps.md`.

### Catalogue versions

| Version | Change |
|---|---|
| 1 (phase 58) | 25 indicators, numbered 1–23 and 26–27; values per LGA |
| 2 (phase 61) | eHA's revised sheet: campaign indicators take **21–25**, so Monitoring moves 21–23 → **26–28** and Reporting 26–27 → **29–30**. Values per **settlement** |

A mapping built for version 1 must be redone for version 2: codes 21–23 and 26–27 now mean something else.

## 7. Middleware mapping guide

The middleware keeps one mapping per `catalogue_version`. A minimal shape:

```json
{
  "catalogue_version": "2",
  "data_set": "Xc8pQ2mVt1L",
  "data_elements": {
    "CMR-IND-15": {"dataElement": "fbfJHSPpUQD", "categoryOptionCombos": {"male": "Prlt0C1RF0s", "female": "V6L425pT3A0", "unknown": "HllvX50cXC0"}},
    "CMR-IND-10": {"dataElement": "pikOziyCXbM", "categoryOptionCombos": {"functional": "S34ULMcHMca", "damaged": "wHBMVthqIX4"}},
    "CMR-IND-06": {"dataElement": "x3Do5e7g4Qo", "categoryOptionCombos": {"functional": "oKNz0sJQdQW", "existing": "uX9yDetTdOp"}},
    "CMR-IND-18": {"dataElement": "Jtf34kNZhzP", "categoryOptionCombos": {"": "HllvX50cXC0"}},
    "CMR-IND-21": {"dataElement": "pQ7cTt0ZgYH", "categoryOptionCombos": {"in_house": "aK3qN8wLmP1", "out_of_house": "bT9rV2xYcQ4"}}
  },
  "org_units": {"MLOS-985310": "DiszpKrYNg8", "KNSRAN05/unguwar rimi": "Rx3kqT0ZcVb"},
  "attribute_option_combos": {"0199f0aa-1c2b-7d40-8e11-5b6a7c8d9e01": "bRowv6yZOF2", "*": "HllvX50cXC0"}
}
```

- `""` maps to the data element's **default** category option combo.
- `"*"` under `attribute_option_combos` is the fallback for a project with no mapping of its own.
- Map on `org_unit.code`. If DHIS2 has no settlement level, map on `ward_code` (or
  `lga_code`) instead and let the middleware sum the settlements under it.
- A key of the form `<ward code>/<name>` is a settlement typed into a form that isn't
  in the registry. When an admin registers it (or links the community to the
  registry), its values move to the registry code. Treat that as a rename in the
  crosswalk.
- The middleware can match org units **by code**, which skips the crosswalk table, if
  DHIS2's org-unit `code` field holds our geo codes. Otherwise use a crosswalk table, as
  in SAD §7.8.
- Unmapped `(indicator, category)` pairs go to the middleware's reconciliation queue. Do
  not drop them silently.

The first value of the example becomes this DHIS2 import:

```json
POST /api/dataValueSets?importStrategy=CREATE_AND_UPDATE&dataElementIdScheme=UID&orgUnitIdScheme=UID
{
  "dataSet": "Xc8pQ2mVt1L",
  "dataValues": [
    {"dataElement": "fbfJHSPpUQD", "period": "202610", "orgUnit": "DiszpKrYNg8",
     "categoryOptionCombo": "V6L425pT3A0", "attributeOptionCombo": "bRowv6yZOF2", "value": "7"}
  ]
}
```

To apply the *complete* rule, keep the set of keys you published per
(period, project). Anything published before and missing from a new snapshot is sent
as `"value": "0"`, or deleted with `importStrategy=DELETE`.

## 8. Pull API: backfill and reconciliation

```
GET /api/v1/public/aggregates/indicators?period_from=202601&period_to=202606
Authorization: Token commr_<prefix>_<secret>          (scope: aggregates:read)
Host: commr.example.org                               (the public host, see §9)
```

- Returns `{"status": true, "message": "CoMM-R indicator snapshot.", "data": { …snapshot… }}`,
  where `data` is the same document as the webhook's `data`.
- Range is inclusive, at most 12 months. With no range, it returns the previous and
  current month.
- Values are cut to the token principal's projects and geo scope, so give the
  middleware's principal an unrestricted scope.
- A bad period returns `400 VALIDATION_ERROR`; a token without the scope returns `403`.

Use it on first install to load history, and whenever a reconciliation needs a month
recomputed.

*Phase 60:* the pull also accepts `indicator` (comma-separated codes), `project`,
`state_code` and `lga_code`. A filtered pull returns `complete: false`: never zero
values from it. `GET /api/v1/public/indicators/metadata` (same scope) returns the
catalogue with every category code, the option lists, the org-unit codes and the
projects, for setting up the mapping. Both are covered in
[`dhis2-middleware-developer-guide.md`](dhis2-middleware-developer-guide.md).

## 9. Bundled deployment

The middleware is part of the stack under the compose profile `dhis2`. Without the
profile nothing starts and nothing changes. Step by step: `docs/deployment.md` §11.
In short:

1. `cp envs/.env.middleware.example envs/.env.middleware` and fill in the DHIS2 URL,
   credentials and data set.
2. In `envs/.env`, set `DHIS2_MIDDLEWARE_WEBHOOK_SECRET` (32–64 characters). Put the
   same value in `envs/.env.middleware` as `COMMR_WEBHOOK_SECRET`.
3. `docker compose -f docker-compose.prod.yml --profile dhis2 up -d`. For automated
   deploys, `COMPOSE_PROFILES=dhis2` in the shell does the same.
4. `docker compose -f docker-compose.prod.yml exec web python manage.py bootstrap_middleware`.
   It registers the webhook and prints the API token once. Paste the token into
   `envs/.env.middleware` as `COMMR_API_TOKEN` and restart `dhis2-middleware`.
5. Settings → Integrations → *Indicators* → **Push indicators now**. Check the
   *Delivery log* shows `delivered`.

What the bundled container gets:

| | |
|---|---|
| Image | `${DHIS2_MIDDLEWARE_IMAGE}` (default `commr-dhis2-middleware:latest`) |
| Reachable at | `http://dhis2-middleware.commr.internal:8000` on the compose network only. No port is published |
| Calls the platform at | `http://web:8000` with `Host: $COMMR_HOST_HEADER`. Without the public host, `ALLOWED_HOSTS` answers 400 |
| Its database | `commr_middleware` on the shared Postgres, created idempotently by `dhis2-middleware-db` |
| Its config | `envs/.env.middleware` only. The platform never reads it |
