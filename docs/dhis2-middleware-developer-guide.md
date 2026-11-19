# SMART CoMM-R → DHIS2 middleware: developer integration guide

> **Who this is for:** the developer building the DHIS2 middleware. It covers
> everything needed to receive CoMM-R indicators from SMART CoMM-R and publish them to
> DHIS2. This guide is self-contained. The frozen contract it summarizes is
> [`integration-contract-v1.md`](integration-contract-v1.md) (§1, §4a, §4b, §6), and
> the full indicator definitions are in
> [`dhis2-indicator-push.md`](dhis2-indicator-push.md) §6.
>
> Contract version **v1** · catalogue version **2** · phases 58, 60 and 61.

---

## 1. What you are building

SMART CoMM-R computes eHA's 30 **CoMM-R indicators** from approved records only. Your
middleware moves them into DHIS2. Data flows **one way**: platform → middleware → DHIS2.
The middleware never writes back to the platform, and the platform never sees DHIS2
identifiers or credentials.

```
              SMART CoMM-R (platform)                           your middleware                       DHIS2
 ┌───────────────────────────────────────────┐        ┌──────────────────────────────┐
 │ GET  /api/v1/public/indicators/metadata   │◀─(1)───│ setup: build mapping tables  │
 │      catalogue · category codes · org     │        │ (codes → DHIS2 UIDs)         │
 │      units · projects                     │        │                              │
 │                                           │        │                              │
 │ POST <your webhook>  indicators.snapshot  │──(2)──▶│ verify HMAC → stage → map    │──(4)──▶ POST /api/dataValueSets
 │      daily 02:00 + "Push now" button      │        │                              │
 │                                           │        │                              │
 │ GET  /api/v1/public/aggregates/indicators │◀─(3)───│ pull: backfill, reconcile,   │
 │      any month range, filterable          │        │ catch a missed push          │
 └───────────────────────────────────────────┘        └──────────────────────────────┘
```

You receive data in two ways, and the payload is the same either way:

| | **Push** (webhook) | **Pull** (API) |
|---|---|---|
| Who starts it | The platform: daily, or when an admin presses *Push indicators now* | You, whenever you like |
| What you get | The current and previous month, for everything | Any range up to 12 months, optionally filtered |
| Payload | `data` = snapshot document | `data` = the same snapshot document |
| Use it for | Normal daily flow | First install (history), reconciliation, recovery after downtime, testing one indicator |

---

## 2. Getting access

An operator sets you up once on the platform. Both values are printed **once**:

```bash
docker compose -f docker-compose.prod.yml exec web python manage.py bootstrap_middleware
#   → registers your webhook (events: indicators.snapshot, submission.approved)
#   → issues an API token with scopes aggregates:read + submissions:read
```

| You receive | Where it goes (bundled deployment: `envs/.env.middleware`) |
|---|---|
| API token `commr_<prefix>_<secret>` | `COMMR_API_TOKEN` |
| Webhook signing secret (32–64 chars) | `COMMR_WEBHOOK_SECRET` |
| Platform base URL | `COMMR_BASE_URL`: `http://web:8000` when bundled, otherwise `https://<domain>` |
| Public host name | `COMMR_HOST_HEADER`, e.g. `commr.example.org` |

### Every API call

```
Authorization: Token commr_<prefix>_<secret>
Host: commr.example.org
Accept: application/json
```

- The scheme is **`Token`**, not `Bearer`. Bearer is the web app's short-lived JWT.
- **When bundled, always send the public `Host` header.** Inside the compose network
  you call `http://web:8000`, but the platform's `ALLOWED_HOSTS` only accepts the
  public domain. Without the header every call gets `400 Bad Request`, and no JSON
  envelope comes back with it.
- The rate limit is 120 requests/minute across the public API. You need perhaps a
  dozen a day.
- Values are cut to what the token's user may see (projects and geography). The
  bootstrap command uses an unrestricted admin. If a pull comes back unexpectedly
  empty, check that user's assignments first.

---

## 3. Response envelope and errors

Every API response (not the webhook) has this shape:

```json
{"status": true,  "message": "Human readable", "data": { … }}
{"status": false, "message": "What went wrong", "data": null, "error_code": "VALIDATION_ERROR"}
```

