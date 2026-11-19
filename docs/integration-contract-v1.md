# SMART CoMM-R — Integration Contract v1 (the DHIS2 Middleware seam)

> **Frozen contract** for the DHIS2 Integration Middleware team (SAD §4.2, §5.4,
> §6.5–6.6, I-ADR-002). The machine-readable slice lives in `frontend/openapi.json`
> (paths under `/api/v1/public/`). This document is the human-readable companion;
> treat both as versioned — breaking changes bump the base path to `/api/v2/public/`,
> additive changes reserve new paths and keys.
>
> The seam between the two delivery teams is **this document plus that schema**, not
> shared infrastructure. From the platform's point of view the middleware is simply
> one of the scoped-token external consumers — it enjoys no privileged path (P-QA-6).

All endpoints return the standard envelope:

```json
{ "status": true,  "message": "…", "data": { … } }
{ "status": false, "message": "…", "data": null, "error_code": "MACHINE_READABLE" }
```

Base path: `/api/v1/public`. Error codes: `UNAUTHORIZED` (401), `FORBIDDEN` (403),
`NOT_FOUND` (404), `VALIDATION_ERROR` (400), `RATE_LIMIT_EXCEEDED` (429).

---

## 1. Authentication

```
Authorization: Token commr_<prefix>_<secret>
```

A **machine token**, issued by an instance administrator (`manage_integrations`) in
Settings → Integrations. Not a JWT and not interchangeable with one: `Bearer`
belongs to the web app's 15-minute access token, and the public endpoints accept
the `Token` scheme *only*.

Properties the consumer can rely on:

| Property | Behaviour |
|---|---|
| Lifetime | Long-lived; no refresh flow. Revoked or rotated by the operator at any time. |
| Storage | Only a SHA-256 digest is stored. The plaintext is shown once, at issue. |
| Revocation | Immediate — a revoked token answers `401` on its next call. |
| Principal | Every token speaks for a user account. Deactivating that user disables the token. |
| Audit | **Every** authenticated call is recorded (actor, path, method, scopes, IP). |
| Rate limit | Platform floor of 120 requests/minute across the surface (operator-configurable, plus whatever the reverse proxy adds). |

### 1.1 Scopes

| Scope | Grants | The principal must also hold |
|---|---|---|
| `submissions:read` | `GET /submissions` | `review_submissions` |
| `facts:read` | `GET /report-facts` | `manage_reports` **or** `approve_reports` |
| `aggregates:read` | `GET /aggregates/campaign`, `GET /aggregates/indicators`, `GET /indicators/metadata` | `view_dashboards` |
| `forms:replicate` | `POST /form-definitions` | `manage_forms` |

Scopes **narrow, never widen**. Three independent gates run on every call — the
token's scope, the principal's permission, and the principal's geographic
assignment — and none can loosen another. A token requested with a scope its
principal cannot back is refused at issue time rather than 403-ing forever after.

Calling an endpoint outside the token's scopes returns `403 FORBIDDEN` naming the
missing scope. Nothing in this API is PII-bearing by default; fields a scope cannot
request are absent from the serializer, never blanked client-side.

---

## 2. `GET /api/v1/public/submissions` — approved submissions

The Fetch Connector's primary diet. **Approved records only**, always: the filter
lives inside `workflow`'s state machine, so no unreviewed capture can reach this
surface (architecture §7.5).

### Query

| Param | Default | Notes |
|---|---|---|
| `cursor` | — | Opaque checkpoint from the previous page's `next_cursor` |
| `limit` | 200 | 1–500 |
| `tool_code` | — | e.g. `mob05_stakeholder`, `rep07_tally` |
| `project` | — | Project UUID |

### Response (`data`)

```json
{
  "items": [
    {
      "id": "0192…",                     // stable server id — dedup on this
      "tool_code": "mob05_stakeholder",
      "tool_name": "Stakeholder Identification",
      "form_version": 2,
      "project": "uuid|null",
      "community": "uuid|null",
      "community_name": "Unguwar Rimi",
      "org_unit": { "state_code": "KN", "lga_code": "KN-GWA", "ward_code": "KN-GWA-01" },
      "payload": { … },                  // the captured answers, at `form_version`
      "captured_at": "2026-08-03T09:00:00Z",
      "reviewed_at": "2026-08-04T11:20:00Z",
      "updated_at": "2026-08-04T11:20:00Z"
    }
  ],
  "count": 1,
  "next_cursor": "MjAyNi0wOC0wNFQxMToyMDowMHwwMTky…"
}
```

