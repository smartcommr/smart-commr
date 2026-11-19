# CLAUDE.md — SMART CoMM-R Platform

> Loaded automatically every time Claude Code opens this project.

## What this is

Django 5 modular monolith + React 18/TypeScript SPA digitizing eHealth Africa's CoMM-R framework (Mobilization component first; Monitoring & Reporting extend later). Single-tenant, self-hostable, Apache-2.0.

**Read these before building anything:**

1. `docs/plan/00-overview.md` — the phased build plan and **execution protocol**. Always start here.
2. `docs/srd/srd_web.md` — the requirements source of truth, v1.1 (IDs `W-SYS-…`, `W-MOBnn-…`, `W-MON-…`, `W-BE-…`, `W-UI-…`, `W-NFR-…`).
3. `docs/srd/srd_addendum_reporting.md` — Reporting component addendum (v1.2): `W-REP-…`, `M-REP-…`, `FR-W-07x`, `FR-M-05x`.
4. `docs/srd/architecture.md` — governing ADRs (`P-ADR-…`, `I-ADR-…`) and quality scenarios (`P-QA-…`, `I-QA-…`). Decisions there are settled; don't re-litigate.
5. `docs/srd/srd_mobile.md` — the Flutter app's SRD (v1.1); its §5 sync contract is served by this backend. The form **rendering contract** the app renders from is `docs/rendering-contract-v1.md` (+ golden corpus at `modules/forms_engine/tests/golden/rendering/`).
6. `docs/srd/frd_web.md` / `docs/srd/frd_mobile.md` — functional flows (`FR-W-…`, `FR-M-…`) with acceptance postconditions.

## Execution protocol (build sessions)

1. Open `docs/plan/00-overview.md`, find the first phase not marked ☑, read its phase file **and the SRD sections its Requirement IDs cite**.
2. Implement tasks in order, ticking `- [ ]` checkboxes as commits land. Cite requirement IDs in commit messages, e.g. `feat(refdata): option-list CRUD (W-SYS-013)`.
3. A phase is done only when every Acceptance checkbox is ticked and `make test`, `make lint`, `make lint-imports` pass — flip its Status in the phase file **and** the overview table in the same commit.
4. Discovered work goes in the phase's *Notes / decisions log* or as a checkbox in a later phase file — never done silently.

## Architecture rules

### Services pattern (REQUIRED)

All business logic lives in `services.py`. Views/endpoints are thin.

```
Request → Serializer (validate) → Service (logic + permission check) → APIResponse (format)
```

```python
@staticmethod
def do_something(data: dict) -> dict:
    # {"success": True,  "message": "...", "data": {...}}
    # {"success": False, "message": "...", "error_code": "NOT_FOUND"}
```

Endpoints call `APIResponse.from_service(result)`; on invalid serializers return `APIResponse.validation_error(serializer.errors)`. Never return `Response(...)` directly.

Services must: accept plain dicts (no `request` objects); return plain dicts (no `Response`); **check permissions via `identity.services.authorize()` — at the service layer, never only in views (W-SYS-002)**; be testable without HTTP; use `logger.exception()` on unexpected errors, never `print()`.

### Module structure

Every Django app lives in `modules/<app_name>/` with the layout you can see in any existing module (endpoints/api/{endpoints,urls}.py, serializers.py, services.py, models.py, enums.py, tasks.py, admin.py, apps.py, urls.py, tests/, migrations/, management/commands/).

Current modules (import-linter layers, low → high):

```
audit                                  ← importable by everything
identity                               ← authorize() consumed by every module (arch §6.2)
refdata | media_svc
ai_gateway                             ← optional AI tier; callers call DOWN into it
organization | projects
forms_engine                           ← versioned form schemas + validation
workflow                               ← consumes forms_engine to validate submissions
mobilization
monitoring                             ← living trackers (MON-01/05); consumes mobilization for MOB-08 prefill
syncapi | reporting
integration | notifications           ← topmost: nothing imports them; both subscribe to common/events
```

> `identity` is its own layer above `audit` so every higher module's `services.py`
> can call `authorize()`. `identity` therefore never imports `refdata` — geo-scope
> assignments hold soft UUID references to geo, not FKs.
>
> `ai_gateway` sits low for the same reason and it is the whole design of the
> optional AI tier: `reporting` and `monitoring` call **down** into it, so the gateway
> cannot import them, cannot learn what a report or an attendance sheet is, and cannot
> write a draft or a transcription anywhere — it records the output on a job and the
> caller collects it. It sits just above `media_svc` because a Tier-B vision job must
> read the photograph it was pointed at. Nothing but the gateway may import
> `ai_gateway.client`, `.prompts`, `.vision` or `.tables` (SAD §5.5). `AI_TIER=none` is
> the default and a supported configuration: the AI affordances vanish, nothing else
> changes, and the whole test suite runs that way.
>
> `integration` is the mirror image: the **topmost** layer, the outward machine seam
> (`/api/v1/public/*`, scoped tokens, webhooks — SAD §4.2). It composes lower modules'
> services and **nothing may import it**. Approval events reach it through
> `common/events.py`, an in-process bus: `workflow`/`reporting`/`monitoring` publish a
> name and a dict, `IntegrationConfig.ready()` subscribes, and `publish()` swallows
> subscriber failures so a dead webhook endpoint can never roll back an approval.
>
> `notifications` (phases 56–57) shares the top layer for the same reason: its
> subscribers only `transaction.on_commit` a Celery fan-out, it asks the owning
> module who may see a record (`identity.users_who_can`, `WorkflowService.in_review_scope`),
> and the web bell **polls** (`/notifications/unread-count`, Redis-cached) — production
> runs sync Gunicorn workers, so no held connections. Email leaves through the bundled
> send-only `mail` service (Postfix + DKIM); dev sends to Mailpit at :8025. Operator
> steps for deliverability: `docs/deployment.md` §10.