| HTTP | `error_code` | Cause | What to do |
|---|---|---|---|
| 400 | `VALIDATION_ERROR` | Bad period format, `period_from` > `period_to`, more than 12 months, unknown indicator code | Fix the request. Don't retry |
| 400 | *(no envelope)* | Missing or wrong `Host` header | Set `COMMR_HOST_HEADER` |
| 401 | *(`{"detail": "…"}`)* | Missing, revoked or rotated token. Rejected at authentication, before the envelope applies | Ask the operator for a new one |
| 403 | `FORBIDDEN` | Token lacks `aggregates:read`, or its user lacks `view_dashboards` | Ask the operator to fix the scope or role |
| 429 | *(`{"detail": "…"}`)* | Over 120/min | Back off for a minute |
| 5xx | — | Platform fault | Retry with backoff |

So branch on the **HTTP status** first. Read `error_code` only when the body has a
`status` key.

---

## 4. Endpoint reference

### 4.1 `GET /api/v1/public/indicators/metadata`: setup and reference

Scope `aggregates:read`. Takes no parameters. It returns everything you need to build
your mapping **before the first value arrives**, and nothing about individual records.

```bash
curl -s "$COMMR_BASE_URL/api/v1/public/indicators/metadata" \
  -H "Authorization: Token $COMMR_API_TOKEN" -H "Host: $COMMR_HOST_HEADER"
```

`data`:

| Field | Meaning |
|---|---|
| `fingerprint` | `sha256:…` hash of everything below. **Re-read daily and remap only when it changes** |
| `generated_at` | When this was produced. Not part of the fingerprint |
| `catalogue_version` | Changes only when an indicator's *meaning* changes. Keep one mapping per version |
| `period_type` | `"MONTHLY"`. Periods are DHIS2 `yyyyMM` |
| `indicators[]` | One per indicator, below |
| `category_sets` | `{set name: [{code, label, active}]}`: every distinct category vocabulary, so you can build each DHIS2 category combo once |
| `option_lists` | `{list code: {name, items: [{code, label, active, sort_order}]}}` for every option list a category draws on |
| `org_units.states[]` | `{code, name}`: every active state |
| `org_units.lgas[]` | `{code, name, state_code}`: every active LGA |
| `org_units.wards[]` | `{code, name, lga_code}`: every active ward. Wards loaded from eHA's Master List of Settlements carry eHA's ward code, e.g. `KNSRAN05` |
| `org_units.settlements[]` | `{code, name, settlement_code, ward_code, lga_code, state_code}`: the settlements where the token's projects have communities, **keyed exactly as values will be** (§5). Not the whole registry, which is about 300k settlements. A campaign day can name a settlement not listed here, so treat an unknown `org_unit.code` as "new place, map it" |
| `projects[]` | `{id, name, status}`. Each project maps to a DHIS2 **attributeOptionCombo** |

Each entry in `indicators[]`:

| Field | Meaning |
|---|---|
| `code` | `CMR-IND-NN`. **Permanent.** This is your mapping key |
| `number`, `component`, `name`, `definition`, `source_tool` | Human-readable reference, from eHA's framework sheet |
| `disaggregation` | Human description, e.g. `State / LGA / Ward / Settlement / Project / Male, Female` |
| `aggregation` | `sum` (adds records), or `distinct` ("number of communities with …": one per community per month) |
| `status` | `available`, `partial` (computed, but coarser than the definition; see `note`), or `gap` (not captured yet, never sent) |
| `emitted` | `false` for `gap`. You can still prepare its mapping |
| `note` | Caveats in plain words |
| `category_set` | Name of its vocabulary in `category_sets`: `total`, `sex`, `functional_existing`, `in_house_out_of_house`, `water_sources`, `school_status`, `food_sources` |
| `category_options[]` | **Exactly the codes a value's `category` can carry** for this indicator: `{code, label, active}` |

Rules for `category_options`:

- `total` holds the single code `""`. Map it to the data element's *default*
  categoryOptionCombo.
- `sex` holds `male`, `female` and **`unknown`** (a record with sex left blank). Map
  `unknown` too, or those values fall into your reconciliation queue.
- `functional_existing` (indicator 06 only) holds `functional` and `existing`: the
  numerator and denominator of a rate (§6).
- `in_house_out_of_house` (indicator 21 only) holds `in_house` (house to house) and
  `out_of_house` (markets, schools and other sites). Their sum is all children
  immunized.
- Option-list sets include **retired codes, flagged `active: false`**. A month
  recorded before the option was retired can still carry one, so keep its mapping.

Abridged example:

