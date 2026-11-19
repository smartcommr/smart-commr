SMART CoMM-R
Holistic Software Architecture Document
Platform (toolkit subsystem) and DHIS2 Integration Middleware — one architecture, two subsystems
Document:  SMART CoMM-R — Holistic Software Architecture Document (SAD)
Version:  1.0 (harmonized draft for client review)
Date:  17 July 2026
Supersedes:  SMART CoMM-R SAD v0.9 · DHIS2 Integration SAD v0.9 (harmonized herein)
Prepared by:  Autopsies Forensic Consult Ltd — Engineering; integration subsystem after J. Gichangi's companion SAD
Prepared for:  eHealth Africa
Structure:  arc42-aligned · C4 diagram notation · unified ADR register
AI prototype status:  Pipeline validated end-to-end; model inference simulated in build sandbox (§13.1)

Table of Contents


Right-click the table and choose “Update Field” in Microsoft Word to populate page numbers.

1. Introduction and Goals
1.1 Purpose and audience
This document is the single authoritative architecture description for the SMART CoMM-R programme: the Platform that digitizes eHealth Africa's CoMM-R framework, and the DHIS2 Integration Middleware that carries the Platform's reporting data into DHIS2 and keeps the two systems' metadata aligned. It harmonizes and supersedes the two earlier companion documents — the SMART CoMM-R SAD (platform) and the DHIS2 Integration SAD (middleware) — so that both subsystems can be reviewed, contracted, and maintained under one consistent architectural vocabulary: arc42 structure, C4 notation, and a unified register of Architecture Decision Records.
It is written for eHealth Africa's technical reviewers, who must be able to challenge every decision; for the two delivery teams, for whom it is the build contract and the definition of the seam between them; and for future maintainers and open-source contributors, for whom it is the map. A Product Requirements Document will be derived from this document.
1.2 The integrated system

Figure 1.1 — The integrated system: Platform, Integration Middleware, DHIS2. Reporting data flows one way; metadata reconciliation is the only two-sided flow.
Subsystem 1 — the Platform — digitizes the CoMM-R framework's three blocks (Mobilization, 12 tools; Monitoring, 9; Reporting, 9 plus supplements) across the four DACR phases (Entry, Planning, Implementation, Transition): an offline-first Android application for CSO field workers, a web application for review, dashboards, form building and report generation, and a public API. Subsystem 2 — the Integration Middleware — is a self-contained pipeline that reads reporting data out of the Platform, transforms it into DHIS2 aggregate or tracker format, publishes it, and reconciles metadata between the two systems, including auto-generating DHIS2 data elements where the Platform has a field with no counterpart.
The seam between the subsystems is deliberately thin and unprivileged: the Middleware authenticates to the Platform exactly as any external consumer would — a scoped API token through the reverse proxy — never with direct database access or internal network privileges. Reporting data flows strictly one way, Platform → Middleware → DHIS2. The only write in the reverse direction is a narrow, versioned form-definition replication used to keep Platform forms aligned with DHIS2 metadata; it is structurally incapable of writing reporting data (§5.4).
1.3 Design drivers
Platform driver: Will this work for a woman with secondary-school education, walking between compounds in 38-degree heat, with no signal, holding her phone in one hand and a child's vaccination card in the other?
Integration driver: Will a metadata change in either system reach the other without a missed report, a duplicate record, or a silent failure?
Every architectural decision in this document is downstream of one of those two questions. They resolve into a shared engineering discipline: offline/outage tolerance as the default state on both sides; everything idempotent and safe to retry; configuration over code (forms and mappings as versioned data); no silent failures anywhere — rejected records surface to humans, never vanish; data sovereignty on-instance, including AI inference; and quality enforced by construction at explicit checkpoints rather than by cleanup.
1.4 Goals and success criteria
Goal
Subsystem
Measurable success criterion
Field usability
Platform
A first-time CSO field worker completes a household visit form unaided within 10 minutes of handover; ≥ 90% task success in pilot.
Offline durability
Platform
Zero data loss across an 8-hour offline workday, including forced restarts and battery death.
Extensibility
Both
A new form ships as configuration with no app release (Platform); a new/changed data element is picked up by the mapping catalogue with no redeploy (Middleware).
Metadata fidelity
Middleware
New or changed DHIS2 elements and Platform fields reconcile within one sync cycle; zero manual re-mapping for unchanged elements.
Publish reliability
Middleware
≥ 98% of staged records publish to DHIS2 without manual intervention; the remainder are visible in the reconciliation queue, never lost.
Deployability
Both
Either subsystem reaches a working instance in under one day via Docker Compose following its deployment guide.
Sovereignty
Both
No data leaves an instance except to operator-configured endpoints (DHIS2, webhooks); all AI inference on-instance; no third-party telemetry.
Trustworthy AI
Platform
No machine-generated number or name enters an approved report or the database without deterministic validation and explicit human confirmation.
Auditability
Both
Any approved report figure or published DHIS2 value traces to its source submission, transformation, and approval/publish record in ≤ 5 minutes.
1.5 Stakeholders
Stakeholder
Role
Architecture concern
Field Worker (CSO)
Captures mobilization & monitoring data
Simplicity, offline reliability, battery, language
Supervisor / Monitor
Reviews, validates, escalates
Timely visibility, review ergonomics, flags
Programme Manager
Configures projects & forms, owns reports
Dashboards, report quality, form builder
Donor / Observer
Consumes sanctioned outputs
Credibility of figures, PII-free views
Instance Admin
Operates a Platform deployment
One-command deploy, backups, upgrades
Integration Admin
Monitors the pipeline, resolves reconciliation items
Mapping visibility, queue ergonomics, alerting
DHIS2 Admin
Administers the target DHIS2
Metadata authority, API stability, load
eHealth Africa
Framework owner, primary reviewer, reference deployer
Fidelity to CoMM-R, mapping ownership, data fidelity
OSS community
Future contributors & adopters
Clean boundaries, documentation, permissive licence

