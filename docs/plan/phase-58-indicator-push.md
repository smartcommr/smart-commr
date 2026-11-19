# Phase 58 — CoMM-R indicators to DHIS2: the daily push to the bundled middleware

## Status: ☑ done (platform side); the middleware image itself is a separate repo, and a live DHIS2 round trip is an operator step (deployment §11.2)

## Goal
Push eHA's *CoMM-R Indicator Framework* (25 indicators across Mobilization, Monitoring and Reporting, disaggregated by State / LGA / project and, where defined, by sex or category) to DHIS2 **daily**, as JSON, through the integration settings. Asked 2026-10-26. Decisions taken with Salim:
- **destination:** the DHIS2 middleware, keeping I-ADR-002/008: the platform sends CoMM-R codes and the middleware maps them to UIDs and publishes;
- **period:** monthly (`yyyyMM`), re-sending the current and previous month each day;
- **project:** a DHIS2 attributeOptionCombo, mapped by the middleware;
- **manual push:** a "Push indicators now" button on the Integrations page;
- **bundled middleware:** the middleware ships as its own Docker image that this repo's compose starts;
- **documentation:** a document covering the data format with an example, and how the push reaches the middleware.

## Requirement IDs
W-REP-007 (aggregates feeding DHIS2 mapping), W-SYS-002 (permission at the service layer), W-BE-001 (module boundaries), arch §7.5 (approved-only), P-QA-6 (no privileged path), I-ADR-002 (one-way), I-ADR-008 (mapping lives in the middleware), P-ADR-009 (open source).

## Depends on
24 (integration seam), 53 (project-scoped RBAC), 56–57 (beat scheduling precedent).

## Tasks
- [x] Catalogue `reporting/indicators.py`: `CMR-IND-NN` codes following eHA's numbering (24/25 unused), source tool, categories, `sum`/`distinct` aggregation, `available`/`partial`/`gap` status, `CATALOGUE_VERSION`
- [x] Approved facts per owning module, in its own vocabulary (enums `CommunityFact`, `mobilization.IndicatorFact`, `monitoring.IndicatorFact`, `ReportingFact`): `CommunityService.approved_indicator_facts`, `MobilizationIndicatorService.approved_facts`, `MonitoringIndicatorService.approved_facts`, `IndicatorService._own_facts`. FINAL plans only; approved reports; finalized payees
- [x] Composer `reporting.IndicatorService.snapshot`: facts → indicator codes, monthly buckets, per-community `distinct`, roll-up to (LGA code, project); `complete: true` semantics; `approved_snapshot` gated by `view_dashboards` and cut to the caller's projects and geo (`CommunityService.visible_ids`)
- [x] Delivery: `WebhookEvent.INDICATORS_SNAPSHOT` (scheduled, not bus-subscribed); `IndicatorPushService.run_scheduled / push_now / send_now / overview`; audited as `integration.IndicatorSnapshot`; computed once per push and skipped when nothing subscribes
- [x] Beat: `integration-indicator-push` crontab at `INDICATOR_PUSH_HOUR` (default 2). `CELERY_TIMEZONE` default fixed `UTC` → `Africa/Lagos` to match `TIME_ZONE`
- [x] Pull: `GET /api/v1/public/aggregates/indicators?period_from&period_to` (`aggregates:read`, ≤ 12 months)
- [x] Admin endpoints: `GET /integration/indicators`, `POST /integration/indicators/push`, `POST /integration/webhooks/<id>/send-indicators`
- [x] Web: Integrations → **Indicators** tab (Push indicators now, sends-to / last / next push, catalogue with gaps flagged); *Send indicators* on subscribed webhook rows; `make openapi`
- [x] Bundled middleware: `dhis2-middleware` and `dhis2-middleware-db` under `--profile dhis2` in prod and dev compose (alias `dhis2-middleware.commr.internal`, own DB, own `envs/.env.middleware`); `envs/.env.middleware.example`; `bootstrap_middleware` command (idempotent webhook + token, pre-shared secret); `scripts/backup.sh` dumps the middleware DB
- [x] Docs: `docs/dhis2-indicator-push.md` (flow, triggers, signature, payload reference, worked example, semantics, catalogue, mapping guide, pull API, deployment); contract §1.1/§4a/§6/§8; `docs/deployment.md` §11; integration README
- [x] Tests: per-module fact tests (projects, mobilization, monitoring), `reporting/tests/test_indicators.py`, `integration/tests/test_indicator_push.py`, `integration/tests/test_bootstrap_middleware.py`, `IndicatorsPanel.test.tsx`

## Acceptance
- [x] A DRAFT plan, an in-review report, a draft payment sheet and an excluded payee are absent from the snapshot; their approved/final twins are present
- [x] Values roll up per LGA, project, month and category; a "communities with …" indicator counts a community once
- [x] The daily job sends one signed delivery per subscribed webhook from a single computation, and computes nothing when no webhook subscribes
- [x] The manual push is `manage_integrations`-only, audited, and reports what it queued
- [x] A token pull is scope-gated, period-validated, capped at 12 months, and cut to the principal's projects
- [x] `make test`, `make lint`, `make lint-imports`, `make fe-test`
- [ ] With the real middleware image: `--profile dhis2 up`, `bootstrap_middleware`, Push now → `delivered`, DHIS2 import summary clean (deployment §11.2)

## Notes / decisions log
- **The platform still never talks to DHIS2.** "Push to DHIS2" is delivered as a push *to the middleware*, so I-ADR-002/008 stand unchanged and no ADR was needed. DHIS2 credentials exist only in `envs/.env.middleware`.
- **No new transport.** The snapshot is a webhook event, so signing, the delivery log, retries and manual retry were already built and already tested. The one stretch: this event's `data` carries aggregate values, where other notifications carry only ids. That is acceptable because there are no records and no personal data in it; contract §6 records the exception.
- **Complete-per-period, not deltas.** A rejected or un-finalized record has to *leave* DHIS2 again. A snapshot that is the whole truth for its months lets the middleware zero what disappeared; a delta stream could not.
- **Rates go as numerator + denominator** (indicator 06). DHIS2 computes the %, so State roll-ups stay correct.
- **Bucketing dates are the work's date where one exists** (`completed_date`, `visit_date`, `activity_start`, `date_of_engagement`). Plans have no finalized-at stamp, so MOB-08 uses its last save. Revisit if eHA wants a finalization timestamp.
- **Records with no community are skipped.** There is no org unit to put them on; for example, a web attendance session typed without one.
- **Distinct counts are per (community, month, category)**; "needs identified" keeps a community's largest prioritization in the month.
- **Gaps → phase 59**: #12 food sources is not captured, #16 has no sex split, #17 has no method split. #14's sheet definition (a committee ratio) contradicts its name; the name is what is computed. This needs eHA confirmation.
- **The pull is scoped like every read.** A middleware principal with a geo or project restriction gets a partial snapshot; deployment §11.4 says to issue the token for an unrestricted administrator.