```json
{
  "status": true,
  "message": "CoMM-R indicator metadata.",
  "data": {
    "fingerprint": "sha256:9a1c…4be0",
    "generated_at": "2026-10-28T09:12:44.120+01:00",
    "catalogue_version": "2",
    "period_type": "MONTHLY",
    "indicators": [
      {"code": "CMR-IND-02", "number": 2, "component": "Mobilization", "name": "Number of communities mapped",
       "aggregation": "distinct", "status": "available", "emitted": true, "category_set": "total",
       "category_options": [{"code": "", "label": "Total", "active": true}], "…": "…"},
      {"code": "CMR-IND-06", "name": "Health facility functionality rate (%)", "aggregation": "sum",
       "category_set": "functional_existing",
       "category_options": [{"code": "functional", "label": "Functional", "active": true},
                            {"code": "existing", "label": "Existing", "active": true}], "…": "…"},
      {"code": "CMR-IND-15", "name": "Number of stakeholders identified", "category_set": "sex",
       "category_options": [{"code": "male", "label": "Male", "active": true},
                            {"code": "female", "label": "Female", "active": true},
                            {"code": "unknown", "label": "Not recorded", "active": true}], "…": "…"},
      {"code": "CMR-IND-12", "name": "Prevailing source of food in the community", "status": "gap", "emitted": false,
       "category_set": "food_sources", "category_options": [ … ], "…": "…"}
    ],
    "category_sets": {"total": [ … ], "sex": [ … ], "functional_existing": [ … ], "in_house_out_of_house": [ … ], "water_sources": [ … ], "school_status": [ … ], "food_sources": [ … ]},
    "option_lists": {"sex": {"name": "Sex", "items": [{"code": "male", "label": "Male", "active": true, "sort_order": 0}, …]}, "…": "…"},
    "org_units": {
      "states": [{"code": "NG020", "name": "Kano"}, …],
      "lgas": [{"code": "NG020032", "name": "Rano", "state_code": "NG020"}, …],
      "wards": [{"code": "KNSRAN05", "name": "Rurum Sabon Gari", "lga_code": "NG020032"}, …],
      "settlements": [
        {"code": "MLOS-985310", "name": "Gidan Dutse", "settlement_code": "MLOS-985310", "ward_code": "KNSRAN05", "lga_code": "NG020032", "state_code": "NG020"},
        {"code": "KNSRAN05/unguwar rimi", "name": "Unguwar Rimi", "settlement_code": "", "ward_code": "KNSRAN05", "lga_code": "NG020032", "state_code": "NG020"}, …]
    },
    "projects": [{"id": "0199f0aa-1c2b-7d40-8e11-5b6a7c8d9e01", "name": "Kano Measles Campaign", "status": "active"}, …]
  }
}
```

### 4.2 `GET /api/v1/public/aggregates/indicators`: pull computed indicators

Scope `aggregates:read`. Returns the computed indicators: the **same snapshot
document** the webhook carries.

| Query param | Default | Meaning |
|---|---|---|
| `period_from` | see below | First month, `yyyyMM`, inclusive |
| `period_to` | current month | Last month, `yyyyMM`, inclusive. At most **12 months** per request |
| `indicator` | all | One or more codes, comma-separated: `CMR-IND-15,CMR-IND-27` |
| `project` | all | One project id |
| `state_code` | all | Only LGAs in this state |
| `lga_code` | all | One LGA |
| `ward_code` | all | One ward |

If neither period is given, you get the previous and current month, exactly what the
daily push sends. If only `period_to` is given, you get that single month.

```bash
# History on first install (repeat per 12-month window)
curl -s "$COMMR_BASE_URL/api/v1/public/aggregates/indicators?period_from=202511&period_to=202610" \
  -H "Authorization: Token $COMMR_API_TOKEN" -H "Host: $COMMR_HOST_HEADER"

# One indicator, one state, one month: e.g. to test a mapping
curl -s "$COMMR_BASE_URL/api/v1/public/aggregates/indicators?period_to=202610&indicator=CMR-IND-15&state_code=NG020" \
  -H "Authorization: Token $COMMR_API_TOKEN" -H "Host: $COMMR_HOST_HEADER"
```

The response's `data` is the snapshot (§5). A **filtered** pull adds two things:

```json
"complete": false,
"filters": {"indicator": ["CMR-IND-15"], "project": "", "state_code": "NG020", "lga_code": "", "ward_code": ""}
```

> **`complete: false` means "do not zero anything".** A filtered pull covers only
> part of each month, so a value missing from it says nothing. Apply the zeroing
> rule (§6) **only** to documents with `complete: true`: every push, and every
> unfiltered pull.

