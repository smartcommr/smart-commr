# Phase 24 — Integration seam (platform side)

## Status: ☑ complete

## Goal
The platform half of the DHIS2 seam, at the `integration` stub's ADR-fixed shape: scoped API tokens through the ordinary reverse proxy (the middleware authenticates like any external consumer — no privileged path), a read-only public API over approved data, signed outbound webhooks, and the narrow form-definition replication receive path. The middleware itself is a separate FastAPI repo; its build contract is the OpenAPI slice this phase freezes.

## Requirement IDs
SAD §4.2, §5.4, §6.5–6.6, I-ADR-002; integration README shape; ADD-REP §6 ("DHIS2 aggregate mapping should target approved tally aggregates first").

## Depends on
Phase 19 (facts exist to read); token/webhook halves can start any time after 16. Parallel with phase 23.

## Tasks
- [x] `IntegrationToken` model: hashed secret, named scopes (`submissions:read`, `facts:read`, `aggregates:read`, `forms:replicate`), active, last_used; DRF authentication class that **composes with `identity.authorize`/`scope_queryset` and never exceeds the principal** — scopes narrow, never widen
- [x] Permission `MANAGE_INTEGRATIONS` + grant migration; settings UI for token issue/rotate/revoke (secret shown once); token use audited
- [x] Read-only public surface under `/api/v1/public/`:
  - approved submissions fetch with checkpoint cursors (updated-since + stable ordering — the middleware Fetch Connector's diet; approved-only **by construction**, SAD §7.5: nothing unapproved can be published nationally)
  - approved report facts documents (versioned)
  - campaign aggregates shaped dataValueSets-friendly (period-normalized, org-unit-coded from the geo hierarchy) — the approved tally aggregates DHIS2 targets first
- [x] **Outbound webhooks**: `Webhook` (url, secret, event subscriptions, active) + `WebhookDelivery` (payload hash, attempts, status, response); HMAC-signed; event registry — `submission.approved`, `report.approved`, `tally.approved`; Celery delivery with exponential-backoff retries and a visible delivery log
- [x] **Form-definition replication receive** (SAD §5.4): `POST /api/v1/public/form-definitions` under a `forms:replicate`-scoped token → enters `forms_engine`'s ordinary publication workflow (new version, never mutates published) — versioning rules stay in exactly one place; the path is **structurally incapable of carrying reporting values** (one-way invariant, I-ADR-002)
- [x] Import-linter: `integration` as the topmost layer; no other module imports it
- [x] Freeze and export the versioned OpenAPI slice of `/api/v1/public/*` (+ webhook event schemas) as `docs/integration-contract-v1.md` — the middleware team's build contract (SAD: "the single most important interface in the programme")
- [x] `make openapi` regenerated

## Acceptance
- [x] pytest: token scopes enforced at the service layer; a `facts:read` token cannot fetch submissions; revoked/inactive tokens rejected; every use audited
- [x] pytest: **no public path can return unapproved data** — explicit tests per endpoint including operational-pool records
- [x] pytest: checkpoint cursor fetch is stable and re-fetchable (fetching twice yields no gaps/duplicates — the middleware dedups on submission ID, we guarantee stable IDs and ordering)
- [x] pytest: replication publishes a new schema version and cannot touch any reporting-data table; malformed definitions rejected with reasons
- [x] pytest: webhook deliveries signed (HMAC verifiable), retried with backoff, logged; failing endpoint never blocks approval flows
- [x] Manual: issue a token, walk the fetch → facts → aggregates surface with curl as "the middleware" — done against a live dev server: anonymous 401, `Bearer` refused, `Token` served, cursor page re-fetched identically, a narrow token 403'd on both `submissions:read` and `forms:replicate` naming the missing scope

## Notes / decisions log
- PII exposure through `/api/v1/public/` follows the donor-token precedent: fields the scope cannot request are structurally absent from serializers, not blanked client-side.
- dataValueSets *shaping* here means DHIS2-friendly (period ISO-normalization, stable codes); actual element mapping/crosswalks belong to the middleware's mapping catalogue (I-ADR-008), not this repo.
- **`common/events.py` — a new in-process event bus.** The webhook events are triggered by `workflow`, `reporting` and `monitoring` approvals, but `integration` is the *topmost* layer and none of them may import it. Rather than invert the layering, the approving service publishes a name and a dict; `IntegrationConfig.ready()` subscribes. `publish()` never raises, so a broken subscriber cannot roll back an approval. Same registry idiom as `workflow.register_materializer`; it lives in `common/` because both sides need it.
- **Scheme is `Authorization: Token`, not `Bearer`.** `Bearer` belongs to the SPA's JWT, and `JWTAuthentication` raises on an opaque secret before a second authenticator is consulted. The public views are wired with `IntegrationTokenAuthentication` **only** — a browser session cannot reach the machine surface at all, which makes P-QA-6 ("no privileged path", and no accidental *human* path either) a property of the endpoint.
- **Scope → permission map** (`services.SCOPE_PERMISSIONS`): `submissions:read` → `review_submissions`; `facts:read` → `manage_reports` *or* `approve_reports`; `aggregates:read` → `view_dashboards`; `forms:replicate` → `manage_forms`. Three gates run per call — scope, principal permission, principal geo scope — and a token requested with a scope its principal cannot back is refused **at issue time** rather than 403-ing forever.
- **Token use is audited on every call**, a deliberate exception to "reads are not audited, the log would drown" (the `VIEW`-verb precedent from REP-03). Machine traffic is low-volume and unattended; this log is the only record of what a partner system pulled.
- **Aggregates are deliberately not cursored.** An aggregate is a recomputation over a window, not an append-only stream: a late-approved tally changes a total a cursor would already have walked past. Consumers re-fetch the window, which is also how a `dataValueSets` upsert behaves.
- **Approved-only is delegated, never re-implemented here.** Each public read calls a lower module's approved-only method (`WorkflowService.approved_delta`, `ReportService.approved_facts_delta`, `CampaignAggregateService.approved_aggregates`), so the filter lives next to the state machine that owns the word (§7.5) and no future integration surface can forget it.
- **Approved facts serve the *stamped* version, not the newest.** A report regenerated after sign-off keeps publishing what the approver read (W-REP-002) — tested.
- **Retry ledger is the delivery row, not Celery.** `deliver_webhook` re-queues itself with the next backoff after recording the attempt, so a re-queue survives a worker restart and an operator sees exactly where a chain stands (5 attempts: 30 s, 2 min, 5 min, 15 min).
- **`DIPService.day_org_units` added** as a second narrow read seam beside `day_context`: the DHIS2 side needs geo *codes*, the human surfaces need names, and changing `day_context` would have churned every campaign screen. `PeriodType` lives in `monitoring.enums` (the module that owns the tally rows), so `integration` reads it downward like everything else.
- **Found by a test**: `secrets.token_urlsafe` can contain `_`, so the credential parser splits with `maxsplit=2`. Worth remembering if the token format is ever changed.
- **Open for eHA / the middleware team**: the org-unit codes published here are the platform's own geo codes (`refdata` `code` column). The crosswalk to DHIS2 org-unit UIDs is the middleware's mapping catalogue (I-ADR-008) — but it needs a *seeded, agreed* code set on our side to crosswalk against. Confirm the Nigeria geo seed's codes are the ones eHA wants to key mappings on before the middleware's catalogue is populated.