2. Constraints
Constraint
Applies to
Implication
Self-hostable by low-capacity organizations
Both
Single Docker Compose deployment per subsystem; no Kubernetes dependency; the Middleware additionally deploys as SaaS from the same images — every difference is configuration.
Open-source licence
Both
Apache-2.0 platform code; every dependency and bundled model licence-compatible for redistribution; licence audit in CI.
One-way reporting flow
Middleware
No code path may write reporting data from DHIS2 back to the Platform; enforced structurally (I-ADR-002), not by convention.
Connectivity
Both
2G/3G intermittent or absent in the field (Platform); Platform and DHIS2 endpoints may each be unavailable for hours (Middleware) — staging absorbs outages on either side.
Devices
Platform
Android 8.0+ (API 26), 2 GB RAM baseline; on-device storage budget ≤ 500 MB including media backlog.
User literacy & language
Platform
Hausa-first UI, voice alternatives on all free text, pictograms on list items; Kanuri/Fulfulde scoped at inception.
Regulatory (NDPA 2023)
Both
Purpose limitation, in-country residency option, subject rights, breach hooks; staged records may contain PII — encryption at rest and an enforced retention/purge policy are mandatory.
AI locality
Platform
No programme data leaves the instance for AI processing; inference via optional local Ollama sidecar; AI features degrade gracefully when absent.
Platform API contract as the seam
Middleware
The Middleware is built against an adapter interface; the Platform's public API spec is the contract that closes it — until confirmed, a stub isolates the pipeline from rework.
Team & timeline
Both
Small delivery teams; minimize operational surface area; boring, well-documented technology.

3. Quality Attribute Scenarios
These scenarios are the architecture's drivers; every significant decision in sections 5–12 cites at least one. Platform scenarios are numbered P-QA-n, Middleware scenarios I-QA-n. Each is testable and carries into the PRD as an acceptance criterion.
3.1 Platform scenarios
Scenario
Stimulus
Response
Measure
P-QA-1 Offline durability
Device loses signal for 3 days while the CSO field worker works normally; battery dies twice.
All captures persist locally, survive restarts, sync completely on reconnection.
0 records lost; 0 duplicates server-side.
P-QA-2 Sync integrity
The same batch is pushed twice after a timeout.
Server detects the idempotency key and returns the original result.
Exactly-once effect; byte-identical response.
P-QA-3 Deployability
A partner NGO's IT officer follows the guide on a fresh VM.
Instance serves the web app over TLS with seeded admin.
≤ 1 working day; ≤ 30 CLI steps.
P-QA-4 Low-literacy usability
A CSO field worker with SSCE-level literacy opens the household form in Hausa.
Completes and queues it unaided using voice + pictograms.
≥ 90% unaided task success in pilot.
P-QA-5 Extensibility
eHA revises the Action Planning tool mid-project.
New schema version published; devices pick it up at next sync; in-flight submissions keep their original version.
0 app releases; 0 migrations; old data intact.
P-QA-6 Sovereignty
Regulator asks where programme data is processed.
All storage and AI inference demonstrably on-instance.
0 external egress except operator-configured endpoints.
P-QA-7 Auditability
A donor challenges a figure in a monthly report.
Figure traces to facts document, aggregation SQL, and approved submissions.
Full provenance in ≤ 5 minutes.
P-QA-8 Performance
500 devices sync within the same hour after an outage lifts.
API absorbs the burst with backpressure; no data loss.
p95 batch ingest < 3 s at 500 concurrent devices.
3.2 Middleware scenarios
Scenario
Stimulus
Response
Measure
I-QA-1 Metadata accuracy
A new field is added to a Platform form.
Mapping Service detects it, maps or auto-generates the DHIS2 element, versions the change.
0 unmapped fields after one sync cycle.
I-QA-2 Publish idempotency
The same batch is submitted to DHIS2 twice after a timeout.
Duplicate is detected; no duplicate effect in DHIS2.
Exactly-once effect.
I-QA-3 Deployability
Operator follows the guide on a fresh VM.
Compose serves the API and dashboard over TLS.
≤ 1 day; ≤ 20 CLI steps.
I-QA-4 Staging durability
DHIS2 unreachable for 24 hours during scheduled publish.
Records accumulate in staging; fetch never blocks; publish resumes automatically.
0 records lost; 0 fetches blocked.
I-QA-5 Extensibility
A new DHIS2 element is created for an existing Platform field.
Mapping catalogue picks it up on next metadata sync.
0 redeploys; mapped within one cycle.
I-QA-6 Sovereignty
Reviewer asks where staged data is processed.
All storage/processing on-instance; only the configured DHIS2 endpoint receives data.
0 external egress otherwise.
I-QA-7 Auditability
Reviewer challenges a published DHIS2 value.
Value traces to raw submission, transformation, publish log.
Full provenance in ≤ 5 minutes.
I-QA-8 Throughput
10,000-record backlog after a DHIS2 outage lifts.
Publish batches and rate-limits without loss.
Backlog cleared within the sync window; 0 dropped.

4. System Context (C4 Level 1)
4.1 Platform context

Figure 4.1 — Platform context: five actor classes; external systems are additive, never load-bearing.
The Platform boundary is a single organization's instance. Five human actor classes interact with it. External systems connect outbound-configured by the operator; the Integration Middleware is, from the Platform's point of view, simply one of the scoped-token external consumers on the right of figure 4.1 — it enjoys no privileged path (P-QA-6).
4.2 Middleware context and the seam
The Middleware boundary contains exactly two external systems — the Platform (read for metadata and submissions) and DHIS2 (read for metadata, written for published data) — and two direct human actors: the Integration Admin, who monitors the pipeline and resolves reconciliation items via the dashboard, and the DHIS2 Admin, consulted on metadata authority and API access. Neither external system is embedded in the integration codebase; both are operator-configured endpoints. The connection contract to the Platform is its ordinary public API: scoped token, reverse proxy, rate limits — identical to a BI tool. This makes the seam between the delivery teams a documented API specification rather than shared infrastructure, and it is the single most important interface in the programme (§2, constraint 'Platform API contract as the seam').