`payload` is transformed by **you**, against the form definition at `form_version`
— that division of labour is the point of the seam (SAD §6.6, Transformation
Engine).

### 2.1 Checkpoint semantics

- Items are ordered by `(updated_at, id)` — a **total** order, the same one the
  mobile sync streams use.
- `next_cursor` encodes the last item's position. Store it; resume from it.
- Re-fetching from a stored cursor is **stable and idempotent**: the same cursor
  always answers the same way, never replays what it already delivered, and never
  skips. An empty page returns the cursor you sent, so a quiet stream does not
  rewind.
- A record approved *after* your checkpoint appears on the next call, because
  approval bumps `updated_at`. That is also why a re-approved or corrected record
  can appear again with the same `id` — dedup on `id` and upsert.

---

## 3. `GET /api/v1/public/report-facts` — approved report facts

Approved narrative reports with their **stamped** facts document — the immutable
version the approver signed, not the newest one. A report regenerated after
sign-off keeps serving the approved version here (W-REP-002).

### Query

`cursor` · `limit` (1–200, default 100) · `template` (`weekly|activity|monthly|handover`) · `project`

### Response (`data.items[]`)

```json
{
  "id": "0192…",
  "template": "weekly",
  "title": "Weekly Report — Gwarzo, week 32",
  "project": "uuid", "project_name": "Kano Polio Mobilization",
  "scope": { "community": "uuid" },
  "period_start": "2026-08-01", "period_end": "2026-08-07",
  "facts_version": 3,
  "builder_version": "weekly-facts-1",
  "built_at": "2026-08-08T07:10:00Z",
  "document": { … },                    // the deterministic facts document
  "approved_at": "2026-08-08T09:00:00Z",
  "updated_at": "2026-08-08T09:00:00Z"
}
```

Same cursor semantics as §2.1. Drafting and in-review instances are absent by
construction — prose nobody has signed cannot leave the platform.

---

## 4. `GET /api/v1/public/aggregates/campaign` — approved tally aggregates

The first DHIS2 target (ADD-REP §6): approved REP-07 tally and REP-06
non-compliance actuals, grouped by **(org unit, period)**.

Approved-only needs no filter here at all: a tally row exists *because* a
submission was approved — the materializer is the sole writer — so there is no
unapproved row to exclude.

### Query

| Param | Default | Notes |
|---|---|---|
| `period_type` | `daily` | `daily` · `weekly` · `monthly` |
| `date_from` / `date_to` | — | Inclusive, on the **implementation date** (the day the work happened, never the review date) |
| `project` | — | Project UUID |

### Response (`data.items[]`)

```json
{
  "org_unit": {
    "level": "ward",                    // deepest known level: ward | lga | state
    "code": "KN-GWA-01", "name": "Gwarzo ward",
    "state_code": "KN", "lga_code": "KN-GWA", "ward_code": "KN-GWA-01",
    "settlement": "Unguwar Rimi"
  },
  "period": "20260803",                 // DHIS2 period identifier
  "period_type": "daily",
  "period_start": "2026-08-03", "period_end": "2026-08-03",
  "tally_count": 2,
  "dip_days": ["uuid", "uuid"],
  "values": {
    "households_visited": 84, "children_u5": 210, "children_immunized": 198,
    "out_of_house_total": 12, "zero_dose_total": 7,
    "vials_received": 40, "vials_used": 31, "vials_returned": 8,
    "noncompliant_households": 5, "children_absent": 6, "revisited_resolved": 3,
    "coverage_rate": 0.9429            // immunized / under-5, null when under-5 is 0
  }
}
```

Period identifiers follow DHIS2: `yyyyMMdd` (daily), `yyyyWn` ISO week (weekly),
`yyyyMM` (monthly).

**Deliberately not cursored.** An aggregate is a recomputation over a window, not
an append-only stream: a late-approved tally changes a total a cursor would already
have walked past. Re-fetch the window you care about — which is also how a
`dataValueSets` import behaves (upsert by element + period + org unit).