### 4.3 Webhook: `POST <your URL>` with event `indicators.snapshot`

The platform POSTs to the URL the operator registered. When bundled, that is
`http://dhis2-middleware.commr.internal:8000/hooks/commr`.

```
POST /hooks/commr
Content-Type: application/json
User-Agent: smart-commr-webhook/1
X-CoMMR-Event: indicators.snapshot
X-CoMMR-Delivery: 019a2c41-7d3e-7b10-9a4f-3c2d1e0f9a88    ← same on every retry: deduplicate on it
X-CoMMR-Timestamp: 1793149200                              ← unix seconds
X-CoMMR-Signature: sha256=5f0c…e91a

{"event": "indicators.snapshot", "occurred_at": "2026-10-27T02:00:03.412+01:00", "data": { …snapshot… }}
```

| When | What arrives |
|---|---|
| Daily at 02:00 Africa/Lagos (`INDICATOR_PUSH_HOUR`) | The current and previous month, `complete: true` |
| An admin presses **Push indicators now** or **Send indicators** | The same thing, immediately |

Your obligations:

1. **Verify the signature** over the **raw body bytes** before parsing (snippet in §8).
   Reject a timestamp more than 300 s old.
2. **Answer `2xx` within 15 seconds.** Store the body and process it asynchronously.
3. **Deduplicate** on `X-CoMMR-Delivery`. Failed deliveries are retried at 30 s, 2 min,
   5 min and 15 min (5 attempts), and an admin can retry by hand.
4. **Ignore unknown events.** Your webhook also receives `submission.approved`
   (contract §6), and more events may be added.

---

## 5. The snapshot document (push `data` = pull `data`)

| Field | Meaning |
|---|---|
| `snapshot_id` | UUIDv7 of this computation |
| `generated_at` | When it was computed |
| `catalogue_version` | Must match the version of your mapping |
| `period_type` | `"MONTHLY"` |
| `periods` | The `yyyyMM` months covered, newest first |
| `complete` | `true` = the whole truth for every month in `periods` (§6). `false` only on a filtered pull |
| `filters` | Present only on a filtered pull |
| `count` | `len(values)` |
| `values[]` | One per non-zero (indicator, period, org unit, project, category) |

Each value:

```json
{"indicator": "CMR-IND-15", "period": "202610",
 "org_unit": {"level": "settlement", "code": "MLOS-985310", "name": "Gidan Dutse", "settlement_code": "MLOS-985310",
              "ward_code": "KNSRAN05", "lga_code": "NG020032", "state_code": "NG020"},
 "project": {"id": "0199f0aa-1c2b-7d40-8e11-5b6a7c8d9e01", "name": "Kano Measles Campaign"},
 "category": "female", "value": 7}
```

| Field | Map to (DHIS2) |
|---|---|
| `indicator` + `category` | `dataElement` + `categoryOptionCombo` |
| `period` | `period` (as is) |
| `org_unit.code` | `orgUnit`: the settlement (or `ward_code` / `lga_code` if DHIS2 stops higher) |
| `project.id` | `attributeOptionCombo` |
| `value` | `value` (send it as a string) |

### Org-unit keys

Values are published **per settlement**. `org_unit.code` takes one of three forms:

| Form | Example | When |
|---|---|---|
| Registry code | `MLOS-985310` | The settlement is in the platform's registry: eHA's Master List of Settlements, loaded by `seed_geo`, or one an admin added. **Permanent** |
| `<ward code>/<normalized name>` | `KNSRAN05/unguwar rimi` | The settlement was typed into a form and isn't in the registry. The name is lower-cased with spaces collapsed, the same rule the platform uses to stop duplicate communities |
| Ward or LGA code | `KNSRAN05` | A campaign day whose plan names no settlement or no ward (`level` says which) |

A typed settlement that is later registered moves to its registry code. Treat that as
a rename in your crosswalk. If DHIS2 has no settlement level, map `ward_code` instead
and sum the settlements under each ward before importing.

