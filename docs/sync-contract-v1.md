# SMART CoMM-R — Mobile Sync Contract v1

> **Frozen contract** for the Flutter team (SRD-M §5, architecture §7.1). The
> machine-readable slice lives in `frontend/openapi.json` (paths under
> `/api/v1/sync/`). This document is the human-readable companion; treat both as
> versioned — breaking changes bump to v2, additive changes reserve keys (see
> [Reserved slots](#reserved-slots)).
>
> **Status at release (reviewed 2026-07-30, phase 25).** v1 is complete and frozen.
> Everything in §7 is **additive**: a handset built against the original v1 keeps
> working untouched, which is why the server has been able to ship ahead of the app
> throughout. One item still needs eHA's word — the `supersedes` window closes when a
> supervisor *claims* a record rather than when it is approved (§7.6), marginally
> narrower than M-MOB05-040's wording. Nothing else is open.
>
> Companion contracts: `docs/rendering-contract-v1.md` (how the app renders a form)
> and `docs/integration-contract-v1.md` (the DHIS2 middleware's read surface).

All endpoints return the standard envelope:

```json
{ "status": true,  "message": "…", "data": { … } }
{ "status": false, "message": "…", "data": null, "error_code": "MACHINE_READABLE" }
```

Base path: `/api/v1`. All sync endpoints require a Bearer access token
(`Authorization: Bearer <access>`).

---

## 1. Device binding

Mobile sessions bind a `device_id` at login. Pass it to `POST /api/v1/auth/token`:

```json
{ "email": "…", "password": "…", "device_id": "handset-ABC123" }
```

The server embeds `device_id` as a JWT claim on the access token (and preserves it
across refresh rotation). Every `/sync/*` call reads the bound device from that
claim — the device is **lazily registered** on first batch push. A batch whose body
`device_id` differs from the token claim is rejected `FORBIDDEN`
(single-owner capture, M-SYS-005; architecture §9.1).

---

## 2. Push — `POST /api/v1/sync/batch`

Idempotency-Key = **`device_id` + `batch_no`**. ≤ **200** records, processed in one
DB transaction. A retransmit of the same `(device_id, batch_no)` **replays the
original response byte-for-byte** for 7 days and writes nothing new (P-QA-2).

### Request

```json
{
  "device_id": "handset-ABC123",
  "batch_no": 7,
  "records": [
    {
      "client_uuid": "018f…-uuidv7",   // minted on device at capture
      "tool_code": "mob05_stakeholder",
      "form_version": 1,
      "payload": { … },                 // validated against the captured schema version
      "project": "uuid|null",
      "community": "uuid|null",
      "captured_at": "2026-07-20T09:00:00Z",  // device clock, display only
      "seq": 42                         // monotonic device ordering (processed in seq order)
    }
  ]
}
```

### Response (`data`)

```json
{
  "batch_no": 7,
  "received_at": "2026-07-20T09:03:11.512Z",   // server-authoritative
  "results": [
    { "client_uuid": "018f…", "server_id": "uuid", "status": "accepted",  "reason": "", "errors": [] },
    { "client_uuid": "0190…", "server_id": "uuid", "status": "duplicate", "reason": "", "errors": [] },
    { "client_uuid": "0191…", "server_id": null,   "status": "rejected",  "reason": "No published schema for foo v1.", "errors": [{ "path": "…", "message": "…" }] }
  ],
  "id_map": { "018f…": "server-uuid", "0190…": "server-uuid" },
  "clock_skew_seconds": 3.1
}
```

- `status` ∈ `accepted` (newly stored) · `duplicate` (this `(device_id,client_uuid)`
  already existed — idempotent, not an error) · `rejected` (validation failed;
  `reason` is plain-language, `errors` carries field-level detail). Rejected records
  are never silently dropped — the device surfaces them as needs-attention items.
- `id_map` maps **every** `client_uuid` the device has ever pushed (this batch **and
  earlier batches**) to its `server_id`, so cross-tool references resolve
  transparently (M-DATA-004). Records that reference another record by `client_uuid`
  should be ordered so the referent has the lower `seq`.
- `clock_skew_seconds` = `received_at − max(captured_at)`; logged per session.

Batch errors (whole request): `VALIDATION_ERROR` (> 200 records / malformed body),
`FORBIDDEN` (device-binding mismatch), `UNAUTHORIZED`.

---

## 3. Pull streams (cursored deltas)

Three independent streams, each with its **own cursor**. Call
`GET /api/v1/sync/<stream>?cursor=<opaque>`; omit `cursor` for the first (full)
pull. Persist the returned `next_cursor` per stream and pass it back next time.
Cursors are opaque base64 tokens — do not parse them.

### 3.1 `GET /sync/schemas`

Published form schemas the device caches. New versions arrive as new rows; the
highest version per `code` wins. In-flight submissions keep their original version
(P-QA-5).

```json
{ "items": [ { "id": "…", "code": "mob05_stakeholder", "version": 2, "title": "…", "category": "…", "document": { … }, "published": true, "published_at": "…", "updated_at": "…" } ],
  "next_cursor": "…" }
```

Cursor style: composite `(updated_at, id)` — the stream quiesces exactly (a row
delivered on one page is strictly excluded on the next).

### 3.2 `GET /sync/reference`

Geo registries (states → LGAs → wards → settlements, geo-scoped to the caller),
flat registries (regulatory authorities, organizations, health facilities), and
option lists — the offline-complete picker data (M-SYS-011).

```json
{
  "items":       [ { "kind": "state|lga|ward|settlement|regulatory-authority|organization|health-facility|option_list", "id": "…", … } ],
  "tombstones":  [ { "kind": "state", "id": "…" } ],
  "scoring_weights": [],
  "next_cursor": "…"
}
```

- Delivers a **full server-authoritative snapshot** whenever anything in scope has
  changed since the cursor, and empty `items`/`tombstones` when the device is
  current. Reference data changes rarely (P-QA-5), so a full re-send is cheap.
- **Tombstones**: deactivated entries (`active=false`) — the device drops them. Geo and the flat registries only; an option **item**'s retirement rides inside its list's payload as `active: false`, and the device filters on that (its catalogue keeps the row so a stored answer still resolves a label).
- **Removal is retirement, by construction.** Reference data is soft-deleted (W-SYS-013): a removed row could not be expressed here at all, and worse, deleting the most-recently-edited row lowers the `updated_at` high-water mark below the device's own cursor — so the server reports *unchanged* and suppresses every other pending reference change on this stream. Retiring bumps `updated_at`, so the snapshot re-sends.
- Cursor style: `updated_at` high-water mark.
- **Settlements:** bounded by the caller's projects' states, and a handset may page
  them on their own stream instead — see §7.19.

### 3.3 `GET /sync/inbox`

Review outcomes for **this device's** submissions, plus device-level signals.

```json
{
  "outcomes": [ { "server_id": "…", "client_uuid": "…", "tool_code": "…", "state": "approved|rejected|redo_requested|under_review", "reason_code": "…", "reason": "…", "reviewed_at": "…", "updated_at": "…", "id": "…" } ],
  "wipe": false,
  "dip_schedule": [],
  "dip_plans": [],
  "tracker_rows": [],
  "transition_rows": [],
  "next_cursor": "…"
}
```

- `outcomes` surface state transitions in *My Work*. Cursor style: composite
  `(updated_at, id)`.
- `wipe: true` instructs the device to remote-wipe on next contact (M-SYS-003).
- `dip_schedule`: approved DIPs with their days (Phase 12, §7.5).
- `dip_plans`: DIP **headers** in scope, every status, no content — the field day
  plan's pick list (§7.15).
- `tracker_rows` / `transition_rows`: the two living trackers' rows, one key each
  (§7.3, §7.11). **One key per kind, never one key with a discriminator inside** —
  see §7.11 for why.

---

## 4. State vocabulary

The **server** state machine is authoritative (architecture §7.5):

```
captured → queued → synced → under_review → approved | rejected | redo_requested
```

The device's local `submissions.state` uses a narrower vocabulary for UI; map it as:

| Server state      | Device UI (M-SYS-020) |
|-------------------|-----------------------|
| captured / queued | Pending               |
| synced            | Synced                |
| under_review      | Synced (in review)    |
| approved          | Approved              |
| rejected          | Needs attention       |
| redo_requested    | Needs attention       |
| superseded        | Replaced (terminal)   |

Records rejected on push (schema failure) are also *Needs attention* locally. A record is
**never mutated in place** once delivered: a correction is always a new submission linked to
the original via `supersedes` — before review (§7.6) and after a rejection alike.

---

## 5. Reserved slots

Frozen now, populated later — no contract change required when they fill:

| Key                          | Stream     | Arrives in |
|------------------------------|------------|-----------|
| `scoring_weights`            | reference  | Phase 8 (W-BE-011) |
| `dip_schedule`               | inbox      | Phase 12 (MOB-13) |
| `tracker_rows`               | inbox      | Phase 16 (MON-01) |
| `transition_rows`            | inbox      | Phase 34 (MON-03) |
| `dip_plans`                  | inbox      | Phase 44 (MOB-13 field leg) |

---

## 6. Error codes

`UNAUTHORIZED` (401) · `NO_PROJECT_ASSIGNED` (401, login/refresh with a device claim — §7.8) ·
`FORBIDDEN` (403, device binding; also a record filed against an unassigned project — §7.8) ·
`VALIDATION_ERROR` (400) · `NOT_FOUND` (404) · `INVALID_TRANSITION` (409) ·
`STALE_ROW_VERSION` (409) · `INTERNAL_ERROR` (500). See the platform response-format
contract for the full list.

Two codes live at **record** level rather than on the envelope, in `errors[]`, and a
device branches on both — note that they use different keys, which is easy to miss when
reshaping the array: `errors[].error_code` for `STALE_ROW_VERSION` (§7.2), and
`errors[].code` for `UNKNOWN_OPTION_CODE` and the cross-check codes of §7.4. A record
rejected for either is worth **requeuing rather than burning**: both mean the device is
behind the server, not that the capture was wrong.

---

## 7. Additive extensions

§7.1–7.7 are the v1.1 Monitoring component; §7.8–7.9 are the project-scoping work of
phase 26; §7.19 is the settlement-scale work that followed phase 61. The heading used to read "(Monitoring component)", which stopped being true
once §7.8 was appended.

All changes below are **strictly additive** — no existing field changed shape, so
v1 clients keep working (the contract is frozen; breaking changes go to v2).

One exception is called out where it applies: §7.8's login precondition is additive on
the wire and **not** backwards-compatible for operations, because a session that used
to be granted is now refused.

### 7.1 New tool_codes (zero contract change)
The batch push and schemas stream are generic over `tool_code`. New Monitoring/
Reporting tools become syncable simply by publishing their `FormSchema`. No
push/pull shape changes. Tool-code inventory as of phase 29 — **all published and
syncable**:

| tool_code | Tool | Shape on the batch |
|---|---|---|
| `mob02_screening` · `mob04_community` · `mob05_stakeholder` · `mob07_resource` · `mob09_needs` · `mob10_prioritization` · `mob11_problem_tree` · `mob12_problem_analysis` | Mobilization capture | one-shot submission |
| `mob08_activity` | MOB-08 Action Plan — one activity added from the field (W-MOB08-040) | one-shot submission; on approval appended to the community's web-owned plan grid |
| `mob18_activity` | MOB-18 Transition Road Map — one activity added from the field (W-MOB18-020) | one-shot submission; on approval appended to the community's roadmap grid |
| `mon01_row_update` | MON-01 living-tracker row delta | applied + auto-approved (§7.2) |
| `mon02_supervision` | MON-02 supervision checklist | one-shot submission |
| `mon04_attendance` | MON-04 attendance session — **v2** adds the activity anchor (`activity_source_kind` required, `activity_source_id` for the two planned sources) | one-shot submission; a plan row the server cannot resolve **to the community the session names** is refused as one `rejected` record (`path: activity_source_id`). v1 stays published and reads as `unplanned` |
| `rep07_tally` | REP-07 house-to-house tally (per DIP day) — **v2** (2026-09-19) is the campaign day as a workspace: door-side zero-dose and missed-children steppers per household with the NC-1 reason, `out_of_house_sites[]`, same-day `revisits[]`, a computed `day_summary` | one-shot submission + cross-checks (§7.4); v1 stays published and validates as before |
| `rep06_noncompliance` | REP-06 revisits (child absent / non-compliance) — **v2** rows carry `origin_tally_household_n`, `absent_reason_code` / `noncompliance_reason_code`, `who_intervened_code` | one-shot submission + cross-checks (§7.4) |
| `rep01_weekly` | REP-01 weekly field report (W-REP-008, M-REP-005) | one-shot submission; `community` may be null (project-level); on ingest becomes a Reports Studio instance and is reviewed there (§7.12) |
| `rep02_monthly` | REP-02 monthly narrative report (M-REP-006) | one-shot submission; `community` may be null; reviewed in Reports Studio (§7.12) |
| `rep05_activity` | REP-05 activity report (M-REP-007) — optionally anchored to a MON-01 or MON-03 row via `activity_source_id` | one-shot submission; `community` required; reviewed in Reports Studio (§7.12) |
| `rep03_payment` | REP-03 payment sheet (W-REP-013, M-REP-008) — the same activity anchor as MON-04 v2, then a `payees[]` card list | one-shot submission; `community` **required and already known to the server**; owned by the payments tool, not the review queue — **held, matched or refused against the activity's attendance** (§7.13) |

### 7.2 Living-tracker row deltas (W-MON-001, M-MON01-030, M-MON03-030)
A living-tracker row update rides the ordinary `POST /sync/batch` as a record whose
`tool_code` names **which** tracker it belongs to:

| `tool_code` | Tracker | Arrived in |
|---|---|---|
| `mon01_row_update` | MON-01 Implementation Tracker | Phase 16 |
| `mon03_row_update` | MON-03 Transition Tracker | Phase 34 |

A code per kind rather than a `kind` field inside one payload, and the reason is that
the handler has to know which model a bare `tracker` uuid belongs to *before* it can
look it up. The two handlers therefore refuse each other's ids with `NOT_FOUND`, which
is a real guard rather than a formality: a delta filed under the wrong code names a row
that does not exist. It also keeps §7.8's rule — a device that already switches on a
`tool_code` is never handed a second meaning for it.

Everything below holds for both, identically. The payload:

```json
{ "tracker": "<tracker uuid>", "row_id": "<row uuid>", "row_version": 3,
  "changes": { "status": "ongoing", "comments": "…" } }
```

Unlike one-shot submissions, a row delta is **not** queued for review: the server
applies it inside the batch transaction and **auto-approves** the carrier
submission (`reason_code: "AUTO_APPLIED_ROW_DELTA"`) — living documents have no
draft/current split. Optimistic concurrency is on `row_version`:

* **Applied** → per-record `status: "accepted"`; the row's `row_version` bumps by 1.
* **Stale** (`row_version` ≠ server) → per-record `status: "rejected"`,
  `errors[0].error_code: "STALE_ROW_VERSION"`, and `errors[0].current_row` carries
  the refreshed server row. The device shows the current values and re-applies its
  change on top (server row wins as the base).
* **Unknown option code** → per-record `status: "rejected"`, `errors[0].code:
  "UNKNOWN_OPTION_CODE"`, `errors[0].path: "changes/<column>"`. The row's coded columns
  (`status`, and `priority` on the dissemination checklist) are validated against their
  live option list on every write door since phase 31 — until then this tool, the one
  that bypasses review, was also the one with no vocabulary check. The row is not
  touched and **no carrier submission is stored**, so the identical delta may be pushed
  again under a new `batch_no` once the device has pulled reference data. Note the key:
  `code`, where the stale bullet above uses `error_code`.

  Only values that **change** are checked, so a row the server handed out holding a
  code its list no longer offers can always be written back unchanged — what a device
  can be handed is what it can write back.

### 7.3 Inbox gains `tracker_rows: []`
The `/sync/inbox` stream now carries the MON-01 rows the device-user is
responsible for (M-MON01-010), delivered exactly like `dip_schedule`: composed on
read, geo/project-scoped, co-cursored with the other inbox streams via the shared
`next_cursor` (no stream replays or stalls). Tile context-gating (M-REP-004) needs
nothing new — devices derive it from the cached `dip_schedule`.

**MON-01 rows only.** MON-03's rows ride `transition_rows` (§7.11); this key never
carries them.

### 7.4 Cross-check rejection on ingest — `rep07_tally` / `rep06_noncompliance` (M-REP-002)
These two tools carry arithmetic JSON Schema cannot express. The device blocks
submit on the rules below and **the server mirrors them exactly**, immediately
after schema validation, on every ingest path. A violating record is rejected
per-record (the rest of the batch still commits) with `status: "rejected"`,
`reason` = the specific rules in plain language, and one `errors[]` entry per
violation:

```json
{ "client_uuid": "018f…", "server_id": null, "status": "rejected",
  "reason": "Immunized cannot exceed children under 5 in household 23.",
  "errors": [ { "code": "IMMUNIZED_EXCEEDS_U5",
                "path": "households/22/children_immunized",
                "message": "Immunized cannot exceed children under 5 in household 23." } ] }
```

| `code` | Rule |
|---|---|
| `NO_HOUSEHOLDS` | a tally needs ≥1 household; a non-compliance record needs ≥1 row |
| `NEGATIVE_COUNT` | no counter may be negative |
| `IMMUNIZED_EXCEEDS_U5` | per household, `children_immunized ≤ children_u5` |
| `VIALS_EXCEED_RECEIVED` | per vaccine, `vials_used + vials_returned ≤ vials_received` |
| `UNKNOWN_VACCINE` | `vaccine` must be a `vaccine_types` code (`nopv2`, `bopv`) |
| `REVISIT_FIELDS_WITHOUT_REVISIT` | revisit details only once `revisited = "yes"` (M-REP-003) |
| `REVISIT_DATE_REQUIRED` | a household marked revisited must carry `revisit_date` |
| `ZERO_DOSE_EXCEEDS_IMMUNIZED` | v2: per household, `zero_dose_0_11 + zero_dose_12_59 ≤ children_immunized` |
| `MISSED_EXCEEDS_UNIMMUNIZED` | v2: per household, `children_absent + children_noncompliant ≤ children_u5 − children_immunized` |
| `MISSED_REASON_REQUIRED` | v2: a child absent needs `absent_reason_code`; a non-compliant child needs `noncompliance_reason_code` |
| `UNKNOWN_SITE_TYPE` | v2: `out_of_house_sites[].site_type` must be an `out_of_house_site_types` code |
| `REVISIT_UNKNOWN_HOUSEHOLD` | v2: a same-day `revisits[]` row must name a household that missed a child on this tally |

Every v2 rule is skipped when its fields are absent, so a v1 payload produces exactly
the violations it always did (fixtures 01–06 unchanged; 07–12 added 2026-09-19). The
tally's `revisits[]` rows reuse the two REVISIT_* rules under `revisits/<i>/…`.

`path` is the "/"-joined payload path; `message` is the field-worker sentence. The
normative corpus — payload in, violations out, byte-identical on both platforms —
is `modules/monitoring/tests/golden/campaign_crosschecks/`, shared verbatim with
the mobile repo (the needs-scoring corpus discipline).

The envelope's `project`/`community` may be omitted for these two tools: the
server derives them from the referenced `dip_day` so the record always lands in
the right scoped review queue. Sending them explicitly still wins.

Both tools are one-shot submissions: a tally is **per DIP day** (the next day is a
new tally), `dip_day` references a `DIPDayPlan` id from the cached `dip_schedule`,
and identifiers the device sends are re-derived from the plan on approval (the plan
is the authority). Approval materializes the typed rows that feed
`GET /api/v1/dashboards/campaign/{project}`; nothing unapproved ever aggregates.

### 7.5 `dip_schedule` day shape — distance/time split (phase 18 follow-up)
Each day in the `dip_schedule` inbox payload replaced `distance_time_from_takeoff`
with two fields:

```json
{ "distance_from_meeting_point": "3 km", "estimated_travel_time": "45 minutes" }
```

The source sheet keeps both in one cell and the Excel export still re-joins them
(`"3 km · 45 minutes"`); only capture and the payload are split. **Breaking for any
client already reading the old key** — it is removed, not deprecated in place, and
no device build consumes it yet. Devices that only display the day plan can join
the two for a single line.

### 7.6 Pre-approval corrections — `supersedes` (M-MOB05-040, M-DATA-003)

**Additive. Optional field, one new state. A client that ignores it behaves exactly as
before, so the server ships ahead of the app.**

The problem it solves: a field worker who spots a mistake *after* the batch has gone had
no correct move. Re-pushing the same `client_uuid` hits the idempotency rule in §2 — the
server returns the stored record and the corrected payload is discarded — and pushing a
new `client_uuid` produces a *second* record, which becomes a second stakeholder in the
supervisor's matrix once approved. Both are silent.

Now: **mint a new `client_uuid` for the correction and point `supersedes` at the original.**

```json
{
  "client_uuid": "0192…",              // NEW uuid for the correction
  "tool_code": "mob05_stakeholder",
  "form_version": 1,
  "supersedes": "018f…",               // client_uuid of the record being replaced
  "payload": { … }                     // the corrected content, in full
}
```

- `supersedes` is a **`client_uuid`, resolved within the sending device** — the same
  convention as every other cross-reference (§2's `id_map`). A device can only replace its
  own records (single-owner capture, M-SYS-005).
- The correction is reported `accepted` and queues for review normally. The replaced record
  moves to **`superseded`** and leaves the review queue, so a supervisor never sees the same
  capture twice.
- Both records survive. The correction carries a server-side link to what it replaced, and
  the retired record names its replacement — the audit answers "what did the worker
  originally write" a year later.
- Send them in one batch if you like: order by `seq` so the referent comes first (§2).

#### The window

| Replaced record's state | Result |
|---|---|
| `synced` (delivered, not yet claimed) | **Accepted** — record moves to `superseded` |
| `under_review` (a supervisor has it open) | `409 INVALID_TRANSITION` — *"A supervisor is reviewing that record right now. Wait for their verdict, then send your correction."* |
| `approved` | `409 INVALID_TRANSITION` — official record; corrections are a supervisor's job on the web |
| `rejected` / `redo_requested` | **Accepted**, linked, state unchanged (already terminal) — this is the after-rejection versioning §4 has always described |

Closing the window at `under_review` is marginally narrower than M-MOB05-040's literal
"until approved": pulling a record out from under a reviewer costs them real work and makes
the review trail read as if the record changed under their hands. M-DATA-003's single-owner
stance is the tie-breaker. **Pending eHA confirmation.**

#### Device checklist

1. Mint a **new** `client_uuid`. Reusing the original is the one mistake that fails
   silently — §2's idempotency returns the stored record and the response still looks like
   success.
2. Accept `superseded` as a terminal state in your local mapping (§4). It arrives on the
   *old* record via `/sync/inbox` `outcomes`, so local state converges even if the batch
   response was lost.
3. Offer "edit" while the record is `synced`; stop offering it once it reads
   `under_review`/`approved`. A local withdraw-before-send path is still worth keeping —
   it needs no round trip.
4. Treat the two `INVALID_TRANSITION` refusals as **keep the draft and re-offer**, not as
   needs-recapture: the worker's typing should survive a supervisor claiming the record
   first. The `reason` is plain language, ready to show (§2).

### 7.7 Attendance sheet photographs — `POST /api/v1/attendance-sheets` (M-MON04-030, FR-M-042)

**Additive, and outside the batch.** Media does not travel in `/sync/batch`: a sync
record has no media key, and no published document uses the `photo` widget. A
photographed attendance sheet is *evidence*, not a form answer, so it has its own
three-step device flow.

MON-04 has two capture paths and this is the second one. Digital venue capture is an
ordinary `mon04_attendance` submission (§7.1). The paper path is for the sheet people
actually signed, and **mobile's role ends at the photo** — transcription happens on a
screen large enough to do it honestly.

```
1. POST /api/v1/media/uploads              {filename, mime, size, kind:"image", sha256?}
                                        → {id, upload_url, bucket_key, expires_in}
2. PUT  <upload_url>                       the bytes, straight to object storage
3. POST /api/v1/media/uploads/{id}/confirm   (once per page)
4. POST /api/v1/attendance-sheets
        {source_images: [...], activity_title, community?, project?,
         activity_location?, activity_start?, activity_end?}
                                        → 201 {id, state:"uploaded", page_count, pages: [...]}
5. POST /api/v1/attendance-extracts/{id}/pages     (optional, later)
        {source_images: [...]}          → 200  appends pages 4, 5, …
```

#### A sheet is a bundle of pages (phase 41)

**`source_images` is a list, and it matters.** A CoMM-R register runs to continuation
sheets: the real payment bundle that prompted this — `1.1.9 Dambam WDC Deployment`,
Bauchi — is **160 rows over sixteen photographs of one activity**, with the header
re-copied by hand on every page and `S/No` running unbroken 1 → 160. One bundle is one
extract, one review and one `AttendanceSession`; sixteen separate parks meant sixteen
sessions for one two-day deployment.

- **`source_image` (singular) is still accepted, indefinitely.** It is what shipped
  handsets send, and a server that started requiring `source_images` would have
  stopped every field officer's app from handing in sheets on the day it deployed. One
  id parks a one-page bundle.
- **Order is the page order.** Pages are numbered 1..n in the order the list gives
  them, and the paper's own handwritten corner numbers are neither read nor trusted —
  the Dambam bundle's sixteenth sheet is marked "9".
- **Every id is validated before anything is created.** A bundle with a bad page 9 is
  refused whole rather than parked with a hole in it, and the message names the page.
- **The same media id twice is `VALIDATION_ERROR`.** That is a slip of the capture
  screen, not two pages, and it would double ten attendees.
- **Step 5 is how offline finishes.** A device that could only upload fifteen pages
  before the signal went parks those fifteen and appends the sixteenth later, rather
  than re-shooting the bundle. Appending needs `manage_monitoring` (on the payment
  route, `manage_payments`) — parking evidence is a field action, but adding a page to
  a bundle a reviewer is part-way through changes what will be recorded.
- Page mutation (`PATCH`/`DELETE .../pages/{page_id}`) is refused once the bundle is
  `committed` or `rejected`: its pages are then the provenance of a record.

- **`IsAuthenticated` only.** No `manage_monitoring` and **no AI tier required** —
  parking evidence is not an AI action, and an instance with Tier B off must still let
  a worker hand in the paper they collected. Contrast `POST /attendance-extracts`,
  which is the reviewer's upload-and-digitize action and does need both.
- **`community` is optional and scope-checked when given.** A device may only file
  against a community it could have been delivered (the same rule as §7.2's row
  deltas). Out of scope is `403 FORBIDDEN`.
- `activity_title` is required. The sheet's own printed header is deliberately not
  trusted as the session header.
- Each image must be a confirmed image (`image/jpeg|png|webp`). An unknown or
  non-image id is `VALIDATION_ERROR`.
- **Not idempotent by `client_uuid`** — this is not a sync record. A device that
  retries step 4 creates a second parked sheet, so treat step 4 as the commit point of
  its own local state machine and record the returned `id` before retrying.

What happens next is the server's business, and either route ends in the same ordinary
`AttendanceSession` as digital capture:

| Instance | Route out of `uploaded` |
|---|---|
| Tier B off | a reviewer types the rows off the photographs (`PATCH /attendance-extracts/{id}`) |
| Tier B on | a reviewer starts the model (`POST /attendance-extracts/{id}/digitize`), then reviews |

`digitize` fans out **one vision job per page**. Sixteen small strict-JSON reads rather
than one impossible one — and not only for the token budget: a model asked for 160 rows
in a single response is being asked for the request most likely to come back truncated
halfway down. Per page, a truncated answer is one page that failed, visibly, and it is
re-read on its own while the other fifteen stay reviewable.

**Uploads are a single presigned PUT, not resumable, and the URL expires in ≤15
minutes** (P-ADR-008). A device on a poor link must be prepared to restart step 1 —
request a fresh URL rather than retrying a stale one.

**Chunked/resumable upload (M-SYS-031) has no server counterpart, and after
measuring the storage layer that is a decision rather than a gap** (mobile Phase
11.2, 2026-08-03). S3-compatible multipart cannot express it at the sizes this
system actually moves. Measured against this stack's own MinIO:

| parts | result |
|---|---|
| one part, any size (64 KiB, 200 KiB) | accepted — a sole part is the *last* part, which has no floor |
| 5 MiB + 64 KiB tail | accepted |
| 4 MiB + 64 KiB tail | **rejected, `EntityTooSmall`** |

So every part but the last must be ≥5 MiB. A photographed attendance sheet is
~200 KB (the device caps the long edge at 2000 px), which is **exactly one part** —
byte-for-byte the single PUT above, plus three extra round trips and no
resumability whatsoever. Multipart only begins to help above 5 MiB, and nothing in
this system uploads that from a handset.

Real sub-5 MiB resumability would mean each chunk being its own object via a plain
presigned PUT (those have no floor) and the server assembling them afterwards —
a new model, a worker task and temp-object GC, to save re-sending ~130 KB when a
link drops. Not built, deliberately: revisit if pilot data shows uploads failing.
Until then the resilience that matters is the **bounded retry with a fresh URL per
attempt**, which is what a 15-minute TTL actually demands.

The signed URL a device *reads* is equally short-lived, which is why the
`dip_schedule` inbox payload carries `catchment_map_media_id` and no URL (§7.5): cache
media ids offline, and resolve them to URLs only when something is about to be shown.

---

### 7.8 Project assignment (W-SYS-024, W-SYS-025, M-SYS-007, M-SYS-010)

Additive, in the sense that matters for a shipped handset: one new top-level key
on an existing stream, and one new error code on an endpoint that could already
refuse. **But it changes who can sign in**, so read the login note before
deploying — this is the one §7 item that is not backwards-compatible for
*operations* even though it is for *wire format*.

#### Login now has a precondition

`POST /api/v1/auth/token` **with** a `device_id` is refused unless the account
holds at least one project assignment:

```json
{ "status": false,
  "message": "No project has been assigned to your account. Ask your supervisor to assign one, then sign in again.",
  "data": null,
  "error_code": "NO_PROJECT_ASSIGNED" }
```

- Show the server's `message`. It names the remedy; "unauthorized" or "login
  failed" would send a worker to reset a password that is perfectly correct.
- **No offline bypass.** A device refused here has never held data, so there is
  nothing to fall back to (M-SYS-004's first-login-online rule already covers it).
- The same check runs on **refresh**, so an assignment withdrawn while the worker
  is in the field surfaces at the next reconnect as a failed refresh — the
  existing M-SYS-006 path. Local work continues; queued submissions are preserved
  encrypted; re-authentication is required.
- Superusers are **not** exempt: the question is which project a capture belongs
  to, and privilege does not answer it.
- A login **without** `device_id` — i.e. the web SPA — is unaffected.

On success, `data` gains `assigned_projects` in the same shape as the reference
key below. `GET /auth/me` carries it too.

#### `GET /sync/reference` gains `projects`

```json
{
  "items":       [ … ],
  "tombstones":  [ … ],
  "scoring_weights": [ … ],
  "projects": [
    { "id": "…", "name": "Kano RI 2026", "status": "active",
      "states": [ { "id": "…", "code": "KN", "name": "Kano" } ] }
  ],
  "next_cursor": "…"
}
```

- Only the **caller's assigned** projects. A user assigned to none gets `[]` —
  which on a live session cannot happen, since login would have refused.
- A **new top-level key, not a new `kind` inside `items`**: a v1 handset ignores
  a key it does not know, but switches on the `kind` enum it does. Same reasoning
  and same shape as the `scoring_weights` precedent.
- Sent **whole on every reference pull**, not as a delta. A worker holds a handful
  of projects; a delta on a list that small costs more to get right than it saves.
- `states` is what MOB-04's geo pickers scope to (M-SYS-010) and what FR-M-003's
  project switcher lists.

#### Push-side rejection

Two new per-record rejection reasons on `POST /sync/batch`. Both are **per
record** — the rest of the batch commits, as with any other rejection:

| Condition | `error_code` | Reason shown to the worker |
|---|---|---|
| record names a project the capturer is not assigned to | `FORBIDDEN` | "You are not assigned to the project this record was captured for." |
| `mob04_community` whose state the project does not cover (W-SYS-023) | `VALIDATION_ERROR` | "This project covers *Kano, Jigawa*. A community outside those states cannot be mapped into it." |

Push time is the deliberate enforcement point: it is the last moment the person
who captured the record still has the handset. The same refusal at review reaches
somebody who cannot act on it, and at materialization it is approved work that has
to be unpicked — so approval itself is never blocked by scope, following the
screenings precedent.

A record carrying **no** project is unaffected; not every tool anchors to one, and
absence is not a scoping violation.

#### §6 error codes

Add `NO_PROJECT_ASSIGNED` (401, `/auth/token` and `/auth/refresh` with a device
claim).

---

### 7.9 Deferred community references (W-SYS-026, M-DATA-004)

**Additive, and purely permissive: the server now *accepts* a `community` value it
used to refuse.** No field changed shape and no new key appeared, so a handset built
against the original v1 is unaffected — nothing could have depended on the refusal.

#### The problem

A device names a community by the `client_uuid` it minted when it mapped it, and the
server's `Community` row does not exist until that MOB-04 is **approved**. Between
capture and review, the device's client_uuid is the only identifier for that
community anywhere.

So the most ordinary sequence in the workbook was unfileable: map a community, then
assess it in the same visit with no signal. Both records queue, both push together,
the MOB-04 is accepted — and the MOB-09 naming it is rejected `UNKNOWN_REFERENCE`,
because `community_id` is a foreign key and a client_uuid is not one. Retrying could
not help, and neither could the worker, who had nothing to edit. Reported from the
field 2026-08-17; it cost a completed needs assessment.

#### What happens now

Send the MOB-04's `client_uuid` as the later record's `community` — in the same batch
or a later one. The reference is **deferred**, not refused:

| At | What the server does |
|---|---|
| ingest | Record is `accepted`. Its `community` anchor is stored **null**; your client_uuid stays untouched in the payload. |
| approval of the MOB-04 | Every record that was waiting on that client_uuid is linked to the new community automatically. |

Nothing to retry, nothing to resend, and no window in which the worker has to do
anything. Two boundaries on it:

- A `community` value this instance holds **no MOB-04 for** is a genuinely dangling
  reference and is **still rejected**. Deferral is not a licence to invent ids.
- A record that already has an anchor is never re-anchored, and the source MOB-04 is
  never anchored to the community it produced.

#### ⚠ The MOB-04 must carry the lower `seq`

`POST /sync/batch` processes a batch **in `seq` order** (§2). Deferral works by
finding the MOB-04 the client_uuid belongs to, so if the assessment is processed
first there is nothing on record yet, the reference is treated as dangling, and it is
rejected — the exact failure this section exists to prevent, reintroduced by ordering
alone. Measured both ways:

| Order in the batch | Assessment result |
|---|---|
| MOB-04 `seq` lower | `accepted` |
| MOB-04 `seq` higher | `rejected` — "refers to a project or community that no longer exists" |

§2 has always said to order cross-references so the referent has the lower `seq`.
This is the case where ignoring it costs a record, so treat it as mandatory rather
than advisory. Pinned server-side by
`syncapi/tests/test_deferred_community_order.py`.

#### Learning the community's server id

The batch response does **not** hand back a community id. `id_map` (§2) maps pushed
**submission** `client_uuid`s to submission `server_id`s — communities are a different
entity and are not in it.

To recognise a community it mapped itself, a device bridges in two hops: its capture's
`client_uuid` → the submission `server_id` from `id_map` → the community whose
`source_submission_id` equals that. `id_map` is cumulative across every batch the
device has ever sent (§2), so the first hop keeps working long after the batch that
carried the capture.

> The field name reads like it might hold the device's own identifier, and until
> 2026-08-21 the code comment beside it said exactly that. It does not:
> `materialize_community` stores the submission's **server id**, which is why the
> bridge above needs `id_map` and cannot be a single lookup. Both the comment and
> this note now say the same thing.

#### §6 error codes

Unchanged. A deferred reference is not an error, and a dangling one keeps the
`UNKNOWN_REFERENCE` it already had.

### 7.10 Row history read — `GET …/trackers/{kind}/history` (M-MON01-010, M-MON03-030, W-MON-001)

Both living trackers show a row's audited change trail on the handset, and read it
**live** rather than mirroring it. `{kind}` is `implementation` or `transition` — the
path segment, not a query parameter, because it selects the model:

```
GET /api/v1/communities/{community_id}/trackers/{implementation|transition}/history?row_id={row_id}
→ [ { "row_id": "…", "row_version": 3,
      "diff": {"status": {"from": "planned", "to": "ongoing"}},
      "source": "web" | "sync" | "plan_seed" | "plan_sync",
      "actor": "Amina Bello" | null, "at": "2026-08-27T10:00:00Z" }, … ]
```

Newest first, capped server-side. Scope-gated on the caller's communities and
**deliberately permission-free** — the device must read it and a Field Worker holds no
permissions, which is the same rule the delta write uses in the other direction. A
malformed `row_id` is a `VALIDATION_ERROR`, not a 500.

Not on the inbox, and the reason is worth recording. `TrackerRowChange` is append-only
and never pruned, so a history stream grows without limit and can never quiesce — and
the inbox is a **shared** cursor whose merge pins to whichever stream truncated, so it
would make the others replay, `outcomes` included, which is the one thing a device
cannot re-derive. It would also mirror a fleet-wide record of other people's names onto
a handset permanently. History is provenance, never a decision input, so it is read when
asked for and shown, and the capture path is unaffected when the server cannot be
reached. `POST /api/v1/attendance-sheets` (§7.7) is the precedent for a device-called
endpoint that is not part of the sync loop.

Labels are **not** in the payload: a diff carries the stored code, and both clients
already hold the option catalogue. Adding labels here would duplicate a vocabulary the
rendering contract says is never duplicated into payloads.

---

### 7.11 Inbox gains `transition_rows: []` (M-MON03-010, W-MON-03-030)

MON-03's rows reach the handset on a **new top-level key**, composed, scoped and
co-cursored exactly as `tracker_rows` is (§7.3). Each item additionally carries
`tracker_kind: "transition"`, which is informational: the receiving client should take
the kind from the **key the row arrived on**, never from the field, so a row can only
ever be filed as the kind of the endpoint that carried it.

**Why not simply add them to `tracker_rows`.** This is the case §7.8's rule was written
for, and it is worth spelling out because the failure is silent rather than loud. Every
handset shipped before phase 34 reads `tracker_rows` with no filter and no kind
discriminator. Transition rows arriving there would mirror into the same table and then:

* appear inside the Implementation Plan looking entirely correct — `activity` and
  `status` exist on both kinds, so nothing on the card would look wrong;
* inflate the community activity counts, so a community card promises work the tool
  cannot show;
* and on edit push a `mon01_row_update` against a `TransitionTracker` uuid, which
  returns `NOT_FOUND` — a needs-attention reason that is untrue and that the worker has
  no way to act on.

A new key degrades correctly instead: a v1 handset ignores a key it does not know, so a
pre-phase-34 build against a post-phase-34 server behaves exactly as it did before.
That is the whole argument for the shape, so it is worth observing once on a real
handset rather than assuming it.

A client that reads the new slot must also count it when deciding a page is empty: a
page carrying nothing but transition rows is not a quiet stream, and treating it as one
stops a drain early and leaves rows on the server with nothing saying so.

### 7.12 Field reports are owned by Reports Studio (W-REP-008, M-REP-005..007, FR-M-053)

`rep01_weekly`, `rep02_monthly` and `rep05_activity` ride the ordinary batch push
(§2) and are validated like any other tool. What differs is who reviews them and
what the handset therefore observes.

On ingest, inside the same transaction as the push, each accepted record becomes a
**Reports Studio instance** (`ReportInstance`, `source = field`, state `in_review`)
whose prose is the worker's own text and whose figures are compared with the
platform's facts. It is **not** queued in the generic review queue, and
`POST /api/v1/review/{id}/action` refuses it (`INVALID_TRANSITION`, "reviewed in
Reports Studio"). The submission's own state is only ever a *mirror* of the report's:

| Studio event | Submission state the inbox reports (`outcomes`) |
|---|---|
| accepted on push | `synced` |
| a reviewer first edits or comments on the report | `under_review` (the §7.6 correction window closes here) |
| the report is approved | `approved` |
| a correction (§7.6 `supersedes`) is pushed before that | the old record `superseded`; the new one starts again at `synced` |

`rejected` and `redo_requested` are **not** produced for these tools in this phase —
a reviewer who disagrees with a field report edits it in the Studio and says so in a
comment; there is no "send back to the field" verb yet.

Ingest can refuse a record, and it does so as an ordinary `rejected` result on the
batch (never a 500, never a stalled outbox): a `rep05_activity` without a `community`,
or whose `activity_source_id` names a plan row the server does not hold, comes back
with the rule in plain language. A `community` the server has not seen yet (§7.9) is
**accepted** for all three tools; the report is linked to the community when it
materializes, and until then an activity report's facts wait.


---

### 7.13 Payment sheets are owned by finance (`rep03_payment`, W-REP-013, M-REP-008, FR-M-054)

`rep03_payment` rides the ordinary batch push (§2) and is validated like any other
tool. Two things differ: who reviews it, and that it is **checked against another
record** before anybody can be paid.

The control, in the programme's words: *the recipients of the payment sheet must be in
the attendance, if not all of them, and the payment sheet cannot have more people than
the attendance sheet.* So the sheet names its activity exactly as MON-04 v2 does —
`activity_source_kind` plus, for the two planned sources, `activity_source_id` — and
the server looks for the attendance filed against that same activity.

#### Three routes, decided by whether that attendance exists

| Situation | Record | Payment sheet |
|---|---|---|
| the attendance is here and covers the payees | `accepted` | `draft`, each row linked to the attendee it pays |
| the attendance is **not here yet** | `accepted` | **`awaiting_attendance`** — held, and checked automatically the moment the session commits |
| the attendance is here and does **not** cover the payees | **`rejected`**, naming the rows | none; nothing is written |

Holding rather than refusing is deliberate: the two uploads race each other (a paper
sheet still in Tier-B review, another device's capture), and making a worker re-file
over the order they completed in is punishing them for it.

#### The submission mirrors the sheet

| Finance event | Submission state the inbox reports (`outcomes`) |
|---|---|
| accepted on push (held or draft) | `synced` |
| finance first edits the sheet | `under_review` (`reason_code: CLAIMED_IN_PAYMENTS`) |
| a held sheet's attendance arrives and does not cover it | `rejected` (`reason_code: PAYEES_NOT_ON_ATTENDANCE`, with the names in `reason`) |
| finance finalizes the sheet | `approved` (`reason_code: FINALIZED_IN_PAYMENTS`) |

A rejected sheet is **kept**, with its reasons, so finance sees why rather than finding
it gone. Finance can re-check it by hand (`POST /api/v1/payments/{id}/revalidate`); a
sheet that then matches reopens to `draft` while **the submission stays `rejected`** —
that state is terminal, and reopening it would promise the worker a second verdict that
is not coming.

The sheet is never queued in the generic review queue and
`POST /api/v1/review/{id}/action` refuses it (`INVALID_TRANSITION`) — bank details must
not pass in front of reviewers who are not finance, and a record must not be
approvable from two screens.

#### Refusal codes on `errors[]`

Matching, at `path: payees/{i}/full_name` unless stated:

| code | meaning |
|---|---|
| `PAYEE_NOT_ON_ATTENDANCE` | nobody on the attendance sheet carries that name |
| `PAYEE_AMBIGUOUS_NAME` | two or more unclaimed attendees do, and the payee gave no phone to tell them apart |
| `PAYEE_DUPLICATE_ATTENDEE` | an earlier row on this sheet already pays that person |
| `PAYEES_EXCEED_ATTENDEES` | more payees than attendees (`path: payees`) |
| `SESSION_ALREADY_PAID` | the activity's attendance is already on another sheet (`path: payees`) |

Payload shape, mirroring the handset's own rules:

| code | meaning |
|---|---|
| `NO_PAYEES` | the sheet has nobody on it (`path: payees`) |
| `PAYEE_NAME_REQUIRED` | a payee row carries no name |
| `PAYEE_PHONE_INVALID` | not an 11-digit Nigerian number |
| `PAYEE_ACCOUNT_INVALID` | not a 10-digit NUBAN |
| `PAYEE_AMOUNT_INVALID` | not a whole number of naira |

A payee is matched on **normalized name + phone digits** first (the same `dedup_key`
the attendance duplicate assist uses), then on a normalized name alone when exactly one
unclaimed attendee carries it. Each attendee backs at most one payee row.

**A `community` the server has not seen yet (§7.9) is refused** for this tool, unlike
the field reports: a payment sheet must be matched against attendance, which cannot
exist for a community the server does not hold. The refusal names the fix.

The account fields are **not required on push** — a worker who does not hold the bank
details still files who was paid, and finance completes them on the web, where every
account number is masked outside the payments role and every view is audited
(W-REP-006).

---

### 7.14 Photographed payment sheets — `POST /api/v1/payment-sheets` (W-REP-014, M-REP-009, FR-M-055)

**Additive, and outside the batch**, exactly as §7.7's attendance photograph is: media
does not travel in `/sync/batch`, and a photographed sheet is *evidence* rather than a
form answer. This is REP-03's third route to a payment sheet, beside finance building
one from a committed session and an officer filing one typed on a handset (§7.13).

The device flow is §7.7's, with one endpoint changed:

```
1. POST /api/v1/media/uploads              {filename, mime, size, kind:"image", sha256?}
                                        → {id, upload_url, bucket_key, expires_in}
2. PUT  <upload_url>                       the bytes, straight to object storage
3. POST /api/v1/media/uploads/{id}/confirm   (once per page)
4. POST /api/v1/payment-sheets
        {source_images: [...], community, activity_title, activity_source?,
         activity_row_id?, project?, activity_location?, activity_start?, activity_end?}
                                        → 201 {id, state:"uploaded", page_count, pages: [...]}
5. POST /api/v1/payment-extracts/{id}/pages        (optional, later — `manage_payments`)
        {source_images: [...]}          → 200  appends pages 4, 5, …
```

#### A payment sheet is a bundle of pages (phase 41)

§7.7's bundle rules apply here verbatim — `source_images` is a list, `source_image`
(singular) is still accepted for shipped handsets, order is the page order, a duplicate
image is refused, and every id is checked before anything is created. The reason is
this route's own evidence: `1.1.9 Dambam WDC Deployment payment Form` is **160 payees
over sixteen continuation sheets** for one activity.

**On this route it was not a cosmetic problem.** Sixteen parks meant sixteen
`PaymentSheet` rows for one disbursement, and a sheet is matched against an attendance
session no other sheet has claimed — so the first page's sheet took the activity's one
session and the other fifteen were held in `awaiting_attendance` for ever. One hundred
and fifty people could not be paid by the route built to pay them. One bundle is now
one sheet, matched once.

- **`IsAuthenticated` only.** No `manage_payments` and **no AI tier**: the person
  holding the paper is the officer who paid people, not finance, and parking evidence
  is not an AI action. Requiring the finance permission would mean the only people who
  could hand in the sheet are the ones who were not there.
- **It grants no read.** `GET /payment-extracts` and the detail route both require
  `manage_payments` or `manage_reports`, so an officer cannot open the sheet they
  handed in — the same rule §7.13 follows for a filed sheet.
- **`community` is required and must already exist**, unlike §7.7's optional one and
  unlike a deferred community (§7.9). A payment sheet is matched against the
  attendance for its activity, and attendance cannot exist for a community the server
  does not hold.
- **`activity_title` is required.** The sheet's own printed header is deliberately not
  trusted, and the anchor (`activity_source` / `activity_row_id`) is what finance
  matches the sheet against.
- **Not idempotent by `client_uuid`** — this is not a sync record. A device that
  retries step 4 parks a second sheet, so treat it as the commit point of its own
  local state machine and record the returned `id` before retrying.

What happens next is the server's business, and either route ends in an ordinary
`PaymentSheet`:

| Instance | Route out of `uploaded` |
|---|---|
| Tier B off | finance types the rows off the photographs (`PATCH /payment-extracts/{id}`) |
| Tier B on | finance starts the model (`POST /payment-extracts/{id}/digitize`), then reviews |

**The commit is locked until every row and every flagged cell has been visited**, and
that lock matters more here than on an attendance sheet: a misread name is a wrong
name, and a misread digit is money in a stranger's account. Two deterministic checks
do the work confidence cannot — the payee count and the **naira total** printed on the
page, the latter being the only thing that catches `4,500` read as `45,000` in a row
that is otherwise perfectly valid.

**Both of those totals are absent on the real form**, and phase 41 is when that stopped
being a technicality: the Dambam bundle prints no payee count and no naira total on any
of its sixteen pages. So the third deterministic check is the **serial numbers**, which
that form does print and which run unbroken across the bundle:

| Evidence | Means | Flag |
|---|---|---|
| page 2 opens at 5 after page 1 closed at 2 | a page of the bundle is missing — those payees will not be paid | `PAGE_SEQUENCE_GAP` |
| page 2 opens at 1 after page 1 closed at 4 | a page was photographed twice — those payees would be paid twice | `PAGE_SEQUENCE_GAP` |
| S/No jumps 3 → 5 inside a page | a row was missed, or a serial misread | `ROW_SEQUENCE_GAP` |
| a page produced no rows at all | the model gave up on that page; it is invisible in the rows, so it is named separately | `PAGE_SEQUENCE_GAP` |

Silent when a form carries no serial column, for the same reason a blank total raises
nothing: flagging the ordinary case teaches the reviewer to dismiss flags.

The form's **Gender** column is read too, and reaches the committed `PaymentRow` —
until phase 41 the contract had no `sex`, so a sheet held for attendance that had not
arrived was discarding the one GESI datum printed on the page.

**The paper route does not bypass §7.13's control.** On commit the payees are matched
against the attendance for the same activity: matched → `draft`, not covered →
`rejected` with the rows named, no attendance yet → **held** as `awaiting_attendance`
and re-checked when the session commits. The committed sheet carries
`source: "paper"`, distinct from `field`, because there is no submission behind it to
mirror a verdict onto and because a reviewer's eye stood between the page and the
record.

### 7.15 Field-captured day plans — `mob13_day_plan`, and the inbox gains `dip_plans: []` (W-MOB13-050, M-MOB13-020, FR-M-017)

The Detailed Implementation Plan's *days* can now be filed from the handset. The
header (round, geo, team code, submit/approve, sign-offs) stays web-authored; a
`mob13_day_plan` record is **one day** against **one header**:

```json
{ "tool_code": "mob13_day_plan", "form_version": 1,
  "payload": { "dip": "<DIPlan id>", "day_date": "2026-10-05", "settlement_name": "Kofar Mata",
               "distance_from_meeting_point": "3 km", "estimated_travel_time": "45 minutes",
               "transport": "walk", "settlement_profile": "", "scattered_households": "yes",
               "scattered_household_heads": [{"head_name": "Malam Sani"}], "high_risk": "no",
               "start_point": "…", "via_midpoint": "…", "end_point": "…", "team_meeting_point": "…",
               "social_event": "", "important_places": [{"type": "market", "details": "Tuesday market"}],
               "households_planned": 30, "vaccine_doses_required": 0, "vials_given": 12, "safety_boxes": 0 } }
```

`project` may be omitted: the server fills it from the plan (the anchor-resolver
pattern of §7.4's tools). It rides the ordinary pipeline — `synced` → review queue →
`approved` — and on approval becomes a `DIPDayPlan` row on the header, which then
appears in `dip_schedule` **once the plan is approved on the web**, shaped like a
planner-authored day plus `"source": "field"` and
`"captured_by": {"id", "name"}` (null on a planner day — **superseded by §7.17**: every day now carries `assigned_to`, and `captured_by` mirrors it). One header carries **a day
per field user per date**, so a `dip_schedule` plan may list several days for one
date; a client that assumes one row per date should group by `captured_by`. Three refusals at push, per record, in `errors[]` with
`code`/`path` like §7.4 — all of them "requeue-after-a-pull" cases rather than a bad
capture, except the last which needs the worker:

| `errors[].code` | meaning |
|---|---|
| `DIP_NOT_FOUND` | the header is gone (deleted on the web) or outside the capturer's scope (`error_code: FORBIDDEN` on the record) |
| `DIP_DAY_DATE_TAKEN` | **this capturer** already filed a day on `day_date` for this plan (`path: day_date`). Only their own: under one header every field user has their own day plans, so a date carries one day per person plus the planner's; a correction is a supersede (§7.6), not a second record |
| `HEADS_WITHOUT_SCATTERED` | `scattered_household_heads` listed while `scattered_households` is not `yes` — the render hides the list; a client that did not clear it is refused |

**`dip_plans`** is the pick list, a new top-level inbox key composed, scoped and
co-cursored exactly like `dip_schedule` (same page size, same shared `next_cursor`).
Each item:

```json
{ "kind": "dip_plan", "id": "…", "project": "…", "round_type": "ipd", "year": 2026,
  "team_code": "T-04", "settlement_head": "…", "status": "draft|submitted|approved",
  "state": "Kano", "lga": "Gwale", "ward": "Kabuga", "day_count": 2, "updated_at": "…" }
```

It carries **every status** and **no content** — no days, places or map. That is the
whole point and the whole safety argument: a team files its days *before* the
supervisor can approve the plan (a plan with no days cannot be approved), so the header
has to be visible unapproved; and what "unapproved plans never leave the web" protected
was the plan's content, none of which is here. `dip_schedule` is unchanged and still
approved-only. Geo comes as **names**, for display: scope was applied server-side and the
device never filters a header by geo. A header deleted on the web never arrives as a
tombstone (nor does a `dip_schedule` plan); a day filed against it is refused at push
with `DIP_NOT_FOUND`, which is the signal.

Why a new key and not unapproved items in `dip_schedule`: §7.11's argument, verbatim.
Every shipped handset flattens `dip_schedule` into My Schedule with no status check,
because the contract promised only approved plans ride it. A key a client does not know,
it ignores. A client that reads `dip_plans` must count it when deciding a page is empty.

### 7.17 Every `dip_schedule` day names its owner — `assigned_to` (W-MOB13-070)

Every day now belongs to one field user. A web-authored day carries the user the
planner assigned it to; a field-captured day carries its filer. Each day in
`dip_schedule[].days[]` therefore has

```json
"assigned_to": {"id": "<user id>", "name": "Amina Yusuf"},
"captured_by": {"id": "<user id>", "name": "Amina Yusuf"}
```

`captured_by` is the **same person** and is kept as an alias: §7.15 introduced it as
"null on a planner day", and handset builds ≤ 1.1.0+113 filter My Schedule on it —
a planner day that still said `null` there would show on every handset in the team.
New clients read `assigned_to` and may treat `captured_by` as deprecated. Both are
null only on a web day saved before this rule; the plan it belongs to cannot be
submitted until the planner assigns it, so an *approved* plan reaching a handset
carries an owner on every day except those approved before 2026-09-19.

A client that shows "my schedule" should show the days whose `assigned_to.id` is the
session user's, and may show an ownerless day to everyone (it is the team's).

### 7.16 Day outcome — `mob13_day_outcome` row delta; `dip_schedule` days gain `outcome` (W-MOB13-060, M-MOB13-030, FR-M-018)

"Was this day achieved?" is recorded by the team after the day and travels as a **row
delta**, the §7.2 shape reused whole: a system-mode tool (never rendered), applied inside
the batch and **auto-approved**, refused with the current row when the version is stale.

```json
{ "tool_code": "mob13_day_outcome", "form_version": 1,
  "payload": { "dip_day": "<DIPDayPlan id>", "outcome_version": 1,
               "status": "achieved | partially_achieved | not_achieved",
               "reason_code": "insecurity", "comment": "Two streets skipped." } }
```

`project` may be omitted — it is filled from the plan. `reason_code` is required unless
`status` is `achieved` and is checked live against the `day_outcome_reasons` option list
(codes are placeholders until eHA confirms; editable in Reference Data). A stale
`outcome_version` answers exactly as §7.2 does — `errors[0].error_code ==
"STALE_ROW_VERSION"` and `errors[0].current_row` holding the day's outcome object below —
so a client's tracker-row handling applies verbatim. Other refusals ride `errors[].code`
with a `path`, like §7.4's:

| entry | meaning |
|---|---|
| `error_code: STALE_ROW_VERSION` + `current_row` | somebody recorded the day first; adopt `current_row`, re-apply on `current_row.outcome_version` |
| `error_code: NOT_FOUND` / `FORBIDDEN` | the day is gone, or its plan is outside the capturer's scope |
| `code: DIP_NOT_APPROVED` (`path: dip_day`) | the plan is not approved — an outcome is recorded against a signed-off plan |
| `code: DAY_NOT_REACHED` (`path: dip_day`) | the day's date is still ahead **in the instance's local date** (Africa/Lagos); a device clock a day ahead is the only skew that bites |
| `code: REASON_REQUIRED` (`path: reason_code`) | not achieved without a reason |
| `code: UNKNOWN_OPTION_CODE` (`path: reason_code`) | the reason is not on the list — pull reference data and re-push |

Every `dip_schedule` day now carries the recorded outcome and a derived status; a
client that predates this ignores both:

```json
{ "outcome": { "status": "partially_achieved", "reason_code": "insecurity", "comment": "…",
               "by": {"id": "…", "name": "Amina Yusuf"}, "at": "2026-10-05T17:40:00+01:00",
               "outcome_version": 2 },
  "implementation_status": "partially_achieved | not_achieved | achieved | not_reported | upcoming" }
```

`outcome.status` is `""` and `outcome_version` is `1` until somebody records one.
`implementation_status` folds the date in — `not_reported` once the date has passed with
nothing recorded, `upcoming` before — and is what every surface shows, so the handset and
the planner cannot disagree. A web correction (`PATCH /api/v1/dip/{id}/days/{day_id}/outcome`)
bumps the plan's `updated_at`, so the handset hears about it on its next pull.

### 7.18 Activity pictures — `POST /api/v1/activity-photos` (phase 49)

**Additive, and outside the batch**, as §7.7 and §7.14 are. A field officer's pictures
of the activity itself — the meeting, the venue, the crowd — are illustration for the
Activity Report (`rep05_activity`), not a form answer, so they never ride in a push
record and the form document is unchanged.

```
1. POST /api/v1/media/uploads              {filename, mime, size, kind:"image"}
2. PUT  <upload_url>
3. POST /api/v1/media/uploads/{id}/confirm   (once per picture)
4. POST /api/v1/activity-photos
        {media_ids: [...], captions?: [...], report_client_uuid, community,
         project?, activity_title?, activity_source?, activity_row_id?,
         position_offset?, taken_at?}
                                        → 201 {created, submission_id}
```

- **`report_client_uuid` names the report** — the `client_uuid` of the `rep05_activity`
  push record the pictures belong to. It is resolved against the *caller's own*
  submissions (a client_uuid is unique per device, not per instance). The device drains
  pictures **after** the batch, so the record normally exists; a picture that arrives
  first keeps the client_uuid and is linked when the report is next read.
- **Idempotent.** Re-sending a picture already linked to the same record creates
  nothing (`created: 0`), so a retry after a lost response is safe.
- **Same rules as a photographed sheet:** `IsAuthenticated` plus the community in the
  caller's scope (`FORBIDDEN` otherwise); the anchor is checked by the same resolver as
  §7.7 (a plan row from another community is `NOT_FOUND`); every id must be an uploaded
  image; at most 20 pictures per call.
- **No read is granted.** Pictures print in the report's "Activity pictures" section in
  the Word and PDF exports once the report is approved, and the web shows them in the
  activity's gallery. A corrected report (§7.6) re-sends its pictures under its new
  record; the export prints the newest version's set.

### 7.19 Settlements on their own paged stream; community lists page (M-SYS-011, M-DATA-002)

**Why.** Phase 61 loaded the eHA master list of settlements (~300k rows) into the geo
seed. §3.2 sent every settlement in the caller's scope inside one snapshot, and a
worker with no geo assignment is instance-wide by design — so a handset's first
reference pull asked for 78 MB that took the server 264 s to build. Every reference
row also carried `referenced_count`, an admin-screen figure costing several COUNT
queries per row. No proxy lets that request finish; field phones stopped at the
first-run sync gate.

**Additive, and every v1 client keeps working.**

1. **Settlements are bounded by the caller's projects.** Whichever way they travel,
   the settlements a handset receives are its access scope ∩ the states its assigned
   projects cover (§7.8). With no assignment (or no project with states) the access
   scope alone applies, as before. A Kano project: 33,880 settlements, not 296,915.
2. **Reference rows no longer carry `referenced_count`.** It was never in §3.2's item
   shape and no client read it. Every other field keeps its name and type.
3. **`GET /sync/reference?settlements=paged`** leaves settlements out of `items`,
   `tombstones` and the high-water mark — so a settlement edit no longer makes such a
   handset re-download the rest of the reference data. Without the parameter the
   stream is §3.2 exactly (bounded as in 1).
4. **`GET /sync/settlements?cursor=<opaque>&limit=<n>`** — the settlements, keyset-paged:

   ```json
   { "items":      [ { "kind": "settlement", "id": "…", "code": "…", "name_en": "…", "name_ha": "…",
                       "active": true, "sort_order": 0, "is_system": false, "ward": "<ward id>" } ],
     "tombstones": [ { "kind": "settlement", "id": "…" } ],
     "next_cursor": "…",
     "complete": true,
     "reset": false }
   ```

   - A true delta, unlike §3.2's snapshot: rows changed after the cursor, ordered by
     `(updated_at, id)`. **Call again with `next_cursor` until `complete` is true.**
     `limit` defaults to 2000 and is capped at 5000 (~250 bytes a row).
   - **`reset: true`** — this page starts the stream over: on the first pull (no
     cursor), on a malformed cursor, and whenever the caller's scope (geo assignments
     or project states) differs from the one the cursor was issued under. The device
     replaces its server-delivered settlements rather than merging; settlements added
     in the field are kept. A re-assigned worker therefore receives the new state's
     settlements, which a keyset cursor alone would step over.
   - **Tombstones**: a retired settlement (`active=false`) in its keyset position, and
     a hard-deleted one (§3.2's `ReferenceDeletion`) once, tracked by its own
     high-water inside the cursor.
   - A server older than this section answers 404; such a server sent settlements
     inline on `/sync/reference`, so the device has nothing more to do.
5. **`GET /api/v1/projects/{id}/communities?limit=<n>&after=<community id>`** —
   optional keyset paging, in id order (UUIDv7, i.e. creation order), capped at 1000.
   **The body stays a bare list**, so the end is a page shorter than `limit`. Without
   `limit` the response is unchanged (the web reads it unpaged). An `after` that is
   not a community id is `VALIDATION_ERROR`; a non-numeric `limit` means "unpaged".
   An older server ignores both parameters and returns the whole list; a device that
   sees a page with nothing new stops there.