**What this is not.** "Shaped" means period-normalized and stably coded. Which data
element each figure becomes, and how these codes map to DHIS2 org-unit UIDs, is the
middleware's mapping catalogue (I-ADR-008). Putting the crosswalk here would put it
in two places.

---

## 4a. `GET /api/v1/public/aggregates/indicators` — CoMM-R indicator snapshot

*Added in phase 58 (additive, per §8).* The eHA CoMM-R Indicator Framework — 30
indicators (`CMR-IND-01` … `CMR-IND-30`, catalogue version 2 since phase 61) computed
from **approved** records only, monthly (`yyyyMM`), keyed on a settlement org unit
(registry code, or ward code + normalized name; ward, LGA and state codes alongside), a project id and a category
(sex, an option-list code, or `""`). The same document the daily `indicators.snapshot`
webhook carries (§6); this path is how the middleware backfills or reconciles a month.

Query: `period_from`, `period_to` (`yyyyMM`, inclusive; at most 12 months; default
the previous and current month). Not cursored, for the reason §4 gives.

*Phase 60 (additive):* optional filters `indicator` (comma-separated CMR codes; an
unknown code is `400 VALIDATION_ERROR`), `project` (id), `state_code`, `lga_code`, and
`ward_code` (phase 61). A
filtered document carries `complete: false` and echoes a `filters` object. Only a
`complete: true` document may be used to zero previously published values.

`data` is the snapshot document. **Full field reference, worked example, catalogue
and DHIS2 mapping guide: [`docs/dhis2-indicator-push.md`](dhis2-indicator-push.md).**

---

## 4b. `GET /api/v1/public/indicators/metadata` — indicator setup and reference

*Added in phase 60 (additive, per §8).* Scope `aggregates:read`, no query. Reference
data only, no record content. It gives the middleware what it needs to build its
mapping before the first value arrives:

- the catalogue (`indicators[]`), each with `category_set` and `category_options`,
  the exact `category` codes its values can carry. Retired option codes are included,
  flagged `active: false`;
- `category_sets` and `option_lists`;
- `org_units`: every active state, LGA (with its `state_code`) and ward (with its
  `lga_code`), plus the settlements the principal's communities are in, keyed as their
  values are (phase 61);
- `projects` the principal can see (each one becomes an attributeOptionCombo);
- `fingerprint` (`sha256:` over the document, less `generated_at`). Re-read it daily
  and remap when it changes.

*Phase 61:* catalogue version 2 followed eHA's revised sheet (campaign indicators
21–25; Monitoring now 26–28, Reporting 29–30) and moved values from LGA to settlement
level. Both changes landed before any middleware consumed the feed. A version-1
mapping must be rebuilt.

**Developer hand-off guide: [`docs/dhis2-middleware-developer-guide.md`](dhis2-middleware-developer-guide.md).**

---

## 5. `POST /api/v1/public/form-definitions` — form-definition replication

The **only** inbound path, and the single exception to the one-way invariant
(SAD §5.4, I-ADR-002). Requires `forms:replicate`.

### Request

```json
{
  "code": "mon02_supervision",
  "title": "Supervision visit",
  "document": { "$schema": "…", "type": "object", "properties": { … }, "render": { … } }
}
```

Three fields, and that is the design: there is no field here through which a
reporting value could travel. The definition lands in the Form Engine's **ordinary
publication workflow** — a new immutable version, never a mutation of a published
one — so versioning rules live in exactly one place. The `document` must satisfy
the rendering contract (`docs/rendering-contract-v1.md`); a definition without a
valid `render` block is rejected, because a device could not render it.

### Response — `201`

```json
{ "id": "0192…", "code": "mon02_supervision", "version": 3, "published_at": "2026-08-09T10:00:00Z" }
```

### Rejection — `400 VALIDATION_ERROR`

```json
{ "status": false, "message": "Replicated definition rejected: Schema cannot be published: render block missing or contract-invalid.",
  "error_code": "VALIDATION_ERROR",
  "data": { "errors": [ { "path": "render", "code": "RENDER_MISSING", "message": "Document has no render block." } ] } }
```

A rejected definition is rolled back whole: it consumes no version number, so a
retry after a fix still publishes the version you expected.

Making this path bidirectional would take a new service method and a new ADR —
deliberate friction (I-ADR-002).

---

## 6. Outbound webhooks