### Import convention

Always the **short app label** — `from refdata.models import State`, never `from modules.refdata.models import State`. `config/settings/base.py` injects `modules/` onto `sys.path` for exactly this; using `modules.<app>.` creates a duplicate `sys.modules` entry that silently breaks ContentType lookups, FK resolution, and migrations.

### Module boundaries (W-BE-001)

`services.py` (and `enums.py`) are a module's public interface. **Never import another module's `models`.** `make lint-imports` enforces this (import-linter contracts in `pyproject.toml`) and must pass before any phase completes.

### Shared utilities (common/)

| File | Purpose |
|------|---------|
| `common/mixins.py` | `ModelMixin` — **UUIDv7** pk (W-BE-002), `created_at`, `updated_at`, `created_by` |
| `common/exceptions.py` | `APIResponse` — standardized envelope + `from_service()` |
| `common/validators.py` | `validate_phone_number`, `validate_ng_phone_number` (NG 11-digit per SRD) |
| `common/pagination.py` | `StandardPagination` — default for all list endpoints |
| `common/events.py` | `publish`/`subscribe` — the one way a lower module tells a higher one something happened (approval → webhooks) without importing it |
| `common/db.py` | `assert_constraints()` — forces Django's **deferred** FK checks to fire inside your savepoint, so `except IntegrityError:` actually catches a bad reference instead of it surfacing at COMMIT |

All models inherit `ModelMixin`. Enums live in `enums.py` as `TextChoices` — never inline string constants.

### Data modeling rule (SRD §5.2)

Hybrid model: identity/anchor/query fields (community FK, status, dates) are relational columns; variable grid/form content is JSONB validated against a versioned schema in `forms_engine`. Grid-style plan rows are schema-validated JSONB — migration-free when eHA adjusts columns.

### Review-gate rule (architecture §7.5)

Official dashboards, exports, and prefill queries compute from **approved** records only. Unreviewed data stays in a clearly separated operational pool. Never leak unapproved data into aggregates.

### Registering a new app

1. Add short label to `MODULES` in `config/settings/base.py`
2. Route it in `API_URLS` in `config/urls.py` (per SRD §5.3 route table)
3. Add to `TASK_PACKAGES` in `config/celery.py` if it has Celery tasks
4. Add it to the import-linter layers in `pyproject.toml`
5. `python manage.py makemigrations <app_label>`

> `frontend` is registered separately via `FRONTEND_APPS` — do not add it to `MODULES`.

## Response format (API contract)

```json
{ "status": true,  "message": "Human readable", "data": { } }
{ "status": false, "message": "What went wrong", "data": null, "error_code": "MACHINE_READABLE" }
```

Standard codes: `NOT_FOUND`, `UNAUTHORIZED`, `FORBIDDEN`, `VALIDATION_ERROR`, `RATE_LIMIT_EXCEEDED`, `INTERNAL_ERROR`, `SERVICE_UNAVAILABLE`.

## Production edge