5. Solution Strategy
5.1 One architectural style, applied twice (P-ADR-001 / I-ADR-001)
Both subsystems are built as single deployable artifacts with enforced internal module boundaries — a modular monolith for the Platform (Django + DRF; nine modules; Celery worker sharing the codebase) and a modular pipeline for the Middleware (FastAPI; four stage-modules over one staging store; Celery worker sharing the codebase). The reasoning is identical and decisive on both sides: self-hostability by low-capacity operators forbids microservice topologies whose operational overhead (service discovery, distributed tracing, per-boundary brokers) returns nothing at either system's realistic scale, and both domains actively benefit from a single transactional boundary — one PostgreSQL transaction commits a sync batch's submissions, workflow states, and audit events on the Platform, and one transaction commits a fetch run's raw rows, run log, and checkpoint on the Middleware.
Modularity is CI-enforced on both sides: modules own their tables and expose typed service interfaces; import-linter contracts (Platform) and module-ownership rules (Middleware) fail the build on boundary violations. Extraction seams are thereby preserved — Reporting on the Platform, or the Transformation/Publish stages on the Middleware, could each be split out later without redesign, if volume ever demands it.
5.2 Tenancy: one instance per organization, one link per instance
Both subsystems are single-tenant by instance (P-ADR-002 / I-ADR-001 consequence). A Platform instance serves one organization (which may run many projects); a Middleware instance connects exactly one Platform source to one DHIS2 target. An organization with multiple DHIS2 targets runs multiple Middleware instances rather than a multi-tenant control plane. This keeps backup, restore, upgrade, and credential rotation trivially scoped, eliminates the cross-tenant risk class entirely, and matches the sovereignty narrative on both sides.
5.3 Technology stack
Layer
Subsystem
Choice
Rationale
Mobile
Platform
Flutter (Dart), SQLCipher SQLite, WorkManager
Single codebase; proven offline patterns; team production experience at 200K-user scale (P-ADR-003)
Web (Platform)
Platform
React + TypeScript SPA, Vite, TanStack Query
Mature ecosystem; served statically by the proxy
API (Platform)
Platform
Python 3.12, Django 5 + DRF, gunicorn
Batteries-included admin, ORM, migrations; admin-heavy domain fits Django
API (Middleware)
Middleware
Python 3.12, FastAPI
Async fetch/publish concurrency; OpenAPI schema generated for the typed dashboard client (I-ADR-003)
Dashboard (Middleware)
Middleware
React + TypeScript SPA, typed client from OpenAPI
Dashboard and API cannot silently drift (I-ADR-004)
Async work
Both
Celery + Redis
Report generation, AI, DHIS2 push (Platform); metadata sync, fetch, transform, publish (Middleware) — off the request path
Database
Both
PostgreSQL 16 (JSONB; PostGIS optional on Platform)
Single system of record each; JSONB payloads bound to schema/metadata versions (P-ADR-010 / I-ADR-005)
Object storage
Platform
MinIO (S3 API)
Media bypasses the API via signed URLs (P-ADR-008)
AI (optional)
Platform
Ollama sidecar: 7–9B text LLM; VLM vision tier
Local-only inference behind the AI Gateway (P-ADR-006/007)
Edge
Both
Caddy (default) or Nginx
Automatic TLS; serves SPA; proxies /api
Containers
Both
Docker + docker-compose
Middleware ships self-hosted and SaaS from the same images (I-ADR-006)
5.4 The one-way invariant, structurally enforced
Reporting data flows Platform → Middleware → DHIS2, never the reverse. The constraint is a property of the code's surface area, not a rule someone could forget: the Middleware's Platform adapter exposes only read operations for reporting data, plus one narrowly-scoped push — versioned form-definition replication — that keeps Platform forms aligned with DHIS2 metadata and is incapable of carrying reporting values. On the Platform side, that replication lands through the Form Engine's ordinary publication workflow under an integration-scoped token, so form versioning rules stay in exactly one place. Any future bidirectional requirement needs a new adapter method and a new ADR — deliberate friction (I-ADR-002), matching the Platform's single-owner submission model.
5.5 AI as an optional tier
All AI capability is a Platform enhancement, never a dependency: an optional Compose profile with two sub-tiers — Tier A (report drafting) and Tier B (adds vision extraction). Instances that do not enable it lose the corresponding buttons and nothing else. The AI Gateway module is the single choke point for prompts, guardrails, model pinning, and job orchestration; no other module — and no part of the Middleware — talks to the inference server.

6. Building Block View
6.1 Platform containers (C4 Level 2)

Figure 6.1 — Platform containers. Only the reverse proxy publishes ports; the AI sidecar is an optional profile.
Container
Responsibility
Mobile App
Field capture for all 32 tools; offline-first; encrypted local store; background sync engine; media backlog management (6.3).
Web App
Role-driven SPA: review console, dashboards, reports studio, form builder, administration (6.4).
Reverse Proxy
TLS termination, static SPA serving, /api routing, request limits. The Middleware's entry point into the Platform.
API Application
The modular monolith (6.2). All business logic and authorization; the only writer to PostgreSQL.
Worker
Celery + beat: report generation, AI jobs, media processing, digests, retention. Same codebase as the API.
Inference Service
Ollama on localhost; text model in the ai profile, vision optional. Called only via the AI Gateway.
PostgreSQL / Redis / MinIO
System of record with JSONB payloads and append-only audit · broker and caches · media objects via signed URLs.
6.2 Platform backend components (C4 Level 3)