Instead of polling on a timer, register an endpoint and be told. Configured by the
operator in Settings → Integrations; each webhook has its own signing secret and
event subscriptions.

### Event registry

| Event | Fires when |
|---|---|
| `submission.approved` | A submission reaches `approved` (after its materializer runs) |
| `report.approved` | A narrative report's **final** sign-off gate closes |
| `tally.approved` | An approved REP-07 tally is materialized |
| `indicators.snapshot` | Daily at `INDICATOR_PUSH_HOUR` (default 02:00, server time zone), or when an operator presses **Push indicators now** — phase 58 |

### Request

```
POST <your url>
Content-Type: application/json
User-Agent: smart-commr-webhook/1
X-CoMMR-Event: submission.approved
X-CoMMR-Delivery: 0192…                 // delivery id; stable across retries — dedup on it
X-CoMMR-Timestamp: 1786000000           // unix seconds
X-CoMMR-Signature: sha256=<hex>
```

```json
{
  "event": "submission.approved",
  "occurred_at": "2026-08-04T11:20:00Z",
  "data": {
    "submission": "0192…", "tool_code": "mob05_stakeholder", "form_version": 2,
    "project": "uuid|null", "community": "uuid|null",
    "approved_at": "2026-08-04T11:20:00Z"
  }
}
```

`data` for `report.approved`: `report`, `template`, `project`, `period_start`,
`period_end`, `facts_version`, `approved_at`.
`data` for `tally.approved`: `tally`, `submission`, `dip_day`, `project`,
`implementation_date`, plus the household roll-ups (`households_visited`,
`children_u5`, `children_immunized`, `coverage_rate`, …).

A notification says *what changed and where to fetch it*; it never carries the
record. Fetch through §2–§4 with your token.

The one exception is `indicators.snapshot`, whose `data` **is** the §4a snapshot —
aggregate counts only, no record and no personal data. It is complete for the months
it lists: zero (or delete) anything you published for those months that it no longer
contains. See [`docs/dhis2-indicator-push.md`](dhis2-indicator-push.md).

### Verifying the signature

```python
expected = hmac.new(secret.encode(), f"{timestamp}.".encode() + raw_body, hashlib.sha256).hexdigest()
hmac.compare_digest(expected, signature.removeprefix("sha256="))
```

Sign over the **raw body bytes**, prefixed by the timestamp and a `.`. Reject
deliveries whose timestamp is far from your own clock — that is what makes a
captured delivery non-replayable.

### Delivery guarantees

- **At-least-once.** Answer `2xx` to acknowledge; anything else is a failure.
  Dedup on `X-CoMMR-Delivery`.
- **Retries**: up to 5 attempts at 30 s, 2 min, 5 min, 15 min. Then the delivery is
  marked failed and stays in the operator's delivery log, re-queueable by hand.
- **Timeout**: 15 seconds per attempt.
- A failing endpoint never blocks anything on the platform side: delivery is queued
  after the approving transaction commits and runs on the worker, so an approval
  cannot be delayed — or undone — by your availability.

---

## 7. Operating notes

- **Token hygiene.** Rotate through Settings → Integrations; rotation issues a new
  secret, revokes the old one, and keeps the audit chain (`rotated_from`). Plan for
  a short overlap by deploying the new secret before rotating.
- **Geographic scope.** If the operator gives your principal a state/LGA/ward
  assignment, every read here is silently narrowed to it. An unexpectedly empty
  fetch is more often a scope assignment than a bug.
- **Version pinning.** `form_version` travels with every submission; transform each
  record against the definition version it was captured under (I-ADR-007 mirrors the
  platform's immutable form versions).
- **Provenance.** Store our `id` (submissions), `facts_version` (reports) and
  `X-CoMMR-Delivery` (webhooks). Combined with our audit log, a value published in
  DHIS2 traces back to the capturing device in a few minutes (P-QA-7 + I-QA-7).

## 8. Reserved slots

Additive by design — the following are anticipated and will not break v1:
`/api/v1/public/aggregates/<other-tool>` for aggregate families beyond the campaign
tally (the first, `aggregates/indicators`, landed in phase 58 — §4a; its reference read `indicators/metadata` in phase 60 — §4b); further `WebhookEvent` codes (unknown events must be ignored by consumers);
additional keys inside `values` and `data` objects.