`docker-compose.prod.yml` fronts the stack with **Caddy** (SAD's documented default):
automatic TLS and renewal from `DOMAIN` + `ACME_EMAIL`, no Docker socket, no
post-issuance config edit. Django serves the SPA and — through WhiteNoise — the
hashed assets, so the edge only terminates TLS and proxies to `web:8000`; media never
touches it (MinIO signed URLs, P-ADR-008). nginx + certbot remain available behind
`--profile nginx-edge`. Full runbook: `docs/deployment.md`.

> Anything the edge probes must present the **public** Host header — `ALLOWED_HOSTS`
> rejects `web:8000` with a 400, and a health check that trips over that takes the
> whole site down with 503s while the app is fine.

## Where the AI runtime lives

`AI_OLLAMA_URL` in `envs/.env` is the whole docker-vs-bare-metal decision — the compose
files read it from there and set nothing themselves. `http://ollama:11434` → the
`ai`-profile sidecar (the shipped default);
`http://host.docker.internal:11434` → a runtime on the host (**the only usable option
on Apple Silicon**, where Docker cannot reach Metal); a hostname → a shared GPU box;
`https://<pod>-8080.proxy.runpod.net` + `AI_OLLAMA_AUTH_TOKEN` → a **rented** GPU behind
the token-checking proxy image in `deploy/runpod/` (guide: `docs/deployment.md` §7).
There is no second compose file per topology — they differ by one line. The single
overlay, `docker-compose.ai-gpu.yml`, exists because a GPU is a device request that
fails outright on a host without the NVIDIA runtime, so it has to be opt-in.

The client **streams** every completion and re-joins it into one body. That is not
cosmetic: a hosting proxy (RunPod's is Cloudflare-fronted) closes a connection with no
byte for ~100 s, and a non-streamed vision read sits silent longer than that. Ollama has
no auth of its own; the token is checked by the proxy in front of it, so it is blank on
every private topology and the sidecar never sees an `Authorization` header.

**Tier B on CPU is not usable**: 4 tok/s measured, against a sheet needing thousands of
output tokens, so the read is cut off mid-JSON and reads to a reviewer as "could not
read this image". Give it a GPU, or raise `AI_REQUEST_TIMEOUT_SECONDS` (1800 floor) —
nothing waits on a socket, extraction is a Celery task. Full table: `docs/deployment.md` §7.

## Deviations from the smart_onion template

This repo copies smart_onion's conventions but: Django 5 (not 4.2) · **no MQTT/mosquitto, no Channels/daphne** · MinIO in compose for signed-URL media (P-ADR-008) · WeasyPrint/openpyxl for exports (native pango/cairo deps are in the Dockerfiles; on macOS `brew install pango cairo gdk-pixbuf libffi`) · import-linter in CI · settings split base/dev/prod · TypeScript frontend with a **generated** API client.

## Frontend

React 18 + TS + Vite; TanStack Query for server state; React Router v6; Tailwind (tokens per W-UI-001 in `tailwind.config.ts`); react-hook-form + zod; shadcn-style primitives in `src/components/ui/`.

- `src/features/<tool>/` — one folder per tool, mirroring backend modules
- **Never hand-write fetch types** — run `make openapi` after any serializer/endpoint change; it exports the schema and regenerates `src/lib/api/schema.d.ts`
- Routes/actions render only when the session grants them (W-UI-006); enforcement is always server-side too
- **Never download a protected file with `<a href>`** — the access token lives in memory (W-SYS-001), so a plain link sends no `Authorization` header and the endpoint 401s. Use `downloadBinary` from `src/lib/api/download.ts`
- **Prefer `setState(prev => …)` in forms.** Two field updates dispatched before React re-renders both read the same stale closure and the second silently drops the first — which is how a cascading geo selection got lost while still *displaying* the chosen value
- Vite dev server proxies `/api` and `/admin` to :8000; built assets served by Django from `frontend/dist` (base `/static/`)

## Development workflow

```bash
cp envs/.env.example envs/.env
make dev-install && make fe-install
make migrate
make run          # Django :8000
make fe-dev       # Vite :5173 (proxies API)
make worker       # Celery worker
make test         # pytest
make lint-imports # module boundaries — must pass
make openapi      # regenerate FE typed client
make coverage     # pytest + the ≥85% per-service coverage gate (what CI enforces)
make licences     # Apache-2.0 licence audit of deps + AI models (P-ADR-009)
make perf-bench   # p95 vs the W-NFR-001 targets at 10k rows
make fe-test      # vitest (shared FE components + API client)
make fe-bundle    # initial bundle vs the 300 KB gz budget
make e2e          # Playwright flows + axe a11y, against the built SPA on :8010
make docker-dev   # full stack: Postgres 16, Redis, MinIO (+bucket), worker, scheduler
make docker-lan   # …reachable from another device (sets LAN_HOST; media is signed per-host)
make docker-ai    # …plus the optional Ollama sidecar (AI Tier A; needs AI_TIER=a)
make docker-host-ai  # …against Ollama on the *host* — the GPU path on macOS (see below)
make seed-geo && make seed-options   # after Phase 2 lands
```

API docs at `http://localhost:8000/api/docs/swagger/` when `DEBUG=True`.

## Testing conventions

- Tests live at `modules/<app>/tests/`; services are the primary target (test them directly, not via HTTP)
- `pytest-django` + `factory-boy`; factories in `tests/factories.py`
- Golden fixtures for scoring live at `modules/mobilization/tests/golden/` — shared verbatim with the mobile repo; never change them casually
- Coverage target ≥ 85% on services; `ScoringService` requires 100% branch (W-NFR-007)

## Coding standards

- Line length 200 (black + flake8); Python 3.12
- No logic in endpoints; no raw `print()`; UUIDv7 pks via `ModelMixin`; enums in `enums.py`
- Services return dicts, never raise HTTP exceptions

## Do NOT

- Import another module's `models` (use its `services`)
- Put business logic in endpoints or serializers
- Feed unapproved submissions into dashboards/exports/prefill
- Hand-write frontend API types (generate them)
- Hard-delete referenced reference-data (deactivate)
- Mutate a published form schema (publish a new version)
- Add `frontend` to `MODULES`, or use `modules.<app>` import paths