A complete worked example (two months, two projects, every category kind) is in
[`dhis2-indicator-push.md` §4](dhis2-indicator-push.md#worked-example).

---

## 6. Semantics you must honour

1. **Approved data only.** Nothing drafted, under review or rejected is ever counted,
   so you never need to filter.
2. **Zeroing rule (`complete: true` documents only).** For each month in `periods`,
   the document is the whole truth. A key `(indicator, period, org_unit, project,
   category)` you published earlier that is absent now has become **zero**, for
   example because a record was rejected after a redo. Send `"0"` or delete the value.
   Months outside `periods` are untouched.
3. **Monthly flows.** Each value counts what happened *in* that month. Set the DHIS2
   data elements to aggregation type `SUM`.
4. **Upsert, never append.** The same month arrives many times: the push re-sends the
   previous month daily, so late approvals land. Import with
   `importStrategy=CREATE_AND_UPDATE`.
5. **Rates arrive as their terms.** Indicator 06 is sent as `functional` and `existing`.
   Build the % as a DHIS2 *indicator* (numerator ÷ denominator × 100) so it rolls up to
   State correctly. Never average percentages.
6. **Gap indicators are never sent** (`emitted: false`).
7. **Codes are permanent.** Indicator codes, geo codes, project ids and option codes are
   never renamed. An option can be *retired* (`active: false`) but keeps its code.
8. **Be additive-tolerant.** Ignore unknown JSON keys, unknown indicator codes and
   unknown webhook events. A change in an indicator's *meaning* bumps
   `catalogue_version`. Hold the values for that version until the mapping is updated.
   **Version 2** (current) followed eHA's revised sheet. The campaign indicators took
   21–25, so 21–23 and 26–27 mean something different than in version 1. Build the
   mapping against version 2.
9. **Unmapped is not dropped.** An `(indicator, category)`, org unit or project with no
   mapping goes to a reconciliation queue that someone looks at.

---

## 7. Mapping tables to keep

Build these from `/indicators/metadata`, then fill in the DHIS2 UIDs, by hand or by
matching on DHIS2 `code` fields:

```json
{
  "catalogue_version": "2",
  "data_set": "Xc8pQ2mVt1L",
  "data_elements": {
    "CMR-IND-15": {"dataElement": "fbfJHSPpUQD", "categoryOptionCombos": {"male": "Prlt0C1RF0s", "female": "V6L425pT3A0", "unknown": "HllvX50cXC0"}},
    "CMR-IND-06": {"dataElement": "x3Do5e7g4Qo", "categoryOptionCombos": {"functional": "oKNz0sJQdQW", "existing": "uX9yDetTdOp"}},
    "CMR-IND-02": {"dataElement": "Jtf34kNZhzP", "categoryOptionCombos": {"": "HllvX50cXC0"}}
  },
  "org_units": {"MLOS-985310": "DiszpKrYNg8", "KNSRAN05/unguwar rimi": "Rx3kqT0ZcVb"},
  "attribute_option_combos": {"0199f0aa-1c2b-7d40-8e11-5b6a7c8d9e01": "bRowv6yZOF2", "*": "HllvX50cXC0"}
}
```

- `""` maps to the data element's **default** categoryOptionCombo.
- `"*"` is the fallback attributeOptionCombo for a project not yet mapped. Without it,
  hold the value.
- If DHIS2's org-unit `code` already holds our geo codes, call DHIS2 with
  `orgUnitIdScheme=CODE` and skip the org-unit table.

Coverage check after each metadata refresh: every `indicators[].category_options[].code`
of every emitted indicator, every `org_units.settlements[].code` (or ward, if you map at ward level), and every
`projects[].id` should have a mapping. Report anything missing.

The resulting DHIS2 import for one value:

```json
POST /api/dataValueSets?importStrategy=CREATE_AND_UPDATE
{
  "dataSet": "Xc8pQ2mVt1L",
  "dataValues": [
    {"dataElement": "fbfJHSPpUQD", "period": "202610", "orgUnit": "DiszpKrYNg8",
     "categoryOptionCombo": "V6L425pT3A0", "attributeOptionCombo": "bRowv6yZOF2", "value": "7"}
  ]
}
```

---

## 8. Reference client (Python, ~60 lines)

A minimal, dependency-light sketch of the three moving parts. Adapt it to your framework.

```python
import hashlib, hmac, json, os, time
import requests

BASE, HOST = os.environ["COMMR_BASE_URL"], os.environ["COMMR_HOST_HEADER"]
TOKEN, SECRET = os.environ["COMMR_API_TOKEN"], os.environ["COMMR_WEBHOOK_SECRET"]
HEADERS = {"Authorization": f"Token {TOKEN}", "Host": HOST, "Accept": "application/json"}


def commr_get(path: str, **params) -> dict:
    r = requests.get(f"{BASE}/api/v1/public/{path}", headers=HEADERS, params=params, timeout=60)
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code != 200 or not body.get("status"):
        raise RuntimeError(f"{r.status_code} {body.get('error_code', '')}: {body.get('message') or body.get('detail') or r.text[:200]}")
    return body["data"]


# (1) Setup: refresh metadata, remap only when the fingerprint moves.
def refresh_metadata(store) -> None:
    meta = commr_get("indicators/metadata")
    if meta["fingerprint"] != store.get("fingerprint"):
        store.save_metadata(meta)            # upsert indicators, category codes, org units, projects
        store.report_unmapped(meta)          # anything without a DHIS2 UID → reconciliation


# (2) Push: the webhook handler. Verify, dedupe, enqueue, answer fast.
def verify(raw: bytes, headers, max_skew: int = 300) -> bool:
    ts = headers["X-CoMMR-Timestamp"]
    if abs(time.time() - int(ts)) > max_skew:
        return False
    expected = hmac.new(SECRET.encode(), ts.encode() + b"." + raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, headers["X-CoMMR-Signature"].removeprefix("sha256="))


def on_webhook(raw: bytes, headers, store, queue) -> int:
    if not verify(raw, headers):
        return 401
    if headers.get("X-CoMMR-Event") != "indicators.snapshot":
        return 200                           # ignore other / unknown events here
    if store.seen_delivery(headers["X-CoMMR-Delivery"]):
        return 200                           # a retry of something already staged
    queue.enqueue(publish, json.loads(raw)["data"])
    return 202


# (3) Pull: backfill, nightly safety net, or targeted check.
def backfill(store, queue, period_from: str, period_to: str) -> None:
    queue.enqueue(publish, commr_get("aggregates/indicators", period_from=period_from, period_to=period_to))


# Shared: snapshot → dataValueSets, applying the zeroing rule only when complete.
def publish(snapshot: dict, store, dhis2) -> None:
    rows = {}
    for v in snapshot["values"]:
        key = (v["indicator"], v["period"], v["org_unit"]["code"], v["project"]["id"], v["category"])
        rows[key] = str(v["value"])
    if snapshot["complete"]:
        for key in store.published_keys(periods=snapshot["periods"]):
            rows.setdefault(key, "0")        # published before, absent now → zero
    data_values, unmapped = store.map(rows, snapshot["catalogue_version"])
    store.queue_reconciliation(unmapped)
    dhis2.post("/api/dataValueSets", params={"importStrategy": "CREATE_AND_UPDATE"},
               json={"dataSet": store.data_set, "dataValues": data_values})
    store.mark_published(rows)
```

---

## 9. Recommended schedule

| When | Do |
|---|---|
| **First install** | `metadata` → build mappings → pull history in 12-month windows (`period_from`/`period_to`) → publish |
| **Each webhook** (~02:00 daily) | Verify → dedupe → stage → publish |
| **Daily, after 02:00** | Re-read `metadata`. Remap if the `fingerprint` changed |
| **Daily safety net** (e.g. 06:00) | If no `indicators.snapshot` arrived today, pull with no parameters (previous and current month, `complete: true`) and publish |
| **After downtime** | Pull every month you missed, unfiltered |
| **Testing a mapping** | Filtered pull (`indicator=…&ward_code=…`), or ask an admin to press *Send indicators* on your webhook row |

---

## 10. Troubleshooting

| Symptom | Likely cause |
|---|---|
| `400` with an HTML or plain body | The `Host` header is not the public domain |
| `401` | Token revoked or rotated. Get the new one from the operator |
| `403 FORBIDDEN` | The token lacks `aggregates:read`, or its user lost `view_dashboards` |
| `values` empty but the platform has data | The token user's project or geo assignment is narrow, the records aren't approved yet, or the month is wrong (values are bucketed by the activity date, see `dhis2-indicator-push.md` §6) |
| Signature never matches | You verify re-serialized JSON instead of raw bytes, the secrets differ, or a clock is off by more than 300 s |
| The same month arrives every day | By design: re-sent so late approvals land. Upsert |
| A category code you haven't mapped | A new option was added on the platform. The metadata `fingerprint` will have changed. Remap |
| `catalogue_version` changed | An indicator's meaning changed. Review the definitions, then update the mapping |

On the platform side, operators can watch each delivery (status, attempts, response
code) in **Settings → Integrations → Delivery log**. The *Indicators* tab shows the
catalogue, the last push and the next scheduled run.