Figure 6.2 — Nine modules inside the Platform API; boundaries CI-enforced by import-linter contracts.
Module
Owns / exposes
Identity & RBAC
Users, roles, geo-scoped assignments, JWT with device binding; authorize() consumed by every module and every entry path.
Form Engine
Schema registry (the 32-tool catalogue), versioning & publication — including integration-scoped form replication (§5.4) — server-side payload validation, rendering contract.
Workflow Engine
Submission state machine, scope-filtered review queues, escalations, DACR phase transitions.
Sync Service
Idempotent batch ingest, per-stream delta cursors, conflict resolution, tombstones (7.1).
Reporting Engine
Aggregation SQL per template, facts builder, draft lifecycle, exports, dashboard queries.
Media Service
Signed URLs, chunked upload sessions, EXIF strip, thumbnails, checksums.
Integration
Public API serializers and token scopes — the surface the Middleware consumes; outbound webhooks.
Audit Log
Append-only event stream from every module; write-only interface.
AI Gateway
Prompt templates, guardrails, numeric post-checks, model pinning; the only module aware AI exists.
6.3 Mobile application

Figure 6.3 — Mobile layering. The UI never touches the network; every write lands locally first.
Strict layers: Presentation (Hausa-first strings, pictograms on every list item, voice-note affordances on free text, ≥48 dp touch targets, plain-language errors); one BLoC per workflow with optimistic updates and queue status as a first-class UI concept; pure-Dart use cases in the Domain layer; repositories whose single rule is reads-local, writes-local-always. Persistence is SQLCipher-encrypted SQLite (schema cache, submission store, append-only outbox, media index over app-private encrypted files). The Sync Engine runs in a background isolate under WorkManager: connectivity watching, idempotent batch push, per-stream delta pull, exponential backoff with jitter, resumable chunked media upload preferring Wi-Fi and charging. Device data policy: only the user's own data plus assigned reference; ≤ 500 MB budget with confirmed-upload pruning; remote wipe on next contact for devices flagged lost.
6.4 Platform web application

Figure 6.4 — Web information architecture by role; navigation is permission-driven.
Five areas mapped to roles; the router renders only what the session's permissions allow, and donor tokens structurally cannot request PII fields — the restriction lives in the API, not the UI. A typed client generated from the OpenAPI spec keeps frontend and backend from drifting (the same discipline the Middleware dashboard uses). The review console and the attendance-extract screen share the side-by-side evidence-versus-record pattern; the form builder previews schemas through the same rendering contract the Flutter client implements.
6.5 Middleware containers (C4 Level 2)
Container
Responsibility
Admin Dashboard
React SPA: mapping catalogue, pipeline status, fetch history, reconciliation queue, publish log.
Reverse Proxy
TLS termination, static SPA serving, /api routing, rate limiting.
API Application
The modular pipeline backend (6.6). All business logic and authorization; the only writer to the staging store.
Worker
Celery + beat: metadata sync, fetch, transform, publish, reconciliation jobs. Same codebase as the API.
PostgreSQL (staging)
Staging system of record: raw submissions, mapping catalogue, metadata versions, transformed payloads, publish log.
Redis
Celery broker and short-lived caches; disposable.
6.6 Middleware pipeline modules (C4 Level 3)
Module
Owns / exposes
Metadata Mapping Service
Metadata fetch from both systems; the mapping catalogue; missing-element auto-generation in DHIS2; versioned form replication into the Platform.
Fetch Connector
Scheduled/webhook pull from the Platform; checkpointing; idempotent staging writes; fetch-run audit; circuit-breaker on failure streaks.
Transformation Engine
Aggregate and tracker payload construction from staged records + catalogue at the record's metadata version; org-unit and period crosswalks.
Publish & Reconciliation
dataValueSets/tracker submission; pre-submission validation against live DHIS2 metadata; import-summary parsing; reconciliation queue.
Admin API
Endpoints the dashboard consumes: catalogue, status, runs, reconciliation actions, publish log, auth.
Audit Log
Append-only event stream — every fetch, transform, publish, admin action.

7. Runtime Views
Sections 7.1–7.5 cover the Platform's critical flows; 7.6–7.9 the Middleware pipeline. Read together they trace one datum's full journey: captured offline in a compound, synced, reviewed, aggregated into a report — then fetched, transformed, and published into DHIS2 with provenance intact end to end.
7.1 Platform: the offline sync protocol

Figure 7.1 — Sync protocol phases: session start, offline work, push, media backlog, pull.
Every capture is identified by (device_id, client_uuid — UUIDv7 at creation); the server assigns server_id at first ingest and the pair is unique-indexed, making retried pushes structurally incapable of duplicating (P-QA-2). Pushes are batches of ≤ 200 records with Idempotency-Key = device_id + batch number; the server processes each batch in one transaction and caches the full per-record response for 7 days, returning it byte-for-byte on retransmit. Rejected records surface on-device as needs-attention items with plain-language reasons — never silently dropped. Pulls run on three cursored delta streams: schemas, reference data, and inbox (review outcomes, comments, wipe instructions). Device clocks are untrusted: records carry captured_at (display) and a monotonic sequence (ordering); the server stamps received_at authoritatively and logs per-session skew.
Conflict resolution
Data class
Rule
Rationale
Scalar answer fields
Last-writer-wins by server receive order; prior value in history
Single-owner records make LWW safe
Additive lists (visits, voice notes)
Union / append-only merge
Additions from different sessions are all true
Workflow state
State machine wins; illegal transitions rejected
Review integrity over convenience
Reference data
Server-authoritative; device cache read-only
One source of truth
Divergent same-field edits
Flag to supervisor queue with both values
Human adjudication for the genuinely ambiguous
7.2 Platform: form lifecycle
A tool is a JSON schema document: 16 field types (including voice-note, photo, signature, geo-point, household and influencer pickers), bilingual display metadata with pictogram and voice-help references, validation rules, and declarative skip logic — no arbitrary code. Publication freezes an immutable version; devices cache published versions via the schemas stream; a submission binds permanently to its capture version, so evolution never orphans data (P-QA-5). The rendering contract mapping schema constructs to widget behaviour is a versioned specification conformance-tested against a golden corpus by both the Flutter renderer and the web preview. Form-definition replication from the Middleware (§5.4) enters through this same publication workflow — versioning rules live in exactly one place.
7.3 Platform: AI-assisted report drafting

