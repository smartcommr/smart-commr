# integration — public API + DHIS2 Middleware seam

**Status: built (phase 24).** The platform half of the DHIS2 seam. The middleware
itself is a separate FastAPI repo; its build contract is
[`docs/integration-contract-v1.md`](../../docs/integration-contract-v1.md).

## What it owns

- **Scoped machine tokens.** Long-lived, revocable credentials (distinct from the
  SPA's short-lived JWT, W-SYS-001) presented as `Authorization: Token commr_…`.
  A token carries **scopes** (`submissions:read`, `facts:read`, `aggregates:read`,
  `forms:replicate`) and speaks for a **principal** — an ordinary user account.
  Both must agree: the scope check runs first, then `identity.authorize()` against
  the principal, then `scope_queryset` narrows by geography. A scope only ever
  subtracts; it never grants a permission the principal lacks (W-SYS-002), and a
  token whose scopes would exceed its principal is refused at issue time.
- **The read-only public surface** (`/api/v1/public/*`): approved submissions with
  checkpoint cursors, approved report facts at their stamped version, and campaign
  aggregates shaped for `dataValueSets`. Approved-only is delegated, not repeated:
  each read goes through the owning module's approved-only service method, where
  the filter sits next to the state machine that defines the word (§7.5).
- **Outbound webhooks.** `submission.approved`, `report.approved`, `tally.approved`,
  HMAC-SHA256 signed, delivered by Celery with exponential backoff and a visible
  delivery log. A dead endpoint can never delay or roll back an approval.
- **Form-definition replication** (`POST /api/v1/public/form-definitions`) — the one
  inbound path, and the single exception to the one-way invariant (I-ADR-002). It
  calls `FormsEngineService` and nothing else, so versioning rules stay in one place
  and the path is structurally incapable of carrying reporting values.

## Layering & boundaries

- **Topmost layer.** It imports lower modules' *services*, never their models
  (W-BE-001), and **nothing imports it** — two import-linter contracts say so.
- Approval events arrive through `common/events.py`, an in-process bus: the
  approving service publishes a string and a dict; subscribers are registered in
  `IntegrationConfig.ready()`. That is what lets `workflow` / `reporting` /
  `monitoring` trigger webhooks without knowing webhooks exist.
- All business logic is in `services.py`; endpoints are thin; token issue, rotation,
  revocation, **use**, and every delivery attempt are audited (W-SYS-041).

## Why `Token`, not `Bearer`

`Bearer` is the SPA's JWT scheme. A JWT authenticator that sees an opaque machine
secret raises before any second authenticator is consulted, so the machine scheme
has to be distinct. The public views are wired with `IntegrationTokenAuthentication`
**only**, which makes "this endpoint is for machines" a fact about the endpoint
rather than a convention (P-QA-6: the middleware enjoys no privileged path).

## Reserved for the middleware repo

Element mapping, org-unit crosswalks, DHIS2 metadata sync, publish and
reconciliation (I-ADR-008) all live on the other side of the seam. This module
normalizes periods and emits stable geo codes; it does not know what a DHIS2 data
element is, and adding that knowledge here would put the crosswalk in two places.

## The CoMM-R indicator push (phase 58)

eHA's indicator framework reaches DHIS2 as the `indicators.snapshot` webhook event:
the same signed, logged, retried delivery as every other event, but raised by the
integration module itself, not published on `common.events`:

- **daily** by beat (`integration.tasks.push_indicator_snapshot`, `INDICATOR_PUSH_HOUR`);
- **on demand** from Settings → Integrations → *Indicators* (`IndicatorPushService.push_now`)
  or per webhook (`send_now`).

The numbers come from `reporting.IndicatorService`. Each owning module reports its own
approved facts, and the catalogue in `reporting/indicators.py` routes them onto
`CMR-IND-NN` codes. This module only delivers. `GET /api/v1/public/aggregates/indicators`
returns the same document for backfill. The bundled middleware container is wired by
`python manage.py bootstrap_middleware`. Payload and mapping guide:
[`docs/dhis2-indicator-push.md`](../../docs/dhis2-indicator-push.md).

Phase 60 gave the middleware its own reads:
- `GET /api/v1/public/indicators/metadata`: catalogue, category codes, option lists,
  org-unit codes and projects, fingerprinted (`IndicatorService.metadata`);
- filters on the pull: `indicator`, `project`, `state_code` and `lga_code`, giving
  `complete: false`.

Phase 61 moved the catalogue to version 2, following eHA's revised sheet (campaign
indicators 21–25), and published values per settlement. Settlement codes come from
eHA's Master List of Settlements, which `seed_geo` now loads.

The hand-off document for the middleware developer is
[`docs/dhis2-middleware-developer-guide.md`](../../docs/dhis2-middleware-developer-guide.md).
