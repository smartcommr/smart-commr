# Extension mechanics — adding Monitoring & Reporting tools

> Companion to SRD §8. The Monitoring and Reporting workbooks arrive later; this
> document fixes **how a new tool plugs in** so nothing built for Mobilization is
> reworked. The SRD is revised (v1.1, v1.2), never replaced; requirement IDs are
> stable across revisions.

## The encoding every tool follows

A new tool (call it `MON-nn` / `REP-nn`) is specified and built with the same five
moving parts the Mobilization tools use:

1. **DESIGN CHOICE → platform split.** The workbook's DESIGN CHOICE column decides
   whether the tool is **mobile-captured** (field data, enters the review gate) or
   **web-owned** (planning/desk work, autosaves as draft, explicit finalize). This
   choice drives everything below.
2. **Field table → schema.** Each field (type, options, required, PII flag) becomes
   a versioned form schema in `forms_engine`. Option sets go in the Option List
   registry (`refdata`, W-SYS-013) — submissions store item **codes**, never labels.
3. **`W-<TOOL>-nnn` requirements.** Behaviour requirements are numbered per tool and
   cited in commits and tests, exactly like `W-MOB13-020`.
4. **Models = relational anchor + schema-validated JSONB** (SRD §5.2). Identity /
   query / rollup fields (community FK, status, dates, geo) are real columns; the
   variable grid/form content is a JSONB payload validated against the versioned
   schema — so eHA can adjust columns without a migration.
5. **Endpoints under `/api/v1/…`** mirroring the §5.3 route table and the thin-view
   pattern (`Request → Serializer → Service → APIResponse.from_service`).

## Which platform split you picked determines the write path

| DESIGN CHOICE | Write path | "Approved" means | Feeds dashboards/exports/prefill? |
|---|---|---|---|
| **Mobile-captured** | Sync API → `workflow.Submission` → review → **materializer** promotes the approved submission into typed rows | the typed row **exists** (materialized only after approval, §7.5) | yes, by existence |
| **Web-owned plan** | Service `save_*` (autosave `DRAFT`) → explicit `finalize` | `status == FINAL` | only when `FINAL` |
| **Web-owned approval flow** (e.g. DIP) | Service create → submit → approve | a status enum's terminal value (e.g. `APPROVED`) | only at the terminal status |

**Review-gate rule (architecture §7.5) is absolute:** official dashboards, exports,
and prefill compute from **approved** records only. Unreviewed data stays in the
operational pool (`workflow.Submission` for mobile tools; `DRAFT` for web plans) and
is surfaced only behind the manager-gated "operational (unreviewed)" toggle.

## Step-by-step: register a new tool

Follow the same sequence any existing MOB tool used (see `docs/plan/`):

1. **Module (or reuse one).** Small tools live inside an existing module
   (`monitoring` for M-component tools, `reporting` for R-component). A new top-level
   module follows *Registering a new app* in `CLAUDE.md`: add its short label to
   `MODULES`, route it in `config/urls.py`, add it to `TASK_PACKAGES` if it has
   Celery tasks, add it to the import-linter layers in `pyproject.toml`, and
   `makemigrations`.
2. **Enums** in `enums.py` as `TextChoices` (status, categorical fields) — never
   inline string constants.
3. **Schema** — author the form schema version in `forms_engine`; add option lists
   to the refdata seed. Publish a new schema *version* rather than mutating a
   published one.
4. **Models** — `ModelMixin` (UUIDv7 pk + timestamps + `created_by`); relational
   anchors + a JSONB payload; index the columns dashboards group by.
5. **Service** — all logic in `services.py`; gate every action via
   `identity.services.authorize(...)`; scope list/rollup queries via
   `identity.services.scope_queryset(...)`. Services accept/return plain dicts.
6. **Materializer** (mobile-captured only) — register a `materialize_<tool>` with
   `workflow.register_materializer("<form_code>", fn)` from the app's `apps.ready()`,
   so an approved submission promotes into typed rows. Idempotent on
   `source_submission`.
7. **Endpoints** — thin `APIView`s returning `APIResponse.from_service(...)`; regen
   the FE client with `make openapi`.
8. **Dashboards/exports** — add aggregate methods to the owning module's service and
   compose them in `reporting` (the top layer reads *down* into lower services;
   never the reverse). Widgets and provenance keys mirror the existing
   `MobilizationDashboardService` shape.

## Forward links already stubbed (SRD §8)

These seams exist now so the M/R components attach without rework:

- **DIP tally-sheet (Monitoring)** → the daily tally record will FK back to
  `mobilization.DIPDayPlan` (the plan-target day row). Documented on the
  `DIPDayPlan` model; the table itself is built by Monitoring, not now.
- **Supportive-supervision & field-activity tools** will reference `Community` and
  DIP entities.
- **Reporting-component templates** consume the reporting module's facts builder
  (architecture §7.3).

## UI surface (no navigation restructuring anticipated)

- The **community hub** gains **Monitoring** and **Reports** tabs alongside the
  existing Profile / Stakeholders / … tabs (W-SYS-021 tab list extends).
- The **dashboard** gains monitoring widgets; the widget/provenance/date-filter
  machinery from Phase 13 is reused as-is.
- New routes register in the same `frontend/src/features/<tool>/` + router +
  permission-gated nav pattern.

## Stub modules ready for their components

- `modules/integration/` — public API token scopes + webhooks (the DHIS2 Middleware
  seam). See its README.
- `modules/ai_gateway/` — optional local-AI tier behind a single choke point
  (P-ADR-006/007). See its README.

Both are empty-but-registered so their import-linter boundary contracts exist from
day one and later work cannot violate them accidentally.