Figure 7.2 — Facts-grounded drafting: the model writes sentences, the database writes numbers.
Report generation is a background job: the Reporting Engine computes every figure deterministically into a versioned facts document; the AI Gateway prompts the local model under strict guardrails (only provided facts, no arithmetic, omit absent topics, follow template structure and language); post-checks enforce the contract mechanically — every numeral in the draft must literally occur in the facts document. The draft lands watermarked machine-drafted beside its facts panel; a human edits and approves; only approved reports reach exports, official dashboards, or the Middleware's fetch scope. Audit records facts version, prompt-template version, model tag, approver (P-QA-7).
7.4 Platform: attendance sheet digitization

Figure 7.3 — Assisted transcription: nothing commits without human confirmation. Prototype and findings in §13.
7.5 Platform: submission review workflow
States: captured → queued → synced → under_review → approved | rejected | redo_requested. Supervisors act from scope-filtered queues; every action carries a reason code, flows back via the inbox stream, and is audited. Official aggregations — and the record set the Middleware fetches for publishing — compute from approved records only; un-reviewed data stays in a clearly separated operational pool. This is the quality gate that DHIS2 inherits for free: nothing unapproved can be published nationally, by construction.
7.6 Middleware: the pipeline over the staging store

Figure 7.4 — Pipeline stages over durable staging; metadata versioning mirrors the Platform's immutable form versions.
Four stages — Metadata Mapping, Fetch & Stage, Transform, Publish & Reconcile — execute as Celery jobs over one PostgreSQL staging store, which is the single transactional boundary between stages and the shock absorber between the two external systems: neither Platform downtime nor DHIS2 downtime blocks the other side's work (I-QA-4).
7.7 Middleware: metadata reconciliation and versioning
Each scheduled or on-demand sync fetches current metadata from DHIS2 (data elements, data sets, programs, program stages, tracked entity types, option sets) and from the Platform (form/field definitions) via the adapter. Matching runs exact-code → fuzzy-name → manual override table. Unmatched Platform fields are auto-generated as DHIS2 data elements under a configurable naming convention — recorded with auto_generated = true for later review — or flagged for manual mapping, per policy (I-ADR-008). Every snapshot is versioned and diffed: non-breaking changes (new optional field, new option value) merge into the active version; breaking changes (removed/retyped field, changed program-stage structure) issue a new version, with prior versions remaining valid for records bound to them (I-ADR-007). Every staged and published record carries its metadata version, so transformation maps correctly across evolution — the exact mirror of the Platform's immutable form versions.
7.8 Middleware: fetch, staging, transformation
The Fetch Connector pulls approved submissions on a schedule (optionally webhook-triggered) from the last successful checkpoint per source, deduplicating on source submission ID before staging — fetching twice never stages twice. Transient failures retry with exponential backoff; a failure streak trips a circuit-breaker and raises an alert rather than retrying forever. Transformation is a pure function of (staged record, mapping catalogue at that record's metadata version) — safe to re-run by construction. The aggregate path maps fields to data element / category-option-combo pairs, resolves org units via the crosswalk table, and normalizes periods to ISO format, yielding a dataValueSets payload; the tracker path resolves or creates a tracked entity instance by a configurable matching key and yields TEI + enrollment + events. Structural validation gates the ready-to-publish mark; failures store a reason rather than submitting malformed payloads.
7.9 Middleware: publish and reconciliation
Payloads are pre-validated against live DHIS2 metadata (element IDs, org units, periods) to fail fast, then submitted in configurable batches to the dataValueSets or tracker endpoints. The DHIS2 import summary is parsed: clean success marks the record published; conflicts and rejections land in the dashboard's reconciliation queue with the DHIS2-reported reason stored — visible, re-queueable after fix, never dropped. Every attempt is logged; publish success rate is monitored against the ≥ 98% target with alerting on breach (I-QA-8).

8. Deployment View
8.1 Platform

Figure 8.1 — Platform reference topology: one host, Docker Compose, optional AI profile.
Profile
Enables
Hardware floor
core
Everything except AI
2 vCPU · 4 GB RAM · 40 GB SSD
core + ai (Tier A)
Report drafting (7–9B text model, Q4 GGUF)
+ 8 GB RAM; CPU ≈ minutes/draft; entry GPU ≈ seconds
core + ai (Tier B)
Adds vision extraction
+ 12 GB RAM total for AI; GPU recommended for routine use
8.2 Middleware
Environment
Purpose
Notes
dev
Local development against adapter stubs and a DHIS2 test instance
Hot-reload backend and frontend; seeded fixtures
self-hosted
Single-VM production operated by eHA or a partner
docker-compose on one modest VM; automatic TLS
SaaS / managed
Multi-instance managed delivery for organizations without ops capacity
Same images on a managed container platform; one instance per organization
8.3 Shared operations discipline
	•	Install: clone release, copy .env.example, set endpoints/credentials, `docker compose up -d`; TLS automatic (P-QA-3 / I-QA-3).
	•	Backups: scheduled pg_dump (plus MinIO mirror on the Platform), configurable retention, documented restore drill — a backup that has never been restored is a hope, not a backup.
	•	Upgrades: pull tagged release; migrations run on API start; rollback = previous tag + restored dump. Platform mobile compatibility holds within a major version.
	•	Monitoring: /healthz aggregates (DB, Redis, MinIO/Ollama or DHIS2 reachability respectively); structured JSON logs; optional Prometheus behind a flag.
	•	Alerting (Middleware): publish success rate vs the 98% target, fetch failure streaks, reconciliation queue depth.
	•	Models (Platform AI): pulled on first enablement from a configurable mirror (eHA can host one for bandwidth-poor deployments); volume-persisted, version-pinned.

9. Cross-Cutting Concepts
9.1 Security
	•	AuthN — Platform: short-lived access JWT + rotating refresh, device-bound for mobile. Middleware: same token pattern for dashboard sessions; service calls to the Platform/DHIS2 use operator-configured credentials, never end-user credentials.
	•	AuthZ — permission checks at the service-interface layer on both sides (never in view handlers), so every entry path passes the same gate; geo-scoped assignments constrain Platform reads; viewer vs operator roles constrain Middleware sync-trigger and re-queue actions.
	•	Transport — TLS everywhere external; internal Docker networks isolated; Postgres, Redis, and Ollama bind internally only.
	•	At rest — SQLCipher AES-256 on device; server disk encryption per deployment guide; Platform media in private buckets via short-lived signed URLs; Middleware staging PII encrypted at rest.
	•	Secrets — .env consumed by compose, generation script for strong defaults, nothing in images or repos.
	•	PII minimization — donor tokens structurally cannot request PII (Platform); staging retention enforced by a scheduled purge job, default 90 days post-publish (Middleware).
9.2 Audit and provenance — end to end
Both subsystems write append-only audit streams from every module. Because the Middleware stores each staged record's source submission ID and metadata version, and each publish attempt's DHIS2 response, the two audit chains join: a value in DHIS2 traces to its publish attempt, its transformed payload, its staged raw record, the Platform's approved submission, its review actions, and the capturing device — the full journey in ≤ 5 minutes of admin effort (P-QA-7 + I-QA-7). Events carry payload hashes rather than duplicating payloads that live in versioned tables.
9.3 Data quality gates — ten checkpoints end to end
Platform, field to dashboard: (1) at capture — client validation, ranges, voice fallback; (2) at submission — local re-check, on-device dedup, geotag; (3) at sync — server re-validation, idempotent ingest; (4) at review — supervisor approval with reason-coded rejections; (5) at aggregation — official views from approved records only. Middleware, Platform to DHIS2: (6) at fetch — dedup on source ID, malformed payloads flagged; (7) at staging — idempotent writes, metadata-version tagging; (8) at transformation — structural validation against the catalogue; (9) at publish — pre-validation against live DHIS2 metadata; (10) at reconciliation — DHIS2 conflicts surfaced to a human queue, never auto-discarded. The same philosophy brackets the AI features: deterministic validation on both sides of the model.
9.4 Internationalization (Platform)
Hausa default with English secondary; all strings externalized (ICU MessageFormat); bilingual labels, pictogram and voice-help references live in form schemas; Kanuri/Fulfulde are label-and-audio additions requiring no code change. Dates display per locale, stored ISO-8601; Western Arabic numerals throughout, matching NHMIS practice.
9.5 Geodata policy (Platform)
Geo-points captured at submission moments only, accuracy-annotated, threshold-gated (default 50 m) with graceful degradation — poor GPS flags a form, never blocks it. No continuous tracking of any person, a deliberate line for mobilizer safety. Settlement and ward references come from operator-loaded canonical datasets; the org-unit crosswalk (Middleware) maps these to DHIS2 org units without re-enumeration.
9.6 Observability
Structured JSON logs with request IDs proxy-to-worker on both sides; sync sessions and pipeline runs summarized as single events to keep logging affordable; mobile crash reports queue offline and ride the sync channel. No third-party telemetry SDKs anywhere. Metrics endpoints optional and off by default.
9.7 Governance and licensing
Apache-2.0 across both subsystems (P-ADR-009), dependency licence audit in CI, models pulled under their own licences rather than bundled. The Middleware ships self-hosted and SaaS from identical images with configuration-only differences; the Platform remains self-hosted-only by design. eHA acts as reference steward of the form-schema catalogue and the mapping-convention defaults.

10. Data Architecture
10.1 Platform core entities

Figure 10.1 — Platform entities: relational spine + schema-versioned JSONB payloads.
10.2 Middleware staging schema
Table
Purpose
metadata_versions
Versioned snapshots of DHIS2 and Platform metadata, with breaking/non-breaking classification.
mapping_catalog
DHIS2 element ↔ Platform field crosswalk, keyed to a metadata version; flags auto-generated elements.
staging.raw_submissions
Raw fetched submissions, deduplicated by source submission ID, tagged with metadata version and pipeline status.
staging.fetch_runs
Audit log of each fetch run: fetched, deduped, errored counts.
staging.org_unit_crosswalk
Source org-unit code → DHIS2 org-unit ID mapping used by transformation.
staging.transformed_payloads
DHIS2-shaped aggregate/tracker payloads with any validation errors.
staging.publish_log
Every publish attempt: HTTP status, DHIS2 response, outcome, reconciliation notes.
Both stores follow the same hybrid: identity, versioning, status, and logs in relational columns; variable domain content (form payloads / raw and transformed submissions) in JSONB validated against its bound schema or metadata version — migration-free evolution on a stable spine.
10.3 Data classification and retention
Class
Subsystem
Handling
Programme data
Platform
Project life + configured horizon (default 5 years); bulk export (JSON/CSV) always available — the exit door is part of the sovereignty promise.
Reporting data (staged)
Middleware
Retained through the configured window (default 90 days post-publish); purge job enforced, not manual.
Personal data
Both
NDPA purpose limitation; field-level masking (Platform); encrypted at rest in staging with operator-restricted access (Middleware); erasure preserves aggregate integrity via pseudonymized tombstones.
Media
Platform
Private buckets; EXIF-stripped except capture time and the intentional geotag; per-instance lifecycle rules.
Metadata & mappings
Middleware
Retained indefinitely — required for provenance of historical publishes.
Audit
Both
Append-only; retained ≥ the data it describes; no erasure (hashes where PII would otherwise persist).

11. Configuration as the Mechanism
Both subsystems put their variable domain content in versioned data, not code — the property that lets each evolve without releases and lets the whole travel beyond any one programme.
11.1 The 32-tool catalogue (Platform)
Each tool is a schema document carrying module, DACR phase binding, bilingual labels, pictogram and voice-help references, validation, and workflow hints. The form-schema exercise with eHA subject-matter leads locks field-level content; the platform is complete without hardcoding a single tool. Abridged example:
{ "code": "MOB-04", "title": {"en": "Community Mapping", "ha": "Taswirar Al'umma"},
  "module": "mobilization", "phase": "entry", "version": 3,
  "capture_roles": ["field_worker"], "review_roles": ["supervisor"],
  "fields": [
    {"id": "settlement", "type": "reference", "source": "settlements",
     "pictogram": "village", "voice_help": "mob04_settlement.ogg"},
    {"id": "households_est", "type": "integer", "min": 0, "max": 5000},
    {"id": "notes_voice", "type": "voice_note", "max_seconds": 120},
    {"id": "location", "type": "geo_point", "accuracy_m": 50} ],
  "quality_rules": [{"rule": "households_est > 0", "severity": "warn"}] }
11.2 The mapping catalogue (Middleware)
Element-level mappings are a versioned catalogue — DHIS2 element, Platform field, mapping type (aggregate, tracker attribute, tracker data element), auto-generation flag, metadata version. A new or changed element is picked up on the next metadata sync with no redeploy (I-QA-5). Abridged example:
{ "dhis2_element_code": "ANC_VISIT_1", "dhis2_element_id": "a1b2c3d4e5f",
  "smart_commr_field_code": "anc_first_visit", "mapping_type": "aggregate",
  "auto_generated": false, "metadata_version_id": "v1.3", "status": "active" }

12. Architecture Decision Records — Unified Register
Platform decisions are numbered P-ADR-nnn, Middleware decisions I-ADR-nnn. Several decisions deliberately mirror each other across the seam — the register notes the pairing where it exists, because the symmetry is itself an architectural property reviewers can hold both teams to.
P-ADR-001 — Modular monolith over microservices
Context: Self-hostability is the defining constraint; sync benefits from single ACID boundary; small team; Mifos precedent.
Decision & consequences: One Django artifact, nine modules, import-linter contracts in CI. Mirrored by I-ADR-001.
P-ADR-002 — Single-tenant instance per organization
Context: Sovereignty; NDPA simplicity; eliminates cross-tenant risk class.
Decision & consequences: Each org deploys its own stack; multi-project inside an instance. Mirrored by the Middleware's one-link-per-instance rule.
P-ADR-003 — Flutter for mobile
Context: Single codebase; proven offline patterns; team shipped 200K-user fintech apps on this stack. PWA rejected: background sync unreliability breaks P-QA-1.
Decision & consequences: Android-first; iOS later from the same codebase.
P-ADR-004 — Forms as JSON-schema configuration
Context: 32 tools must evolve without releases; catalogue portability is the spread mechanism. ODK semantics borrowed, not embedded.
Decision & consequences: Own schema + versioned rendering contract; golden-corpus conformance tests mandatory in CI.
P-ADR-005 — LWW + field-class rules + human adjudication for conflicts
Context: Single-owner capture makes true conflicts rare; the residue deserves eyes, not silent heuristics.
Decision & consequences: Per-field rules; divergence queue. Revisit only if collaborative editing becomes a requirement.
P-ADR-006 — Local LLM (Ollama sidecar) for report drafting
Context: Sovereignty forbids cloud AI on programme data; drafting is bounded, verifiable, high-value.
Decision & consequences: 7–9B Q4 GGUF behind the AI Gateway; facts-grounded contract; numeric post-check; human approval.
P-ADR-007 — VLM attendance extraction as assisted transcription only
Context: Handwriting OCR by small VLMs is error-prone; silent confidence failures observed (§13).
Decision & consequences: Mandatory full-sheet human review; validators bracket the model; commit stores diff + provenance.
P-ADR-008 — MinIO for object storage
Context: Media must bypass the API process; S3-compatible for cloud deployers.
Decision & consequences: Private buckets + signed URLs; sha256 addressing.
P-ADR-009 — Apache-2.0 licence
Context: Maximal adoption; patent grant; Mifos ecosystem precedent.
Decision & consequences: Applies across both subsystems; models pulled, not bundled; licence audit in CI.
P-ADR-010 — PostgreSQL as the only query store
Context: Operational minimalism; JSONB + generated columns cover payload querying.
Decision & consequences: Postgres 16 only; PostGIS optional. Mirrored by I-ADR-005.
I-ADR-001 — Modular pipeline over microservices
Context: Same reasoning as P-ADR-001; the fetch→stage→transform→publish pipeline benefits from a single transactional boundary at staging.
Decision & consequences: One FastAPI artifact, stage-modules owning their tables, Celery worker shared.
I-ADR-002 — One-way data flow only
Context: Reporting-data ownership must stay unambiguous; reverse flow would reintroduce the conflict complexity the Platform's single-owner model avoids.
Decision & consequences: Adapter exposes reads + narrow form-definition push only; bidirectionality requires a new adapter method and a new ADR — intentional friction.
I-ADR-003 — Python/FastAPI backend
Context: Async fetch/publish concurrency; automatic OpenAPI schema kills dashboard/API drift; Django judged heavier than needed absent an admin-heavy domain.
Decision & consequences: FastAPI for HTTP; Celery for scheduled/async work.
I-ADR-004 — React SPA admin dashboard
Context: Operators need mapping/pipeline/reconciliation visibility without DB access; typed client generated from OpenAPI.
Decision & consequences: One more artifact, offset by a contract that prevents drift — the same discipline as the Platform web app.
I-ADR-005 — PostgreSQL (JSONB) as the only staging store
Context: Operational minimalism; JSONB covers raw/transformed payload querying at this scale.
Decision & consequences: No document DB, no search engine; revisit on demonstrated need. Mirrors P-ADR-010.
I-ADR-006 — Compose deployment; self-hosted and SaaS from identical images
Context: Both delivery modes required; environment-specific code branches forbidden.
Decision & consequences: Every difference is configuration; every feature must work identically in both modes.
I-ADR-007 — Versioned, breaking-vs-non-breaking metadata changes
Context: Evolution must not orphan in-flight submissions or force re-releases (I-QA-1/5).
Decision & consequences: Non-breaking merges into the active version; breaking issues a new one; prior versions stay valid. Mirrors the Platform's immutable form versions.
I-ADR-008 — Auto-generation of missing DHIS2 data elements
Context: Manual element creation is a workflow bottleneck when the Platform introduces fields.
Decision & consequences: Configurable naming convention; auto_generated flag for review; manual override table. Some cleanup accepted over blocking the pipeline.

13. Attendance Extraction Prototype
13.1 Purpose and honest scope
Before committing the vision feature to the roadmap, the full pipeline was prototyped end-to-end: a realistic attendance-sheet image, the production extraction prompt, the strict JSON contract, deterministic validators, and the human review interface. One element is simulated: the build sandbox has no GPU or model runtime, so the model's JSON response was authored to mirror error patterns documented for 7–11B open-weight vision models on handwritten tables — plausible-letter substitutions in names, digit errors in phone numbers, abbreviation expansion, and high self-reported confidence on some wrong cells. All artifacts ship alongside this document, including run_extraction.py, a live client that regenerates the output against any Ollama endpoint. A live benchmark on 20–30 real sheets is a pre-build milestone before accuracy is quoted anywhere.
13.2 The sample sheet and extraction contract

Figure 13.1 — Synthetic sheet: printed structure, simulated handwriting, photographed-look degradation. Row 9 deliberately contains a 10-digit phone — a source error, not a model error.
The prompt enforces transcription-only behaviour: no normalization, no inference, nulls with lowered confidence instead of guesses, JSON-only output with per-cell confidence; format:'json' and temperature 0.1 constrain drift.
13.3 Result
Deterministic validation evaluated 30 content cells of the simulated output: 28 correct — 93.3% on this clean synthetic sheet (expect 70–85% on real field sheets). Four cells were flagged. The decisive observations:
	•	A misread name (“Ibrahin”) carried 0.88 confidence — above any sane flagging threshold. Confidence highlighting aids the reviewer; it can never gate the commit. This finding is the justification for P-ADR-007's mandatory full-sheet review.
	•	Row 9's 10-digit phone was transcribed correctly — the source itself is invalid. The 11-digit regex validator catches what no model could. Model and validators bracket each other, the same principle as the reporting pipeline.
	•	Shipped artifacts: attendance_sheet_sample.jpg · extraction_prompt.txt · extraction_output.json (labeled simulated) · validate_extraction.py · review_flags.json · review_ui.html (side-by-side reviewer with flag-visit lock) · run_extraction.py (live client with OpenCV pre-processing).

14. Risks and Technical Debt
Risk
Subsystem
Mitigation
Residual
Platform API contract confirmed late
Both
The Middleware's adapter isolates the pipeline behind a stub; the Platform's public API spec is prioritized as the seam contract
Rework confined to the adapter implementation
Handwriting extraction accuracy on real sheets
Platform
Pre-build benchmark on 20–30 real sheets; pre-processing; review UI optimized for fast correction; feature optional per instance
ROI varies by sheet quality; manual entry remains
Small-model Hausa prose quality
Platform
Model selection benchmark includes Hausa; English fallback; human edit loop
Heavier editing in Hausa initially
Device diversity (low-end Android)
Platform
API 26 floor; performance budget on 2 GB devices in CI; lazy media everywhere
Very old devices excluded; procurement guidance provided
Metadata auto-generation creates noisy DHIS2 elements
Middleware
Naming convention + auto_generated flag; manual override table
Periodic cleanup pass in early operation
Tracker matching-key collisions
Middleware
Key defined in discovery; ambiguous matches routed to reconciliation, never auto-merged
Quality depends on source consistency
DHIS2 API version drift
Middleware
Pre-submission validation against live metadata catches most incompatibilities
Some upgrades may need an adapter update
Rendering-contract drift (Flutter vs web preview)
Platform
Versioned contract + golden-corpus conformance tests in CI
Low
Operators skipping backups
Both
Backups on by default; /healthz exposes last-backup age; restore drill documented
Cannot force ops discipline remotely — accepted with self-hosting
Catalogue divergence across instances
Both
Versioned catalogue and mapping-convention releases; import/diff tooling; eHA as steward
Community process, not a technical control
Deliberate debt, both sides: no iOS client, no CRDT sync, no search engine, no Kubernetes manifests, no multi-tenant control plane, no bidirectional DHIS2 sync — each excluded by an ADR with a recorded revisit condition, so the debt is chosen, visible, and priced.

15. Glossary
Term
Meaning
CoMM-R
eHealth Africa's Community Mobilization, Monitoring and Reporting framework: 3 blocks, 32 tools, 4 DACR phases.
DACR phases
Entry → Planning → Implementation → Transition.
CSO
Civil Society Organization — the organization type whose field workers capture mobilization and monitoring data; the Platform's primary capture actor.
Platform
Subsystem 1: the SMART CoMM-R toolkit system — mobile, web, API, optional local AI.
Integration Middleware
Subsystem 2: the pipeline publishing Platform reporting data into DHIS2 and reconciling metadata.
Tool
A standardized form or workflow; in the Platform, a versioned schema document.
Facts document
The deterministic, SQL-computed figures an AI draft is permitted to narrate.
Outbox
Append-only on-device queue of records awaiting push.
Idempotency key
device_id + batch number (Platform sync); source submission ID dedup (Middleware fetch) — exactly-once in effect.
Rendering contract
Versioned specification mapping schema constructs to widget behaviour, shared by mobile and web preview.
Mapping catalogue
Versioned crosswalk between DHIS2 elements and Platform fields.
Metadata version
A versioned snapshot of DHIS2/Platform metadata, classified breaking or non-breaking against its predecessor.
Staging
The Middleware's durable PostgreSQL layer holding raw and transformed records between fetch and publish.
Reconciliation queue
Records DHIS2 rejected or flagged, surfaced for human review — never dropped.
Adapter interface
The abstraction the pipeline is built against for Platform access; a stub until the API contract is confirmed.
Aggregate / Tracker payload
dataValueSets-shaped vs TEI+enrollment+events-shaped DHIS2 submissions.
Tier A / Tier B
Optional Platform AI profiles: text drafting / plus vision extraction.
Instance
One organization's deployment of a subsystem; one Middleware instance links one Platform to one DHIS2.
