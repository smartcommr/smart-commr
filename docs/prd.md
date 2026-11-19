# SMART CoMM-R — Product Requirements Document

**Document:** PRD v1.0
**Product:** SMART CoMM-R Platform (Web + Mobile) and the DHIS2 Integration seam
**Date:** 27 August 2026
**Prepared for:** eHealth Africa / SMART CoMM-R programme
**Prepared by:** Autopsies Forensic Consult Ltd — Engineering
**Status:** Derived from the delivered v1.2 requirement set; describes the product as specified **and as built**

**Source documents (authoritative; this PRD derives from them and does not supersede them)**

| Ref | Document | Version | Role |
|-----|----------|---------|------|
| SRD-W | `docs/srd/srd_web.md` | v1.1 | Web requirement source of truth (`W-SYS`, `W-MOBnn`, `W-MON`, `W-BE`, `W-UI`, `W-NFR`) |
| SRD-M | `docs/srd/srd_mobile.md` | v1.1 | Mobile (Flutter) requirements (`M-SYS`, `M-MOBnn`, `M-UI`, `M-DATA`, `M-NFR`) |
| ADD-REP | `docs/srd/srd_addendum_reporting.md` | v1.2 | Reporting component (`W-REP`, `M-REP`, `FR-W-07x`, `FR-M-05x`) |
| FRD-W | `docs/srd/frd_web.md` | v1.1 | Web use-case flows (`FR-W-nnn`) |
| FRD-M | `docs/srd/frd_mobile.md` | v1.1 | Mobile use-case flows (`FR-M-nnn`) |
| SAD | `docs/srd/architecture.md` | v1.0 | Governing architecture, ADRs (`P-ADR`, `I-ADR`), quality scenarios (`P-QA`, `I-QA`) |
| — | `docs/sync-contract-v1.md` | v1 (+§7.1–7.9) | Frozen mobile sync contract |
| — | `docs/integration-contract-v1.md` | v1 | Frozen DHIS2 middleware seam contract |
| — | `docs/rendering-contract-v1.md` | v1 | Form rendering contract the Flutter app renders from |

---

## Table of contents

1. [Purpose and audience](#1-purpose-and-audience)
2. [Product overview](#2-product-overview)
3. [Goals and success metrics](#3-goals-and-success-metrics)
4. [Users, roles and permissions](#4-users-roles-and-permissions)
5. [Scope](#5-scope)
6. [Product principles](#6-product-principles)
7. [System context and architecture summary](#7-system-context-and-architecture-summary)
8. [Feature specification](#8-feature-specification)
9. [Data model](#9-data-model)
10. [API surface](#10-api-surface)
11. [Experience requirements](#11-experience-requirements)
12. [Non-functional requirements](#12-non-functional-requirements)
13. [Delivery status](#13-delivery-status)
14. [Assumptions, open items and risks](#14-assumptions-open-items-and-risks)
15. [Traceability](#15-traceability)
16. [Glossary](#16-glossary)

---

## 1. Purpose and audience

This PRD states **what the SMART CoMM-R product does, for whom, and on what terms**. It sits between the architecture (which decides *how*) and the SRD/FRD pair (which pin *every field and every flow*). It is written for four readers:

- **eHealth Africa programme and technical leads**, who must be able to accept or challenge the product's behaviour without reading a 1,600-line SRD.
- **The delivery teams** (web/backend in this repository; Flutter in the mobile repository; the separate DHIS2 middleware team), for whom this is the shared statement of intent and the map to the binding contracts.
- **Pilot and operations owners**, who need the roles, the gates, the deployment shape, and the open items in one place.
- **Future maintainers and open-source contributors** of an Apache-2.0 codebase.

Where this PRD and an SRD requirement appear to disagree, **the SRD wins** and this document is wrong; every feature below cites the requirement IDs that govern it so the check is cheap.

---

## 2. Product overview

### 2.1 The problem

eHealth Africa's **CoMM-R framework** (Community Mobilization, Monitoring and Reporting) is a mature, paper-based methodology for community mobilization work in Nigeria: a catalogue of ~32 structured tools spanning four DACR phases — **Entry, Planning, Implementation, Transition** — used by CSO field workers, supervisors and programme managers.

Today those tools are Excel workbooks and printed forms. The consequences are ordinary and expensive:

- **Field capture is paper.** A community mapping sheet filled under a tree is re-keyed days later, or lost.
- **Analysis is manual.** Needs are prioritized by argument rather than by a repeatable score; the stakeholder influence–interest matrix is drawn by hand.
- **Aggregation is a re-typing exercise.** Weekly and monthly narrative reports restate numbers a human copied from other sheets, with no way to trace a figure back to the visit that produced it.
- **Nothing reaches DHIS2 without a person in the loop** re-entering it.
- **Quality is enforced by cleanup**, after the fact, rather than by construction.

### 2.2 The product

SMART CoMM-R digitizes the framework end to end, as a **self-hostable, single-tenant, Apache-2.0 platform**:

- an **offline-first Android application** (Flutter) through which field workers and supervisors capture the field tools, entirely without signal;
- a **web application** (Django 5 + React 18 SPA) for review, planning, living trackers, dashboards, reference-data administration, report authoring and exports;
- a **public machine API and webhook seam** through which a separate DHIS2 Integration Middleware carries approved data into DHIS2;
- an **optional, on-instance AI tier** that drafts report prose from a facts document and transcribes photographed attendance sheets — never authoritative, always human-confirmed, and entirely absent when disabled.

### 2.3 What makes it different

| Property | What it means in the product |
|---|---|
| **Offline is the default state, not an error** | The handset never says "you are offline." Capture writes locally first; sync is a background concern. Three days offline and two battery deaths lose nothing. |
| **Forms are configuration, not code** | A tool is a versioned schema document. eHA changes a column; nobody ships an app release or runs a migration. |
| **Only approved data is official** | Dashboards, exports, prefill and the DHIS2 feed compute from **approved** records only. Unreviewed data lives in a clearly labelled operational pool. |
| **Provenance is a product feature** | Any number on any dashboard or in any approved report traces to its contributing approved records in under five minutes. |
| **Sovereignty** | Nothing leaves the instance except to operator-configured endpoints. All AI inference runs on the instance. No third-party telemetry SDKs anywhere. |
| **AI is a tier, never a dependency** | `AI_TIER=none` is the default and a supported configuration: the AI affordances vanish and nothing else changes. |

---

## 3. Goals and success metrics

Inherited verbatim from SAD §1.4 (`P-QA-*`), and the acceptance targets of `W-NFR-*` / `M-NFR-*`.

| # | Goal | Measurable success criterion | Governing ID |
|---|------|------------------------------|--------------|
| G1 | **Field usability** | A first-time CSO field worker completes a household-visit-class form unaided within 10 minutes of handover; ≥ 90% unaided task success in pilot | P-QA-4, M-NFR-003 |
| G2 | **Offline durability** | Zero records lost and zero duplicates across a 3-day offline stretch including forced restarts and two battery deaths | P-QA-1, M-NFR-001 |
| G3 | **Extensibility without release** | A new or changed form ships as configuration: 0 app releases, 0 migrations, historical data intact | P-QA-5, W-SYS-013 |
| G4 | **Auditability** | Any approved report figure or dashboard number traces to its source submission, review actions and capturing device in ≤ 5 minutes | P-QA-7, W-NFR-006 |
| G5 | **Deployability** | A working instance from clean volumes in under one day via Docker Compose, TLS automatic | P-QA-3, W-NFR-008 |
| G6 | **Sovereignty** | No data egress except to operator-configured endpoints; all inference on-instance | P-QA-6, SAD §9.7 |
| G7 | **Trustworthy AI** | No machine-generated number or name enters an approved report or the database without deterministic validation and explicit human confirmation | SAD §7.3, §13; W-REP-003 |
| G8 | **Performance at scale** | List endpoints p95 < 500 ms at 10k rows; dashboard aggregates p95 < 1.5 s; initial SPA bundle < 300 KB gz | W-NFR-001 |
| G9 | **Sync burst tolerance** | 500 devices syncing within the same hour after an outage lifts, without web degradation beyond 2× latency | P-QA-8, W-NFR-002 |
| G10 | **Accessibility & language** | WCAG 2.1 AA on all capture and review screens; Hausa-first mobile UI; bilingual reference-data labels | W-NFR-004/005, M-SYS-040 |

---

## 4. Users, roles and permissions

### 4.1 Personas

**Amina — Field Worker (CSO).** Secondary-school education, walking between compounds in 38 °C heat, no signal, phone in one hand. She maps communities, identifies stakeholders, maps resources, runs needs assessments and the prioritization wizard, builds problem trees, adds an activity to a community's action plan, captures attendance at the venue, updates the status of activities she is responsible for, and — during a campaign — tallies house-to-house visits. She never sees a dashboard. **The single design driver for the entire mobile product is whether it works for her.**

**Ibrahim — Supervisor / Monitor.** Screens mobilizers against the core-competency tool, runs supervision visits against 13 fixed focus areas, drafts DIP micro-plans, and — the job that matters most — works the **review queue**: approve, reject with a reason code, or request a redo. Nothing he has not approved reaches a dashboard.

**Ngozi — Programme Manager.** Owns projects and their declared state coverage, assigns people to projects, authors the seven web plan tools on a spreadsheet-like grid, runs the living trackers, approves DIPs, authors and signs off narrative reports, and reads the dashboards.

**Tunde — Instance Super Admin.** Completes the Government Recognition onboarding gate on first login, curates reference data (52 option lists plus the geo hierarchy and registries), defines roles as permission bundles, issues integration tokens and webhooks, and reads the Audit Explorer.

**A donor / observer.** Read-only dashboards. **PII-free by construction** — donor serializers structurally cannot emit PII; this is exclusion at the serializer, not hiding in the UI (`W-SYS-004`).

**The DHIS2 Integration Middleware** — a machine, not a person. Authenticates exactly as any external consumer would: a scoped API token through the reverse proxy. No database access, no internal network privilege.

### 4.2 Permission catalogue

Roles are **editable bundles of permission codes**, not fixed job titles (`W-SYS-002`). Permissions are checked at the **service layer**, never only in views, so every entry path — web, mobile sync, public API, admin — passes the same gate.

| Code | Grants |
|------|--------|
| `manage_users` | Invite/edit users, assign roles, assign projects |
| `manage_roles` | Define roles as permission bundles |
| `manage_reference_data` | Geo hierarchy, registries, option lists, CSV import |
| `manage_organization` | Government Recognition / organization profile |
| `manage_projects` | Project CRUD incl. declared state coverage |
| `manage_forms` | Publish form schema versions; scoring weight sets |
| `manage_tor` | Edit the Terms of Reference document |
| `edit_community_mapping` | Edit a mapped community on web |
| `review_submissions` | Work the review queue (approve / reject / redo) |
| `manage_monitoring` | Living trackers, supervision visits, attendance, dissemination |
| `manage_reports` | Author narrative reports in the Reports Studio |
| `approve_reports` | Sign off / approve a report instance |
| `manage_payments` | REP-03 payment sheets — financial PII; unmask account numbers; the only permission that may export a sheet |
| `manage_integrations` | Issue/rotate/revoke machine tokens and webhooks |
| `view_dashboards` | Dashboards and drill-downs |
| `view_pii` | See personal information in lists and exports |
| `view_audit` | Audit Explorer |

**Two orthogonal scoping mechanisms, deliberately different:**

- **Geo-scoped assignments** (state/LGA/ward) *narrow* list queries and review queues, and are **permissive when absent** (`W-SYS-002`).
- **Project assignment** is *membership*, and **denies when absent** (`W-SYS-024/025`). A login carrying a `device_id` is refused `NO_PROJECT_ASSIGNED` unless the account holds at least one project assignment — superusers included, because the check asks *which project a capture belongs to*, which privilege does not answer. The same check runs on refresh, so withdrawing an assignment ends the handset session at the next token rotation. **Web sign-in is unaffected by design.**

### 4.3 Actor–function matrix

| Function group | Super Admin | Prog. Manager | Supervisor | Field (web) | Donor |
|---|---|---|---|---|---|
| Onboarding / Org profile | Full | Read | Read | Read | — |
| Reference data | Full | Read | Read | Read | — |
| Projects & assignment | Full | Full | Read (scope) | Read (scope) | — |
| Communities & registers | Full | Full | Edit (scope) | Own records | — |
| Plan tools (MOB-08, 14–19) | Full | Full | Contribute | — | — |
| DIP planner | Full | Full (approve) | Draft/submit | — | — |
| Living trackers (MON-01/03/05) | Full | Full | Row updates | Own rows (mobile) | — |
| Review queues | Full | Full | Own scope | — | — |
| Reports Studio | Full | Full | — | — | — |
| Payment sheets | `manage_payments` only | Masked read with `manage_reports` | — | — | — |
| Dashboards | Full | Full | Scope | Scope | PII-free |
| Exports | Full | Full | Scope | Own | PII-free |

---

## 5. Scope

### 5.1 In scope — this repository (the Platform)

- **Django 5 modular monolith backend** (15 modules, import-linter-enforced boundaries) + **React 18/TypeScript SPA** served by Django.
- The complete **Mobilization** component: 19 tools (MOB-01 … MOB-19).
- The complete **Monitoring** component: 5 tools (MON-01 … MON-05), including the living-tracker behaviour class.
- The complete **Reporting** component: 4 narrative templates (REP-01, 02, 04, 05), the payment sheet (REP-03), and the two campaign-execution capture tools (REP-06, REP-07).
- **System capabilities**: identity/RBAC/audit, reference data, organization profile, projects & communities, forms engine, review workflow, media, exports, dashboards.
- The **mobile sync API** — the frozen contract the Flutter app is built against.
- The **platform side of the DHIS2 seam**: scoped tokens, approved-only public read API, signed webhooks, form-definition replication receive.
- The **optional AI tier**: Tier A (facts-grounded report drafting), Tier B (attendance sheet vision extraction).

### 5.2 In scope — separate repositories

- **The Flutter mobile application.** Specified by SRD-M/FRD-M; built against `docs/sync-contract-v1.md` and `docs/rendering-contract-v1.md`, and against the golden fixture corpora shared verbatim from this repository (scoring, campaign cross-checks, rendering).

### 5.3 Explicitly out of scope

- **The DHIS2 Integration Middleware itself** — a separate FastAPI subsystem with its own repository, deployment and ADR register (SAD §6.5–6.6). This repository builds only the seam it connects to.
- **Multi-tenancy.** One instance per organization (`P-ADR-002`). An organization with multiple DHIS2 targets runs multiple middleware instances.
- **A SaaS/managed platform offering.** The Platform is self-hosted-only by design.
- **Continuous location tracking of any person** — a deliberate line for mobilizer safety (SAD §9.5). Geo-points are captured at submission moments only.
- **Bidirectional reporting data flow.** Reporting data moves Platform → Middleware → DHIS2, never back. The one reverse write is versioned form-definition replication, structurally incapable of carrying reporting values (`I-ADR-002`).
- **Third-party analytics, crash-reporting or advertising SDKs**, anywhere.

---

## 6. Product principles

These are the rules a feature must not violate. They are the shortest useful summary of the ADRs.

**P1 — Offline-forever on the handset.** Every capture writes locally first. Token expiry never blocks local work; authentication is a sync concern. After one online first-login at device issuance, all subsequent access is verified locally against the platform keystore. A revoked account keeps its queued work encrypted until an admin decides — never silently discarded.

**P2 — Configuration over code.** Tools are versioned schema documents; option lists are data; scoring weights are a versioned instance setting. A published schema is **never mutated** — you publish a new version. Option item **codes are immutable once referenced**; labels, translations and order are editable forever, so history always resolves.

**P3 — The review gate is the boundary between operational and official.** `captured → queued → synced → under_review → approved | rejected | redo_requested`, plus `superseded` for a correction a device sent before review began. Only `approved` records feed dashboards, exports, prefill and DHIS2.

**P4 — Services are the public interface.** All business logic lives in a module's `services.py`, which checks permissions itself. Endpoints are thin. Cross-module `models` imports are forbidden and CI-enforced.

**P5 — Nothing fails silently.** A rejected record surfaces to a human with a plain-language reason and a one-tap fix-and-resubmit. A failed webhook is logged and retried; it can never roll back an approval. A failed export is audited with its reason, and partial files are never served.

**P6 — Deterministic before, and after, any model.** AI output is bracketed by validators on both sides: strict-JSON extraction with per-cell confidence, deterministic checks, a mandatory side-by-side human review, and a numeric post-check that refuses any numeral in approved prose that does not exist in the facts document.

**P7 — The paper never states what the screen withheld.** Every export honours exactly the permission gate its on-screen equivalent honours.

---

## 7. System context and architecture summary

### 7.1 Context

```
   Field Worker / Supervisor            Manager / Admin / Donor
        (Android, offline)                  (browser)
              │                                  │
     sync API │ (3 pull streams, batched push)   │ REST + generated TS client
              ▼                                  ▼
   ┌──────────────────────────────────────────────────────────┐
   │  SMART CoMM-R PLATFORM  (single tenant, self-hosted)     │
   │  Django 5 modular monolith · React SPA · Celery/Redis    │
   │  PostgreSQL 16 (relational spine + schema-bound JSONB)   │
   │  MinIO (media via ≤15-min signed URLs)                   │
   │  [optional] Ollama sidecar — Tier A text, Tier B vision  │
   └──────────────────────────────────────────────────────────┘
              │ /api/v1/public/*  (scoped token)   │ signed webhooks
              ▼                                    ▼
   ┌──────────────────────────────────┐    operator-configured
   │  DHIS2 Integration Middleware    │───▶  DHIS2
   │  (separate repo, FastAPI)        │
   └──────────────────────────────────┘
```

### 7.2 Backend module layers

Import-linter contracts (in `pyproject.toml`) enforce this ordering; `make lint-imports` must pass before any phase completes (`W-BE-001`).

```
audit                                 ← importable by everything
identity                              ← authorize() consumed by every module
refdata | media_svc
ai_gateway                            ← optional AI tier; callers call DOWN into it
organization | projects
forms_engine                          ← versioned form schemas + validation
workflow                              ← validates submissions via forms_engine
mobilization
monitoring                            ← living trackers; consumes mobilization for prefill
syncapi | reporting
integration                           ← topmost: the outward machine seam; nothing imports it
```

Three placements carry product meaning:

- **`identity` sits low** so every higher module's service can call `authorize()`. It therefore never imports `refdata` — geo-scope assignments hold soft UUID references, not FKs.
- **`ai_gateway` sits low on purpose.** `reporting` and `monitoring` call **down** into it, so the gateway cannot import them, cannot learn what a report or an attendance sheet *is*, and cannot write a draft or a transcription anywhere. It records output on a job; the caller collects it. Only the gateway may import `ai_gateway.client/.prompts/.vision/.tables`.
- **`integration` is topmost and nothing imports it.** Approval events reach it through `common/events.py`, an in-process bus: lower modules `publish()` a name and a dict; `IntegrationConfig.ready()` subscribes; `publish()` swallows subscriber failures **so a dead webhook endpoint can never roll back an approval**.

### 7.3 Data modeling rule

Hybrid (SRD-W §5.2, `P-ADR-010`): identity/anchor/query fields — community FK, status, dates — are **relational columns**; variable grid and form content is **JSONB validated against a versioned schema**. Grid-style plan rows are schema-validated JSONB, so eHA adjusting a column is a schema publication, not a migration.

### 7.4 Deployment shape

| Profile | Enables | Hardware floor |
|---|---|---|
| `core` | Everything except AI | 2 vCPU · 4 GB RAM · 40 GB SSD |
| `core + ai` (Tier A) | Report drafting (7–9B text model, Q4 GGUF) | + 8 GB RAM; CPU ≈ minutes/draft, entry GPU ≈ seconds |
| `core + ai` (Tier B) | Adds vision extraction | + 12 GB RAM total for AI; GPU recommended |

The production edge is **Caddy** (SAD's documented default): automatic TLS from `DOMAIN` + `ACME_EMAIL`, no Docker socket on an internet-facing container holding health PII, no post-issuance config edit. nginx + certbot remain available behind `--profile nginx-edge`.

> **A deployment needs two DNS names.** Media is PUT/GET directly between browser and MinIO over signed URLs (`P-ADR-008`), so object storage must be browser-reachable over TLS on a name whose certificate is valid — and it must be a **subdomain**, because SigV4 covers the whole URI and a path rewrite invalidates the signature.

---

## 8. Feature specification

Fifteen epics. Each states its purpose, the user stories it serves, the governing requirement IDs, the behaviour that is *product-visible* (not implementation detail), and its acceptance criteria. Field-level contracts are **not** restated here — SRD-W §3 and ADD-REP §2–3 are authoritative and every epic cites them.

Status legend: **✅ Delivered** — implemented, tested, and its build phase closed.

---

### E1 — Identity, RBAC, sessions and audit spine ✅

**Purpose.** One gate that every entry path passes, and an append-only record of everything that happened.

**Governs:** `W-SYS-001`, `W-SYS-002`, `W-SYS-003`, `W-SYS-004`, `W-SYS-024`, `W-SYS-025`, `W-SYS-041`, `W-BE-002`, `M-SYS-001..007`, `FR-W-001..003`, `FR-W-023`, `FR-M-001..003`.

**User stories**
- *As any user*, I sign in and the navigation I see is the navigation I am allowed to use.
- *As a Super Admin*, I define a role as a bundle of permissions, so eHA's finance officer can have a purpose-made role at runtime without a redeploy.
- *As a Super Admin*, I assign a person to projects, and the dialog tells me before I save that unticking everything means this person cannot sign in on the mobile app.
- *As an auditor*, I can start from any number and reach the records and people behind it.

**Behaviour**

| Area | Requirement |
|---|---|
| Sessions | Short-lived access JWT (15 min) + rotating refresh in an httpOnly cookie. The access token lives **in memory** on the web client — which is why a protected file is never downloaded with a plain `<a href>`. |
| Lockout | Account locks after 10 failed attempts; 30-minute cooldown or admin unlock; every lockout audited. |
| Password reset | Identical response whether or not the account exists (no enumeration); single-use 30-minute token; min 10 chars, zxcvbn ≥ 3; **all refresh tokens for the account revoked**. |
| Authorization | Checked in `services.py` via `identity.services.authorize()`, never only in views. |
| Donor isolation | Donor sessions/tokens **structurally cannot request PII** — serializer-level exclusion. |
| Onboarding gate | On first authenticated load of a fresh instance, the Super Admin is routed to Government Recognition and cannot navigate elsewhere until `org_name` is saved. Everything else is optional. |
| Mobile precondition | Login with a `device_id` and no project assignment → `NO_PROJECT_ASSIGNED`, with a message naming the remedy (ask a supervisor). Not a lockout, not a password problem — the copy must not suggest either. |
| Audit | Append-only on every write, review action, export and login. Events carry payload hashes rather than duplicating payloads that live in versioned tables. Audit Explorer for admins. |
| Identity of every row | UUIDv7 primary key, `created_at`, `updated_at`, `created_by` — on every table. |

**Acceptance**
- A permission removed from a role takes effect on the next request, on every entry path, without a redeploy.
- A donor export contains no PII column, verified by construction rather than inspection.
- Withdrawing a project assignment ends the handset session at the next token rotation, not at the end of the refresh lifetime.
- Any dashboard figure → its contributing approved records in ≤ 5 minutes via the Audit Explorer (`W-NFR-006`).

---

### E2 — Reference data ✅

**Purpose.** Every dropdown on both platforms is data an administrator owns, not a constant an engineer owns.

**Governs:** `W-SYS-010..014`, `M-SYS-011`, `FR-W-010`, `FR-W-011`. Seed inventory: SRD-W Appendix A (~52 lists).

**Registries.** Countries · States · LGAs · Wards · Settlements · Regulatory Authorities · External Organizations · Health Facilities · plus a generic **Option List** registry.

**Behaviour**
- **Two tables serve all vocabularies**: `OptionList` (one row per vocabulary) and `OptionItem` (its options). **Submissions store item codes, never labels**, so labels, translations and order are editable at any time without touching history.
- **Codes are immutable once referenced** by any submission — API-enforced, with the referenced-count shown inline: *"Code is locked — 340 submissions reference it. Edit the label instead."*
- **Delete means deactivate** when referenced: hidden from new capture, resolvable forever. Hard delete only when referenced-count is 0.
- **`is_system` items are relabel-only** and cannot be deactivated — these are the scoring- and quadrant-critical values (sanitation ladder, impact levels, influence/interest). Blocked with the reason: *"This value is used by scoring/derivation logic."*
- Every entry carries `code`, `name_en`, `name_ha` (optional), `active`, `sort_order`.
- **Geo hierarchy integrity** State → LGA → Ward → Settlement is cascade-enforced; **bulk CSV import runs a dry-run first**, reporting adds/updates/conflicts/row errors in a preview table before anything is applied, in one transaction, with the file hash audited.
- Every change **emits a reference-stream delta** (cursor bump), so handsets converge on the next sync and pickers stay offline-complete.

**Acceptance**
- An administrator relabels an option and every historical record still resolves; no redeploy, no migration.
- A CSV with an unknown parent applies nothing and downloads a row-level error report.
- Nigeria's states and LGAs are seeded at install; wards and settlements arrive via the CSV path.

---

### E3 — Organization profile, Government Recognition (MOB-03) and ToR (MOB-01) ✅

**Purpose.** The instance knows who it belongs to, and can prove it.

**Governs:** `W-MOB03-010..050`, `W-MOB01-010..040`, `W-BE-014`, `W-SYS-003`, `M-MOB03-010`, `FR-W-003`.

**Behaviour**
- **MOB-03 is web-only** and is the onboarding gate. **Only `org_name` is mandatory**; the other 17 elements are supplied progressively.
- **Compliance = supplied elements / 18**, shown as a progress bar with a per-element checklist and *"Provide now"* actions. Recomputed by `CompletionService` on every element save.
- Every element with a **Means of Verification** supports document upload to MinIO via signed URL. If an upload fails, the element still saves — the FileDrop offers retry with the reason, and the element counts as supplied per its own definition.
- **Mobile receives the same profile, read-only**, over the reference stream.
- **MOB-01 ToR** is a versioned, web-owned document with one active version per organization: rendered in its printed layout, edited behind `manage_tor`, exported to PDF with organization letterhead and logo, full version history retained, every edit audited.

**Acceptance**
- A fresh instance blocks all navigation until an organization name exists, then unblocks immediately.
- The compliance bar and the checklist never disagree.

---

### E4 — Projects, communities and the community hub ✅

**Purpose.** The community is *the anchor entity*. Stakeholders, resources, assessments, problems, plans, trackers and reports all reference it.

**Governs:** `W-SYS-020..026`, `W-MOB04-010..050`, `W-DASH-020`, `FR-W-020..022`, `FR-W-072`, `M-MOB04-010..030`, `M-SYS-010`.

**Project**
- Name, programme type, start/end dates, status, and **the states it covers — at least one** (`W-SYS-023`). A project covering nowhere accepts no communities at all: **fail closed**.
- A community may only be mapped into a project whose declared states include the community's state — enforced in the service on web CRUD **and at sync ingest**, so a field worker learns of the mistake *while still holding the handset*.
- **Narrowing the state set later is permitted** even where communities already sit outside it: those records stand, only new mapping is constrained, and the response reports how many now fall outside scope so the UI can say so.
- **Approval is never blocked by scope** — an out-of-scope materialization is recorded and flagged.
- A user is assigned to zero or more projects; `PUT` replaces the whole set (a partial set would silently unassign the rest). The assigned set, with each project's states, is published to the session at `/auth/token` and `/auth/me` and to the handset on the reference stream.

**Community**
- Created by MOB-04 capture (mobile) or permission-gated web entry. Card list shows settlement, ward/LGA, population, accessibility badge, mapped-by and sync status.
- **Duplicate guard**: warns when the same settlement+ward is already mapped in the project — on both platforms, offline included.
- **Deferred community references (`W-SYS-026`)** — a product-critical behaviour discovered in the field. A handset names a community by the `client_uuid` it minted at capture, and a `Community` row exists only once its MOB-04 is *approved*. So a submission whose `community` names an **unmaterialized MOB-04 held on this instance** is **accepted with a null anchor and deferred**, not refused; the `client_uuid` stays untouched in the payload and the record is anchored automatically the moment the community is materialized. A `community` value matching *no* submission on record is a genuinely dangling reference and is still refused. The back-fill never re-anchors an already-anchored submission, never anchors the source MOB-04 to its own community, and **can never block an approval** — `projects` publishes `community.materialized`, `workflow` subscribes, and a failure there is logged and skipped.
  > *Why this exists:* mapping a community and assessing it in the same offline visit was unfileable. Both records pushed together; the MOB-04 was accepted and the assessment naming it was refused `UNKNOWN_REFERENCE`, which neither a retry nor the worker could fix. It cost a completed needs assessment.

**The community hub (`W-SYS-021`)** — **one tab per CoMM-R component**, and **tabs are routes, not view state**: every tool has its own URL, a section's index redirects to its first tool, and `/communities/:id` redirects to Community Profile.

```
/communities/:id
 ├─ profile          Community Profile — the whole MOB-04 record + at-a-glance roll-up
 ├─ mobilization/    stakeholders · matrix · resources · needs · problems · plans
 ├─ monitoring/      implementation · transition · supervision · attendance · payments
 ├─ reports
 └─ activity
```

**Community profile document (`W-MOB04-050`, `FR-W-072`).** The record exported as **PDF or Word** (`?format=pdf|docx`), letterhead-branded, plus an at-a-glance roll-up of the linked tools — stakeholders, resources functional vs not, needs assessed/prioritized, problem tools, plans finalized — computed from **approved records only** and behind **the same gate as the on-screen chips**, so the document can never state what the screen withheld. Every export audited.

**Acceptance**
- An unreviewed community renders its hub with an "Awaiting review" banner and plan tools disabled.
- A community mapped and assessed in one offline visit files successfully, and the assessment anchors itself when the mapping is approved.
- A caller who may not see the roll-up gets a document without the roll-up section, not a refused export.

---

### E5 — Forms engine and the review workflow ✅

**Purpose.** A tool is a versioned schema document; a submission is a payload bound to the version it was captured against; a supervisor decides what becomes official.

**Governs:** `P-ADR-004`, SAD §7.2/§7.5, `W-SYS-040`, `W-SYS-022`, `FR-W-040`, `M-DATA-003`, sync contract §4/§7.6, `docs/rendering-contract-v1.md`.

**Forms engine**
- Schemas are versioned and **published, never mutated**. In-flight drafts keep their version; new captures get the new one.
- A schema carries bilingual labels, pictogram and voice-help references, validation and workflow hints — the Flutter app *renders from it* against `docs/rendering-contract-v1.md`, pinned by a golden corpus (`modules/forms_engine/tests/golden/rendering/`).
- **One validation contract, two enforcers**: zod schemas generated from the field contracts drive client validation; DRF serializers enforce identically server-side. **The server is authoritative.** Errors are field-addressed.
- Enum values validate against **active** OptionItems at write time, with a leniency rule: codes active at `captured_at` are accepted for synced submissions.

**Review workflow**
- State machine: `captured → queued → synced → under_review → approved | rejected | redo_requested`, plus `superseded`.
- Queues are **scope-filtered** to the reviewer, oldest first by default. The detail view is a sectioned read of the payload, the geotag on a mini-map **with its accuracy**, media inline, and validation flags surfaced.
- **Reject and Request-redo require a reason code and text.** The decision flows back to the capturing device on the inbox stream.
- **Bulk approve is allowed only for submissions with zero flags. Bulk reject is never allowed** — reasons must be individual.
- **`superseded` is not a verdict.** A device may correct its own record before review begins; the retired record is stamped `SUPERSEDED_BY_CORRECTION` and must never read as a rejection in a queue, an export or an audit trail. The window closes when a supervisor **claims** the record, not when it is approved, so a reviewer never has a record change under their hands.

**Acceptance**
- A published schema cannot be mutated; the attempt is refused.
- A rejected record reaches the device with the supervisor's reason and one-tap fix-and-resubmit.
- Nothing that is not `approved` appears in any dashboard, export, prefill query or DHIS2 feed.

---

### E6 — Mobile sync ✅

**Purpose.** The frozen contract that makes offline-first real. Specified once, versioned, and shared with the Flutter team as `docs/sync-contract-v1.md`.

**Governs:** SAD §7.1, `M-SYS-020..022`, `M-DATA-001..005`, `P-QA-1`, `P-QA-8`, `FR-M-020`.

**Behaviour**
- **Push**: `POST /api/v1/sync/batch`, batches of **≤ 200 records**, `Idempotency-Key = device_id + batch_no`, per-record results (server_id mapping; rejection reasons stored). Ordered by device `seq`, and cross-references are ordered so the referent has the lower `seq`.
- **Three cursored pull streams**: `schemas` (form definitions), `reference` (option lists, geo, scoring weights, **and the assigned projects with the states each covers** — §7.8), `inbox` (review outcomes, DIP schedule, tracker rows, wipe instructions).
- **Server-authoritative time.** UUIDv7 client identity throughout.
- **Additive extensions only** (§7.1–7.9): new `tool_codes` need zero contract change; living-tracker row deltas (`mon01_row_update`) are idempotent per `(row_id, row_version)`; campaign cross-checks reject on ingest with the same codes the device enforces; `supersedes` handles pre-approval corrections; attendance-sheet photographs go **outside the sync batch** (`POST /api/v1/attendance-sheets`) because a sheet is *evidence*, not a form answer.
- **Media**: signed URL per attempt, bounded retry, Wi-Fi/charging preference, ≤ 500 MB device budget with confirmed-upload pruning. *Note:* "resumable chunks" was re-scoped — S3-compatible multipart requires every part but the last to be ≥ 5 MiB, so a ~200 KB photograph is a single part and multipart delivers no resumability at the sizes this system moves.
- **Storage budget** alerts at 80%; at 100% **only new media capture blocks — never form capture**.

**Acceptance (binding, from SRD-M §4.4)**
- `AC-M-SYS-020-A`: given airplane mode and a completed Community Mapping form, when the app is force-killed and the device rebooted, the submission exists as `queued` on next launch and syncs **exactly once** when connectivity returns (server: one row, one `client_uuid`).
- `AC-M-SYS-004-A`: given a completed first login and an access token expired > 24 h, opening the app in airplane mode and unlocking with the correct PIN reaches Home with full capture capability and no network error.
- 500 devices syncing in the same hour degrade web latency by no more than 2×.

---

### E7 — Mobilization component (MOB-01 … MOB-19) ✅

**Purpose.** The framework's Entry and Planning work, digitized tool by tool. Field contracts: **SRD-W §3 is authoritative.**

| Tool | Name | Platform split | Product-visible behaviour |
|---|---|---|---|
| MOB-01 | Terms of Reference | Web | Versioned document, printed layout, PDF with letterhead, `manage_tor` |
| MOB-02 | Core Competency Screening | **Both** | Mobile: 9-step wizard (sections A–I), resumable, per-step validation. Web: same form + summary cards (by qualification band, LGA, experience), filters, detail + PDF |
| MOB-03 | Government Recognition | Web | Onboarding gate; 18-element compliance; MOV uploads — see E3 |
| MOB-04 | Community Mapping | Mobile capture | **The anchor entity.** 7 sections; GPS with accuracy; duplicate guard; web list/detail/edit/review/exports; PDF+Word profile document |
| MOB-05 | Stakeholder Identification & Mapping | Mobile capture | **Quadrant auto-derives** from influence × interest; the reason prompt adapts per quadrant; engagement strategies multi-select; contact is an NG-validated phone number |
| MOB-06 | Influence–Interest Matrix | **Web visualization — no form** | 2×2 SVG, stakeholders plotted as chips with role tooltips, auto-populated; **server-rendered JPEG/PDF export** for fidelity; empty-state guidance |
| MOB-07 | Community Resource Mapping | Mobile capture | Repeatable resource rows; web list grouped by community; feeds MOB-15 auto-population |
| MOB-08 | Action Planning | **Web grid + one-activity field capture** | See below |
| MOB-09 | Community Needs Assessment | Mobile capture | Sections A–H; **deterministic deficit scoring** — see below |
| MOB-10 | Needs Prioritization | Mobile wizard | One need per screen, three large controls; ranked shortlist |
| MOB-11 | Problem Tree Analysis | Mobile capture | Vertical tree visual (effects canopy, trunk, roots); root causes auto-offer into MOB-12; web SVG render + PNG/PDF |
| MOB-12 | Community Problem Analysis | Mobile capture | Repeatable rows; root-causes auto-fill chips from the community's problem tree |
| MOB-13 | Detailed Implementation Plan (DIP) | Web planner + mobile read-only | See below |
| MOB-14 | Resource Mobilization Plan | Web grid | Objectives & stakeholders feed MOB-15 |
| MOB-15 | Advocacy & Resource Mobilization | Web grid | **Auto-populate pickers** pull distinct objectives/stakeholders from the community's MOB-14 |
| MOB-16 | Community Deployment Plan | Web grid | 15-column grid |
| MOB-17 | Communication & Dissemination Plan | Web grid | 13-column grid |
| MOB-18 | Program Transition Road Map | Web grid | Activities auto-suggest from MOB-08; **mini-Gantt strip per row** on detail |
| MOB-19 | Sustainability Readiness | Web fixed grid | **10 fixed areas**; readiness donut (Yes/Partly/No) on detail |

#### E7.1 — The needs deficit score (MOB-09)

The workbook asked for a dynamic priority suggestion. The product specifies it **deterministically**, so mobile and web compute **byte-identical** results:

```
sector_score(sector)  = Σ weight(indicator) × deficit(indicator)      — higher = greater need
normalized(sector)    = sector_score / max_possible(sector)           — rank sectors desc
```

Deficit is defined per answer class (Yes/No availability inverted where "Yes" is the problem; Functional/Non-functional; Reliable/Unreliable; the sanitation ladder 0 · .25 · .5 · .75 · 1; an improved-water-source test; a school-status share). Weights are **instance-configurable** in Settings → Scoring, with v1 defaults across HEALTH, WASH, EDUCATION, LIVELIHOOD, PROTECTION — and **every stored assessment records the weight-set version it used**.

The top sector is pre-selected as Priority 1. **A user override requires justification text**, and both the suggestion and the final ranking are stored.

*Product guarantee:* `ScoringService` is a pure function held to **100% branch coverage** (`W-NFR-007`), pinned by a golden fixture corpus at `modules/mobilization/tests/golden/` that is **shared verbatim with the mobile repository** (`AC-M-MOB09-A`: on-device results equal backend results byte-for-byte in JSON canonical form). Constants reach the handset over the reference stream.

#### E7.2 — Action planning, field contribution and stable row identity (MOB-08)

The plan is **authored on web** as a spreadsheet-like grid. Since the field-capture work landed, a handset may **add one activity to it** — the handset *contributes to* the plan, it does not author it.

- `mob08_activity` (mode `form`) is an ordinary capture: outbox, review gate, no second push channel, no local mirror table. A whole-grid capture would make the handset a second writer racing the web over the same rows.
- **On approval the activity is appended to the community's Action Plan, and the plan's publication status is not disturbed.** A FINAL plan gains a row and stays FINAL — approval is a stronger gate than a manager clicking Finalize, and de-finalizing would cut the community out of MON-01 seeding and MOB-18 prefill over one added activity. A community with no plan yet gets a DRAFT one.
- **`W-MOB08-050` — stable row identity.** Every plan row across **all seven** plan tools carries a server-minted `row_id`. It is *structural*: never a grid column, never exported, never declared in a row schema. It is the identity the living trackers link to (`source_link.plan_row_id`), **so renaming an activity no longer orphans its tracker row**. Duplicating a row mints a *new* identity — the copy is a new activity, and the original keeps whatever tracker row links to it.

#### E7.3 — Plan document semantics (`W-BE-016`, `FR-W-030`)

The seven web plan tools share one behaviour, and it is deliberately **document-level, not field-level**:

- The grid is written **wholesale**, so every save carries a plan-level `version` token. A mismatch is refused **`STALE_PLAN_VERSION` (409)** carrying the current server document to merge from. Plan documents are **not field-mergeable**; the editor re-bases on the server's rows and re-applies.
- **`finalize` is a one-way publish; `reopen` the one-way un-publish.** A save that sends neither leaves publication state untouched.
- **Autosave never changes publication state** and never strips a row's identity: it echoes each row's `row_id` and the document `version`.
- A write that leaves a plan FINAL must **re-validate its rows**, so a finalized plan can never hold rows that did not pass the gate.
- Save is **atomic**: row/column-addressed errors highlight the offending cells and nothing partial is saved.

#### E7.4 — DIP micro-planning (MOB-13)

The paper original is a dense NPHCDA micro-plan. The product decomposes it into **a per-team, per-round plan composed of Day Plans**, each holding settlement rows and place listings.

- **Planner UX**: left rail = days; main pane = day form; place listing as an editable grid tab; per-day validation (non-negative counts, end ≥ start, at least one day to submit).
- **Approval flow**: `draft → submitted → approved | changes_requested(→draft)`. Sign-offs (Team Supervisor, Group Supervisor, WFP) are recorded as **audited actions with user and timestamp — never signature images**. An approved DIP is immutable except through a new revision.
- **Mobile "My Schedule"** is read-only and offline-cached, delivered on the **inbox** stream (`dip_schedule`), not the reference stream, which carries only reference data.
- **The tally sheet was deferred here and delivered as REP-07** (E9) — it links back to the DIP day exactly as this tool anticipated.

**Acceptance for E7**
- Every MOB tool has list, detail, permission-gated edit, review and export surfaces on web; mobile-captured tools additionally have offline capture.
- MOB-15's picker shows *"No entries yet from Community Resource Mobilization Plan"* with a link when the source is empty, and still allows free text.
- The influence–interest matrix renders client-side as SVG and exports server-side, so screen and file agree.

---

### E8 — Monitoring component (MON-01 … MON-05) ✅

**Purpose.** The Implementation phase. Introduces **one genuinely new behaviour class**.

**Governs:** `W-MON-001`, `W-MON-002`, `W-MON-01-*`, `W-MON-02-*`, `W-MON-03-*`, `W-MON-04-*`, `W-MON04-100..120`, `W-MON-05-*`, `FR-W-060..062`, `M-MON01-*`, `M-MON02-*`, `M-MON04-*`.

#### E8.1 — The living tracker (`W-MON-001`)

Unlike one-shot submissions and unlike versioned plan documents, a **living tracker's rows are individually updatable after creation**. MON-01, MON-03 and MON-05 are living trackers.

- Rows carry **stable `row_id`s**; updates `PATCH` **individual rows**.
- **Every row update is audited with a field diff** (who / when / what), reachable from a per-row history icon.
- **There is no draft/current split** — the document is always live.
- **Concurrency is at row granularity** (a `row_version` token), so two users editing different rows never conflict. A stale version returns **409 with the current row**: *"Updated by <user> just now"* — the user re-applies or accepts.
- **On mobile**, a row update syncs as a **row-scoped delta** (`row_id` + `row_version` + changed fields only), idempotent per `(row_id, row_version)`. A stale version surfaces as needs-attention with the refreshed row shown.

#### E8.2 — Prefill-and-track (`W-MON-002`)

MON-01 seeds rows from **approved MOB-08 activities**; MON-03 seeds one row per **MOB-18 roadmap activity**. Both carry a **"Sync from plan"** action for activities the source plan gains after the tracker was created.

- **Matching is on the plan row's stable identity** (`source_link.plan_row_id`), **not its activity text** — so a renamed activity is *recognised*, not duplicated. Rows predating those ids are adopted on first sync.
- **Idempotent; never duplicates.** **Manager-invoked** (`manage_monitoring`), so the tracker never changes under the field team without someone asking.
- Seeded fields remain editable and the source link is stored, which is what makes plan-vs-actual views possible.
- Empty source → empty tracker with a guidance link to MOB-08 / MOB-18.

#### E8.3 — Tool behaviour

| Tool | Name | Behaviour |
|---|---|---|
| **MON-01** | Implementation Plan Tracker | Living tracker, web + mobile. Web: full grid editing, status roll-up chips on the hub. Mobile: field workers update status/comments on **assigned** activity rows offline. "Sync from action plan" seeds approved MOB-08 activities not yet tracked — **including one a field worker captured**. |
| **MON-02** | Monitoring & Supervision Checklist | **Not** a living tracker — a one-shot visit. **13 fixed focus areas**, each Done / Not done / N-A with observations and a follow-up action. The detail page is a **visit report**: header → compliance strip (segmented bar) → per-area accordion → open follow-ups list → prepared/reviewed block. Follow-ups aggregate into a per-community "Open follow-ups" list; visit history carries a compliance trend sparkline. |
| **MON-03** | Program Transition Tracker | Living tracker, web. One row per MOB-18 roadmap activity; roadmap-vs-actual view overlays actual status on the roadmap timeline strip. |
| **MON-04** | Attendance Template | **Three capture paths** — see E8.4. |
| **MON-05** | Program Dissemination Checklist | Living checklist where **the display view *is* the editor**: status and comment cells edit inline with immediate save and audit; other columns via a row edit sheet. Priority/status filter chips; completion progress bar. |

#### E8.4 — Attendance and the three capture paths (MON-04)

1. **Web direct entry** — a grid.
2. **Mobile row-by-row capture at the venue** — add-card per attendee, running count badge, **duplicate assist** (same name+phone within the session flags the card for confirmation).
3. **Photographed paper → assisted transcription** (AI Tier B, E13).

**A product decision worth stating plainly:** mobile's role in the paper path **ends at the photograph**. The sheet is handed in as media (`POST /api/v1/attendance-sheets`); transcription and review are web-side, keeping the review step on a screen large enough to do it honestly. **Handing a sheet in requires no AI tier and no `manage_monitoring`** — parking evidence is not an AI action, so an instance with Tier B off still accepts the photo and a reviewer types it in. Tier B, where present, only replaces the typing. **Either route ends in the same `AttendanceSession` as digital capture.**

Committed sessions are **linkable as MOV evidence** from MON-01 tracker rows and plan activities via an evidence picker — which is also what makes the GESI block of REP-05 computable.

**Acceptance**
- Two users editing different rows of the same tracker never conflict; two users editing the same row produce a 409 carrying the current row, never a silent overwrite.
- "Sync from plan" run twice adds nothing the second time.
- Renaming an activity in MOB-08 does not orphan or duplicate its MON-01 row.

---

### E9 — Campaign execution (REP-06, REP-07) ✅

**Purpose.** These are **not reports**. They are campaign data capture that *feeds* reports — and REP-07 is precisely the execution data the DIP specification deferred.

**Governs:** ADD-REP §3, `W-REP-007`, `M-REP-001..004`, `FR-M-050`, `FR-M-051`, sync contract §7.4.

| Tool | Name | Behaviour |
|---|---|---|
| **REP-07** | House-to-House Tally Sheet (OPV) | Mobile-first numeric capture per team per day, linked to a `DIPDayPlan`. **One household per card, two large steppers** (children U5, immunized — capped at U5); swipe advances and auto-numbers; a **persistent running-totals bar**. End-of-day sections: out-of-house counters, zero-dose (0–11 / 12–59 months), surveillance (AFP cases, guinea worm), **vaccine accountability with live vials arithmetic** (nOPV2 / bOPV received, used, returned), supervisor visit log, revisit summary. |
| **REP-06** | Non-Compliance / Child Absent Redo | The "reverse of the tally sheet": revisit tracking for child-absent and non-compliant households. Rows show **amber "revisit due"** flags on the same/next-day rule; revisit fields **unlock** when `revisited = Yes`. Aggregates feed the tally's revisit summary and the weekly report facts. |

**Cross-check parity (`M-REP-002`) — a hard product requirement.** The device and the server enforce **the same rules with the same codes and the same plain-language messages**: `immunized ≤ u5` per household; `used + returned ≤ received` per vaccine; totals recompute live; violations **block submit** on device and **reject on ingest** server-side. This is pinned by **10 golden fixtures** at `modules/monitoring/tests/golden/campaign_crosschecks/` — code + path + message — **shared verbatim with the mobile repository**, the same discipline as the scoring corpus.

**Context gating (`M-REP-004`).** Both tools appear on the Capture grid **only when the user's team has an approved DIP day**.

**Web surfaces (`W-REP-007`).** Standard review queues; per-DIP-day detail views with cross-check panels; campaign aggregates feeding dashboards — and, once approved, the DHIS2 mapping.

**Acceptance**
- A cross-check violation blocks submit with the specific rule in plain language: *"Immunized cannot exceed children under 5 in household 23."*
- A tally is **per DIP day**; the next day starts a new tally against its day plan.
- Approval triggers campaign aggregates and makes the day's plan targets vs actuals comparable on web.

---

### E10 — Reporting: facts, the Studio and the four narrative templates ✅

**Purpose.** Reports whose figures are *computed*, whose prose is *attributable*, and whose every number traces back to an approved record.

**Governs:** `W-REP-001..005`, `FR-W-070`, SAD §7.3, ADD-REP §1.

#### E10.1 — The report lifecycle (binds every narrative template)

```
template selected + period/scope chosen
  → FACTS ASSEMBLY      deterministic SQL per template; versioned, immutable facts document
  → PREFILL             tables, headers, computed blocks (e.g. GESI) — from facts
  → AI DRAFT            optional (Tier A); facts-only guardrails
  → HUMAN EDIT          Reports Studio, facts panel side-by-side
  → NUMERIC POST-CHECK  every numeral in prose must exist in the facts document
  → APPROVE / SIGN-OFF  audited; ai_drafted flag, model tag, facts version
  → official pool · PDF export (letterhead + logo) · DHIS2 facts where mapped
```

**Instances without the AI tier follow an identical flow**; prose sections simply start empty and no AI affordance renders.

#### E10.2 — Facts builders (`W-REP-002`)

One **versioned SQL set per template**. Facts documents are stored **immutable** on the report instance; regeneration creates a **new facts version with a visible diff**, affected prefilled values highlight, and prose flags re-evaluate.

| Template element | Deterministic source |
|---|---|
| Locations covered / basic info | Communities with approved activity in period; project & org profile |
| Activities tables | MON-01 tracker rows (activity, dates, status, location) updated in period |
| Participants & GESI counts | `AttendanceRow` aggregates: total, by sex, special-need vs not — per linked session |
| Planned target vs achieved | MOB-08 / DIP day targets vs approved REP-07 tally aggregates |
| Community feedback / challenges | MON-02 supervision rows (feedback, challenges, mitigations) + MON-01 comments |
| Handover deliverables | MON-03 transition tracker completed activities |
| MOV / photos | Attendance sessions + media store evidence links |
| Payment rows | Committed attendance session attendees (name, designation) |

> **The architectural payoff:** every source above already existed in the v1.1 data model. The Reporting component added **no new capture on web** — only the facts builders, four templates and two mobile capture tools.

#### E10.3 — The guardrails

- **`W-REP-003` Numeric post-check.** On save of any AI-drafted section, **every numeral must occur in the facts document**, else the sentence is flagged inline. **Approval is blocked while flags remain** — resolved by editing, or by an audited justify-and-override.
- **`W-REP-005` Prefilled-value edits require justification text** (targets, achieved figures, GESI counts), and **the deterministic value is retained alongside** for provenance.
- **`W-REP-004` Approval gates are template-specific.** The Monthly report has a sign-off block; the **Handover requires dual acknowledgement — both signatories — and is then immutable**. All sign-offs are **audited actions, not images**.

#### E10.4 — The four templates

| Tool | Name | Shape |
|---|---|---|
| **REP-01** | Weekly Reporting Template | Week picker drives all facts queries. Prefilled: locations covered, planned target, target achieved. Prose: summary of activities, community feedback, successes, challenges, recommendations. MOV evidence picker. |
| **REP-05** | Activity Reporting Template | Per-activity, keyed to a MON-01 tracker row which prefills the header. Budget vs spent with variance. Five prose sections. **A computed GESI block** — participants total, by sex, disability-inclusion vs non — from linked attendance rows. *The attendance sex and special-need fields exist precisely to feed this.* |
| **REP-02** | Monthly Narrative Report | The flagship. Org logo header, basic info, **prefilled activities table** (MON-01 + attendance participant counts), **program performance** (target vs achievement), five prose sections (introduction, outcomes, challenges, lessons learned, recommendations), photos/materials evidence, sign-off block. |
| **REP-04** | Program Handover Form | Transition-phase closure. Prose objectives; **deliverables grid prefilled from MON-03 completed activities**; **dual acknowledgement** — handing-over and receiving signatories — then immutable. |

**Reports Studio (`W-REP-001`).** Template gallery → instance list per template with state chips (**drafting / in review / approved**) → editor with the **facts panel side-by-side**. Prose sections show *"Draft with AI"* when Tier A is enabled and an empty rich-text field otherwise.

**Acceptance**
- A report cannot be approved while a numeric flag is unresolved.
- An approved report carries its facts version, `ai_drafted` flags, model tag and approver — full provenance (`P-QA-7`).
- Regenerating facts mid-edit never silently changes an edited figure; it diffs.

---

### E11 — Payment sheets (REP-03) ✅

**Purpose.** An operational financial record, prefilled from attendance, held to a higher access standard than anything else in the product.

**Governs:** `W-REP-006`, `FR-W-071`.

**Behaviour**
- **`manage_payments` gates the tool**, unmasks account numbers, and is **the only permission that may export a sheet**. A `manage_reports` holder may *read* a sheet with account numbers and phones **masked** — the API decides per request, and the route refuses a copied link that the tab bar would have hidden.
- **Prefill**: one row per attendee of a **committed** attendance session (name and designation from the session; header from the activity).
- **NUBAN 10-digit validation** on account numbers; totals compute.
- **An unpaid attendee is marked excluded with a reason, never deleted** — the session linkage stays complete.
- **Every view and every export is audited** as a financial-PII-class event.
- Lifecycle: `draft → finalized`, with deliberate room for a second-person state between them.

**Acceptance**
- A non-finance role never receives an unmasked account number in any response, export or dashboard.
- The sheet's row count and the session's attendee count cannot silently diverge.

---

### E12 — Dashboards, exports and documents ✅

**Purpose.** The official view, and the ability to take it off the platform.

**Governs:** `W-DASH-010..040`, `W-SYS-030..033`, `W-BE-013`, `FR-W-050`, `FR-W-051`, `FR-W-072`.

**Dashboards**
- **Project overview**: communities mapped / assessed / prioritized; stakeholders by quadrant; plans by status across all seven plan tools; screening totals.
- **Community drill-down**: the tabbed hub with per-tab summary chips — resources functional vs non-functional, engagements by progress status, sustainability readiness donut, tracker status roll-up.
- **Campaign dashboard**: approved tally aggregates.
- **`W-DASH-040` — all dashboard queries compute from approved records only.** Managers get a clearly-labelled amber **"include operational (unreviewed)"** toggle; **donor sessions have no toggle**. Aggregates are computed server-side and cached 60 s.
- **Geographic view** (`W-DASH-030`, [Should]): communities plotted by geotag on a Leaflet map, coloured by accessibility, clustered at low zoom.

**Exports**

| Format | Used by | Notes |
|---|---|---|
| **PDF** (WeasyPrint, Celery) | ToR, competency detail, needs-assessment detail, influence–interest report, matrix, community profile, narrative reports, payment sheets | Branded with organization letterhead + logo |
| **Word `.docx`** (python-docx) | Community profile | Rendered from **the same context as the PDF**, so the two cannot disagree. No letterhead image — embedding one would mean fetching bytes mid-request; the organization name carries the letterhead |
| **CSV / XLSX** (openpyxl) | Every list view, via a shared export endpoint | Honours the **active filters** |
| **JPEG** | Influence–interest matrix | **Server-rendered for fidelity** |

- **≤ 5,000 rows: synchronous download. Larger: a Celery job**, toast with progress, download link on completion, link expires 24 h.
- **Every export is watermarked with the exporting account and audit-logged**: `export.completed {resource, filters, format, row_count, actor}`.
- **Donor exports are PII-free by construction.**
- **Partial files are never served** — a failed job offers retry and audits its reason.
- On the web client, a protected file is **never** fetched with a plain `<a href>`: the access token lives in memory, so a plain link sends no `Authorization` header and the endpoint 401s. Downloads go through the API client.

---

### E13 — The optional AI tier ✅

**Purpose.** Remove typing, never judgement. `AI_TIER=none` is the default, is a supported configuration, and is how the entire test suite runs.

**Governs:** `P-ADR-006`, `P-ADR-007`, SAD §5.5, §7.3, §13; `W-MON04-100..120`, `W-REP-003`.

**Structural containment.** The AI Gateway is the single choke point for prompts, guardrails, model pinning and job orchestration. It sits **low** in the module graph: `reporting` and `monitoring` call **down** into it, so it cannot import them, **cannot learn what a report or an attendance sheet is, and cannot write a draft or a transcription anywhere**. It records output on a job; the caller collects it. No other module — and no part of the middleware — talks to the inference server.

**Tier A — facts-grounded report drafting.** A prose section is drafted from the **facts document only**, as a background job, landing watermarked with the facts panel beside it. The **numeric post-check** (E10.3) is the deterministic gate on the far side. Model: `AI_TEXT_MODEL`, a 7–9B text model.

**Tier B — attendance paper digitization** (SAD §13):

```
upload → preprocess → VLM strict-JSON extraction with per-cell confidence
       → deterministic validators (row count vs stated total, NG phone pattern, in-session duplicate name+phone)
       → MANDATORY side-by-side review (image left with zoom, editable rows right, flagged cells highlighted;
                                         commit LOCKED until every flag is visited)
       → commit → the same AttendanceSession + rows as digital capture
                  with provenance audited: source image, model tag, reviewer, diff
```

**Graceful degradation is a requirement, not a nicety.** The paper-digitization action **renders only on instances with Tier B enabled**; digital capture paths are unconditional. Handing in a sheet photo works with Tier B off.

> **A field-tested caveat that belongs in this document.** The Tier B smoke test found something a licence audit alone would have missed: the placeholder VLM (`qwen2.5vl:7b`) **reports confidence 1.00 on every cell, including ones it reads wrong.** With that model the confidence highlight is inert and **the human row review is the only protection**. Throughput measured ~125 s per sheet warm, CPU-only. Model choice is an environment variable, so the licence audit (`P-ADR-009`) and the SAD §13.1 pre-build benchmark on 20–30 real sheets gate *enablement*, not code.

**Acceptance**
- With `AI_TIER=none`, no AI affordance renders anywhere and every other behaviour is unchanged.
- No machine-generated number or name enters an approved report or the database without deterministic validation and explicit human confirmation.

---

### E14 — The integration seam (platform side) ✅

**Purpose.** The single most important interface in the programme (SAD §4.2): the thin, unprivileged boundary the DHIS2 Integration Middleware connects through. Frozen as `docs/integration-contract-v1.md` plus the `/api/v1/public/*` slice of the OpenAPI schema.

**Governs:** `I-ADR-002`, SAD §4.2/§5.4, ADD-REP §6.

**Behaviour**
- **The middleware authenticates as any external consumer would** — a scoped API token through the reverse proxy. **No database access, no internal network privilege.**
- **Read surfaces are approved-only, with checkpoint semantics** for resumable consumption:
  - `GET /api/v1/public/submissions` — approved submissions
  - `GET /api/v1/public/report-facts` — approved report facts
  - `GET /api/v1/public/aggregates/campaign` — approved tally aggregates
- **One narrow reverse write**: `POST /api/v1/public/form-definitions` — versioned form-definition replication, landing through the Form Engine's **ordinary publication workflow** under an integration-scoped token, so form versioning rules stay in exactly one place. It is **structurally incapable of carrying reporting values**. Any future bidirectional requirement needs a new adapter method and a new ADR — deliberate friction.
- **Outbound signed webhooks** with an event registry, HMAC signature verification, and stated delivery guarantees. **A dead webhook endpoint can never roll back an approval** — events travel over the in-process bus and `publish()` swallows subscriber failures.
- `manage_integrations` issues, rotates and revokes tokens and webhooks. **Holding it grants no data scope** — it grants the ability to delegate a *narrower* slice of somebody's existing scope to a machine.

**Acceptance**
- No unapproved record is reachable on any public endpoint, under any parameter combination.
- A consumer that stops and resumes fetches every record exactly once.

---

### E15 — Framework doctrine surface ✅

A small but deliberate feature: `/framework` renders the CoMM-R doctrine itself — the components, the DACR phases, the tool catalogue — **with no permission gate**, because the framework is what the product implements and every role is meant to know it.

---

## 9. Data model

### 9.1 Shape

A **relational spine** carrying identity, anchors and query fields, plus **schema-versioned JSONB** carrying variable form and grid content (`P-ADR-010`). All primary keys are **UUIDv7**; every row carries `created_at`, `updated_at`, `created_by` (`W-BE-002`). Grid-style plan rows are schema-validated JSONB — **migration-free when eHA adjusts columns**.

### 9.2 Entities by module

| Module | Entities |
|---|---|
| `audit` | `AuditEvent` |
| `identity` | `User`, `Role`, `UserRole`, `GeoScopeAssignment`, `ProjectAssignment` |
| `refdata` | `Country`, `State`, `LGA`, `Ward`, `Settlement`, `RegulatoryAuthority`, `ExternalOrganization`, `HealthFacility`, `OptionList`, `OptionItem`, `ReferenceEntry` |
| `media_svc` | `MediaObject` |
| `ai_gateway` | `AIDraftJob` |
| `organization` | `Organization` (singleton), `ToRDocument` |
| `projects` | `Project`, `ProjectState`, `Community`, `CommunityInfluencer`, `CommunityOrgVolunteer` |
| `forms_engine` | `FormSchema` |
| `workflow` | `Submission` |
| `mobilization` | `Mobilizer`, `MobilizerScreening`, `Stakeholder`, `StakeholderMatrix`, `ScoringWeightSet`, `NeedsAssessment`, `NeedPrioritization`, `ResourceMappingEntry`, `ResourceItem`, `ProblemTree`, `ProblemAnalysisEntry`, `ActionPlan`, `ResourceMobilizationPlan`, `AdvocacyPlan`, `DeploymentPlan`, `CommsPlan`, `TransitionRoadmap`, `SustainabilityPlan`, `DIPlan`, `DIPDayPlan`, `DIPPlaceListing` |
| `monitoring` | `ImplementationTracker`, `TransitionTracker`, `TrackerRowChange`, `SupervisionVisit`, `AttendanceSession`, `AttendanceRow`, `AttendanceExtract`, `DisseminationChecklist`, `TallySheet`, `NonComplianceRecord` |
| `syncapi` | `Device`, `SyncBatch` |
| `reporting` | `ReportInstance`, `ReportFacts`, `PaymentSheet`, `PaymentRow`, `ExportJob` |
| `integration` | `IntegrationToken`, `Webhook`, `WebhookDelivery` |

### 9.3 Modeling rules that carry product meaning

- **Attendance rows are relational, not JSONB** — because they are queried for deduplication, GESI aggregates, payment prefill and evidence links.
- **`TrackerRowChange` is a first-class table**, because "who changed this row and what did it say before" is a product feature (`W-MON-001`), not a log line.
- **`ReportFacts` is immutable and versioned**; regeneration creates a new version rather than mutating one — `ImmutableFactsError` guards it.
- **`ScoringWeightSet` is versioned and every assessment records the version it used**, so a weight change never silently rewrites history.
- **Soft-delete only where review history demands it**; reference data deactivates rather than deletes once referenced.
- **Deferred foreign keys.** Django creates Postgres FKs `DEFERRABLE INITIALLY DEFERRED`, so `except IntegrityError:` around a `save()` never fires — the violation lands at `COMMIT`. Any code meaning to catch a bad reference must call `common.db.assert_constraints()` inside a savepoint. *(Five handlers were silently dead before this was found.)*

---

## 10. API surface

REST under `/api/v1/`, **OpenAPI 3.1 auto-generated** (drf-spectacular). **162 documented paths.** Both the React typed client and the DHIS2 middleware adapter consume the same schema — the frontend types are **generated, never hand-written** (`make openapi`).

### 10.1 Envelope

Every response, without exception:

```json
{ "status": true,  "message": "Human readable", "data": { } }
{ "status": false, "message": "What went wrong", "data": null, "error_code": "MACHINE_READABLE" }
```

Standard codes: `NOT_FOUND`, `UNAUTHORIZED`, `FORBIDDEN`, `VALIDATION_ERROR`, `RATE_LIMIT_EXCEEDED`, `INTERNAL_ERROR`, `SERVICE_UNAVAILABLE` — plus domain codes such as `STALE_PLAN_VERSION`, `NO_PROJECT_ASSIGNED`, `UNKNOWN_REFERENCE`.

### 10.2 Route table

| Base path | Purpose |
|---|---|
| `/api/v1/auth/…` | Token issuance, refresh, logout, password reset, `me` |
| `/api/v1/identity/…` | Users, roles, permissions, project assignment |
| `/api/v1/refdata/…` | Geo hierarchy, registries, option lists, CSV import |
| `/api/v1/organization/…` | Organization profile + compliance |
| `/api/v1/tor…` | ToR document + versions + PDF |
| `/api/v1/media/…` | Signed-URL issuance and confirmation |
| `/api/v1/projects/…` | Projects and their communities |
| `/api/v1/communities/{id}/…` | Community detail + every community-scoped tool, tracker and export |
| `/api/v1/forms/…` | Form schema registry and publication |
| `/api/v1/review/…` | Review queues and actions |
| `/api/v1/screenings`, `/api/v1/dip/…`, `/api/v1/plans/…` | Mobilization tools |
| `/api/v1/…trackers…`, `/attendance-sessions`, `/attendance-sheets`, `/attendance-extracts`, `/dissemination-checklists`, `/tallies`, `/non-compliance` | Monitoring & campaign |
| `/api/v1/reports/{template}/…`, `/payment-sheets/…`, `/exports/…`, `/dashboards/…` | Reporting |
| `/api/v1/ai/…` | AI capability discovery (optional tier) |
| `/api/v1/sync/…` | Mobile sync — batch push + three pull streams |
| `/api/v1/integration/…` | Token and webhook administration |
| **`/api/v1/public/…`** | **The frozen machine seam** — its own base path, not a sub-path of `/integration/`, because it is an external contract with a different authentication scheme |
| `/api/v1/audit/…` | Audit Explorer |
| `/healthz` | Unauthenticated readiness probe — infrastructure, deliberately outside the versioned API |

> The health probe must present the **public** Host header: `ALLOWED_HOSTS` rejects `web:8000` with a 400, and a health check that trips over that takes the whole site down with 503s while the app is fine.

### 10.3 Service contract

```
Request → Serializer (validate) → Service (logic + permission check) → APIResponse (format)
```

Services accept plain dicts, return plain dicts, check permissions themselves via `identity.services.authorize()`, are testable without HTTP, and never raise HTTP exceptions. Endpoints call `APIResponse.from_service(result)` and never return `Response(...)` directly.

---

## 11. Experience requirements

### 11.1 Web (React 18 + TypeScript + Vite)

**Design tokens (`W-UI-001`)** — navy `#21295C` primary, deep `#065A82` and teal `#1C7293` accents, gold `#F4A742` highlights; 8-pt spacing; Inter/system font; WCAG AA contrast.

**Five patterns carry the whole product:**

| Pattern | Requirement | Where used |
|---|---|---|
| **List view** (`W-UI-002`) | SummaryCards → FilterBar (search + facets) → DataTable (server pagination/sort) → ExportMenu; row click → detail route | Screenings, communities, resources, assessments, problem analyses, plans, reports |
| **Detail page** (`W-UI-003`) | Header (title, badges, Export PDF) → sectioned read view mirroring the form's sections → activity/audit strip | Every tool detail |
| **RepeatableGrid** (`W-UI-004`) | Spreadsheet-like: Tab/Enter navigation, add/duplicate/delete row, column validation on blur, **autosave every 10 s** — optimized for 12–15-column plan grids. **Autosave never changes publication state** and never strips a row's identity | MOB-08, 14–19 |
| **Forms** (`W-UI-005`) | react-hook-form + zod generated from the field contracts; inline validation; dirty-state guard; server errors mapped to fields | All web capture |
| **Permission-driven navigation** (`W-UI-006`) | Routes and actions **render only when the session grants them** — and the server enforces the same thing regardless | Everywhere |

**A forms rule with a scar behind it:** prefer `setState(prev => …)`. Two field updates dispatched before React re-renders both read the same stale closure and the second silently drops the first — which is how a cascading geo selection got lost *while still displaying the chosen value*.

**Route inventory.** Auth (`/login`, `/reset-password`, `/onboarding`) · Dashboards · Framework · Projects → project hub (Mobilization / Monitoring / Reporting sections) · Community hub (Profile / Mobilization / Monitoring / Reports / Activity) · Screenings · Review · Reports Studio + editor · Payments · Dissemination · Organization · ToR · Settings (Users, Roles, Reference Data, Scoring, Forms) · Integrations · Audit Explorer. Every in-shell page is a **lazy chunk** (`W-NFR-001`), and a page crash keeps the shell and navigation alive.

### 11.2 Mobile (Flutter, Android-first)

**Navigation**

```
Login → (first run: server setup) → Home  (project context chip · sync banner)
 ├─ Capture      pictogram tile grid — the tools this user may capture
 ├─ Communities  list → detail → tool shortcuts scoped to that community
 ├─ My Work      drafts · pending · synced · needs-attention
 ├─ My Schedule  DIP, read-only
 ├─ Organization profile, read-only
 └─ Settings     language · sync · app lock · storage · about
```

**Interaction standards**
- **One primary action per screen**, bottom-fixed; destructive actions require a confirm sheet (`M-UI-001`).
- **Wizard pattern** for Screening and Prioritization: linear steps, progress dots, per-step validation, summary review, **resumable** (`M-UI-002`).
- **Sectioned-form pattern** for Mapping and Assessment: section list with completion ticks, sections open full-screen, save-on-back (`M-UI-003`).
- **Add-card pattern** for repeatable groups (`M-UI-004`).
- **Status colours are consistent everywhere**: Pending amber · Synced teal · Needs-attention red · Approved green (`M-UI-005`).
- **`M-UI-006` — the offline-forever stance in copy.** *No "you are offline" warnings on capture.* Connectivity is mentioned only in the sync banner.

**Low-literacy standards (`M-SYS-041`)** — ≥ 48 dp touch targets, one primary action per screen, pictograms on section headers and list items, voice-note affordance on long-text fields, numeric keypad for integer fields, plain-language errors.

**Language (`M-SYS-040`)** — **Hausa-first UI with an English toggle**; all strings externalized; enum options render bilingual labels from reference data.

> **Honest status:** `frontend/src/lib/i18n/messages/ha.json` is **a first pass, not a translation.** It covers common UI vocabulary and deliberately omits programme terminology; missing keys fall back to English **by design**. eHA to complete it. Reference-data labels are database-side (`name_ha`) and need no redeploy.

---

## 12. Non-functional requirements

| ID | Requirement | Criterion | Verified by |
|---|---|---|---|
| `W-NFR-001` | Performance | List endpoints p95 < 500 ms at 10k rows; dashboard aggregates p95 < 1.5 s; route-level code splitting; initial bundle < 300 KB gz | `make perf-bench`, `make fe-bundle` |
| `W-NFR-002` | Concurrency | Absorb the `P-QA-8` sync burst (500 devices/hour) without web degradation beyond 2× latency | Load harness |
| `W-NFR-003` | Security | Upload MIME/type/size validation; signed URLs ≤ 15 min; CSP; rate-limited auth endpoints; TLS everywhere external; Postgres/Redis/Ollama bind internally only | `make security-review`, CSP e2e spec |
| `W-NFR-004` | Accessibility | **WCAG 2.1 AA on all capture and review screens**; full keyboard support in RepeatableGrid | Playwright + axe (`08-accessibility.spec.ts`) |
| `W-NFR-005` | i18n | UI strings externalized (en now, ha-ready); bilingual reference-data fields honoured | — |
| `W-NFR-006` | Auditability | `P-QA-7`: any dashboard number → contributing approved records in ≤ 5 min via the Audit Explorer | Audit Explorer |
| `W-NFR-007` | Testing | Backend pytest **≥ 85% on services**, **`ScoringService` 100% branch**; import-linter in CI; vitest on shared FE components; Playwright happy-paths | `make coverage`, `make lint-imports`, `make fe-test`, `make e2e` |
| `W-NFR-008` | Deployability | No new containers beyond the compose profile; SPA built in CI and baked into the Django image | `make docker-dev`, deployment drill |
| `M-NFR-001` | Offline durability | `P-QA-1` verbatim: 3-day offline, two battery deaths → 0 records lost, 0 duplicates | Instrumented soak test |
| `M-NFR-002` | Devices | Android 8.0 (API 26)+, 2 GB RAM baseline; cold start ≤ 3 s on the reference low-end device; 60 fps list scroll at 1k communities | Device farm |
| `M-NFR-003` | Usability | `P-QA-4`: ≥ 90% unaided task success in pilot; every capture flow completable one-handed | Pilot |
| `M-NFR-004` | Battery | Background sync ≤ 2% battery/day at the default schedule | Device farm |
| `M-NFR-005` | Security | SQLCipher AES-256; keystore tokens; app-lock; **no PII in logs**; certificate pinning [Should] | — |
| `M-NFR-006` | App size | APK ≤ 40 MB; **no ads or telemetry SDKs** (sovereignty) | — |
| `M-NFR-007` | Testing | Unit tests on domain use-cases and `ScoringService` (**golden fixtures shared with the backend**); widget tests on wizard/sectioned patterns; full sync round-trip integration test against a compose test stack | Mobile CI |

**Licensing (`P-ADR-009`).** Apache-2.0 across both subsystems, with a dependency licence audit in CI (`make licences`) covering both packages and AI models. Models are pulled under their own licences rather than bundled.

---

## 13. Delivery status

**All 29 build phases are complete.** The product as specified above is implemented, tested and documented in this repository.

| Metric | Value |
|---|---|
| Backend Python | ~54,600 LOC across 15 modules |
| Frontend TypeScript | ~30,200 LOC |
| Test modules | 126 backend test files |
| Backend coverage | **88.8% line / 76.4% branch** (gate: ≥ 85% on services; `ScoringService` 100% branch) |
| Documented API paths | 162 |
| Playwright e2e suites | 12, including a dedicated accessibility/axe suite and a console/CSP suite |
| Golden fixture corpora | 3 — scoring, campaign cross-checks, form rendering (all shared verbatim with the mobile repo) |

### 13.1 Phase map

| Phases | Delivered |
|---|---|
| 1–6 | Identity/RBAC/audit · reference data · media + org onboarding + ToR + PDF foundation · projects/communities + list kit + tabular exports · forms engine + review workflow · sync API |
| 7–13 | Screening/stakeholders/matrix · needs pipeline + ScoringService · resources + problem tools · plan tools I & II · DIP planner · dashboards + Audit Explorer + donor experience |
| 14–17b | Hardening · v1.1/v1.2 requirements import + refdata delta · monitoring foundation (living trackers) · monitoring tools + hub tab + widgets · **forms rendering contract v1** |
| 18–21 | Campaign execution (REP-07 tally + REP-06 non-compliance) · reporting foundation (facts, ReportInstance, Studio, REP-01) · narrative templates (REP-05/02/04) · REP-03 payments + official-pool exports |
| 22–25 | AI Tier A · AI Tier B · integration seam · hardening & release (CI + quality gates + performance; Playwright + accessibility; i18n + deployment drill + doc freeze) |
| 26–29 | Project geographic scope + user↔project assignment · submission payload display resolution · community hub IA + community profile document · plan row identity + field-added activities + tracker re-sync |

### 13.2 Quality gates (all must pass before a phase closes)

```
make test           pytest
make lint           black + flake8 (line length 200, Python 3.12)
make lint-imports   import-linter — module boundaries
make coverage       pytest + the ≥85% per-service coverage gate CI enforces
make licences       Apache-2.0 licence audit of dependencies and AI models
make perf-bench     p95 vs the W-NFR-001 targets at 10k rows
make fe-test        vitest
make fe-bundle      initial bundle vs the 300 KB gz budget
make e2e            Playwright flows + axe accessibility against the built SPA
```

---

## 14. Assumptions, open items and risks

### 14.1 Open items requiring eHA confirmation

These are **decisions the product has made under a stated assumption** and can change cheaply. None blocks pilot; all should be settled before wide rollout.

| # | Item | What the product assumed | Cost to change |
|---|---|---|---|
| 1 | **Non-compliance reason codes** (ADD-REP Open Item 1) | The workbook references codes without enumerating them. Shipped as an **editable placeholder option list** (`noncompliance_reason_codes`) | **Zero code** — reference data, no redeploy (`W-SYS-012`) |
| 2 | **Weekly report cadence/scope** (Open Item 2) | **Per project per week** | Small — the facts-builder scope key |
| 3 | **Payment approval policy** (Open Item 3) | Single-role (`manage_payments`), `draft → finalized`, **with room for a second-person state between them**. `manage_payments` is granted to the Instance Super Admin only; eHA's finance officer needs a purpose-made role created at runtime | Small — a state and a gate |
| 4 | **MON-01/03 prefill source** | The Monitoring workbook cites a "Monitoring Plan template in the Mobilization component"; **no such tool exists**. **MOB-08 Action Planning is the adopted source** (MON-03 ← MOB-18). Columns MOB-08 lacks — activity description, dates, frequency of reporting — seed **blank but editable** | **Zero rework** — a dedicated M&E tool slots into the same `PlanService` prefill seam. Full explanation: `docs/monitoring-component-explained.md` |
| 5 | **"Edit own until approved"** | `M-MOB05-040` promises edit-until-approved; `M-DATA-003` only defined edits *after rejection*. The `synced → approved` window was never specified and nothing implemented it on either side. Closed as sync contract **§7.6 (`supersedes`)**, with the window closing when a supervisor **claims** the record rather than when it is approved — **marginally narrower** than the literal wording, so a reviewer never has a record change under their hands | Small and localized — allow `under_review`, release the reviewer's claim |
| 6 | **Org-unit codes on the seam** | The codes published on public aggregates and submissions are the platform's own `refdata` geo codes | The Nigeria geo seed's codes must be the ones eHA wants to key DHIS2 crosswalks on — **settle before the middleware team populates its mapping catalogue** |
| 7 | **Aggregate families on the seam** | The **campaign aggregate is currently the only family exposed** ("approved tally aggregates first") | Additive — further families are new paths under `/api/v1/public/aggregates/` |
| 8 | **A revisit-vs-absent arithmetic rule** | **Deliberately left uninvented** rather than guessed. `REVISIT_DATE_REQUIRED` is an added rule beyond the workbook's three | New cross-check + a golden fixture |
| 9 | **Option-list item codes** | ~52 lists seeded from SRD Appendix A. **Item codes are immutable once referenced** | Get eHA sign-off on codes **early**; labels stay free forever |

### 14.2 Known gaps and honest caveats

| Area | Status |
|---|---|
| **Fresh-VM deploy (`P-QA-3`)** | **The one open owner task.** `docker-compose.prod.yml` was proven from clean volumes, the backup→destroy→restore drill was executed, and four deployment defects it uncovered were fixed — **but there is no VM here**, so the fresh-host steps and the Let's Encrypt round trip are unrehearsed. TLS *was* rehearsed end to end against Caddy's internal CA. `docs/deployment.md` §7 states exactly what was and was not run. |
| **Hausa translation** | A first pass, not a translation. Missing keys fall back to English by design. eHA to complete. |
| **AI model selection** | Tier A and Tier B models are **placeholders** (`qwen2.5:7b-instruct-q4_K_M`, `qwen2.5vl:7b`) pending the licence audit and the SAD §13.1 benchmark on 20–30 real sheets. **No accuracy figure should be quoted anywhere until that benchmark runs.** Tier A's live-drafting acceptance item still waits on the text-model choice. |
| **Tier B confidence signal** | With the placeholder VLM the per-cell confidence is inert (see E13). **The human row review is the only protection.** A model whose confidence actually varies is a selection criterion, not a nice-to-have. |
| **Three display branches unexercised by real data** | No seeded document uses the `photo`, `voice_note` or `signature` widgets, and the `stakeholder`, `organization` and `health_facility` reference entities are in the contract vocabulary but unused by any tool. The payload display resolver handles all of them and has tests, **but nothing in the real corpus exercises those paths** — the first document to use one is the first real proof. Worth knowing before pilot rather than after. |
| **Leaflet geographic dashboard** (`W-DASH-030`) | [Should] priority — cuttable. |
| **Letterhead/branding assets** | Needed from eHA for PDF template polish. |

### 14.3 Standing risks

| Risk | Mitigation in the product |
|---|---|
| **A field worker cannot file a valid record** because of a reference the server does not yet know | `W-SYS-026` deferred community references — accepted and anchored on materialization, never silently nulled, never blocking an approval |
| **Device and server disagree on a computation**, so the worker is told one thing and the record says another | Golden fixture corpora shared **verbatim** across repositories for scoring, campaign cross-checks and form rendering |
| **A dead webhook rolls back an approval** | In-process event bus; `publish()` swallows subscriber failures by construction |
| **A dashboard number nobody can explain** | Approved-only aggregation + append-only audit + the ≤ 5-minute provenance criterion |
| **An AI hallucination reaching an approved report** | Facts-grounded prompting + the numeric post-check + approval blocked while flags remain |
| **Unapproved data leaking into official views** | The review-gate rule is enforced in services, not views, so every entry path passes it |
| **A migration nobody wanted** because eHA adjusted a column | Schema-validated JSONB for grid content; option lists as data; publish a new schema version |

---

## 15. Traceability

### 15.1 Epic → requirement → architecture

| Epic | Primary requirement IDs | Architecture anchors |
|---|---|---|
| E1 Identity, RBAC, audit | `W-SYS-001..004`, `024`, `025`, `041`; `M-SYS-001..007` | SAD §6.2, §9.1, §9.2 |
| E2 Reference data | `W-SYS-010..014`; `M-SYS-011` | SAD §9.4; `P-ADR-004` |
| E3 Org profile & ToR | `W-MOB03-*`, `W-MOB01-*`, `W-BE-014` | SAD §6.2 |
| E4 Projects & communities | `W-SYS-020..026`, `W-MOB04-*` | SAD §7.5, §10.1 |
| E5 Forms & review | `W-SYS-040`, `W-SYS-022` | `P-ADR-004`; SAD §7.2, §7.5 |
| E6 Sync | `M-DATA-001..005`, `M-SYS-020..022` | SAD §7.1; `P-QA-1`, `P-QA-8` |
| E7 Mobilization | `W-MOB01..19-*`, `W-BE-010..012`, `W-BE-016` | `P-ADR-004`, `P-ADR-010`; SAD §7.5 |
| E8 Monitoring | `W-MON-001/002`, `W-MON-0n-*` | SAD §7.5, §13 |
| E9 Campaign execution | `W-REP-007`, `M-REP-001..004` | SAD §7.1 |
| E10 Reporting | `W-REP-001..005` | SAD §7.3 |
| E11 Payments | `W-REP-006` | SAD §9.1, §10.3 |
| E12 Dashboards & exports | `W-DASH-010..040`, `W-SYS-030..033`, `W-BE-013` | SAD §7.3, §9.2 |
| E13 AI tier | `W-MON04-100..120`, `W-REP-003` | `P-ADR-006/007`; SAD §5.5, §7.3, §13 |
| E14 Integration seam | ADD-REP §6; integration contract v1 | `I-ADR-002`; SAD §4.2, §5.4 |

### 15.2 Functional flow coverage

| FRD flow | Covered by |
|---|---|
| `FR-W-001..003` login, reset, onboarding gate | E1, E3 |
| `FR-W-010/011` option lists, geo import | E2 |
| `FR-W-020..023` project, hub, stakeholders, assignment | E4, E7 |
| `FR-W-030..033` grid editing, prefill pickers, DIP, web screening | E7 |
| `FR-W-040` review a mobile submission | E5 |
| `FR-W-050/051` dashboard, export | E12 |
| `FR-W-060..062` living-tracker rows, visit report, attendance digitization | E8, E13 |
| `FR-W-070/071` narrative report lifecycle, payment sheet | E10, E11 |
| `FR-W-072` community profile export | E4, E12 |
| `FR-M-001..003` first run, offline unlock, project switch | E1, E6 |
| `FR-M-010..015` sectioned capture, wizard, stakeholder quadrant, scoring, problem tree, add-activity | E7 |
| `FR-M-020/021` sync cycle, My Work triage | E6 |
| `FR-M-050/051` tally capture, non-compliance revisits | E9 |

### 15.3 Document/state machines (authoritative)

```
Submission (mobile-captured tools)
  captured → queued → synced → under_review → approved | rejected | redo_requested
  rejected/redo → (new device version) → queued → …            (history chained)
  synced → superseded                                          (device correction, §7.6; NOT a verdict)

Plan documents (web tools)   draft → current → (edit) → current'    (version token; finalize/reopen one-way)
Living trackers              always live; no draft/current split; row-level version tokens
DIP                          draft → submitted → approved | changes_requested(→draft)
                             approved → (revise) → new revision draft (approved copy immutable)
Report instance              drafting → in review → approved        (template-specific gates)
Payment sheet                draft → finalized
Org compliance element       absent → supplied                      (monotonic unless admin clears)
Option item                  active ⇄ inactive; hard delete only when referenced_count = 0
```

---

## 16. Glossary

| Term | Meaning |
|---|---|
| **CoMM-R** | eHealth Africa's Community Mobilization, Monitoring and Reporting framework — the paper methodology this product digitizes |
| **DACR phases** | Entry, Planning, Implementation, Transition — the four phases a CoMM-R tool binds to |
| **Living tracker** | A document whose **rows are individually updatable after creation**, with row-level versioning and per-row audit — MON-01, MON-03, MON-05 |
| **Facts document** | An immutable, versioned, deterministically-computed set of figures a narrative report is built from |
| **Numeric post-check** | The gate that refuses any numeral in report prose that does not appear in the facts document |
| **Official pool** | Approved records. The only data that feeds dashboards, exports, prefill and DHIS2 |
| **Operational pool** | Captured-but-unreviewed data. Visible to managers behind a clearly-labelled amber toggle; never to donors |
| **Review gate** | The supervisor decision that moves a record from operational to official |
| **MOV** | Means of Verification — the supporting document or evidence for a compliance element or a plan activity |
| **GESI** | Gender Equality & Social Inclusion — the computed participants block in REP-05 |
| **NUBAN** | Nigeria Uniform Bank Account Number — 10 digits, validated in REP-03 |
| **Quadrant** | The derived stakeholder classification: Q1 Key Players (High/High) · Q2 Keep Satisfied (High influence/Low interest) · Q3 Keep Informed (Low influence/High interest) · Q4 Monitor (Low/Low) |
| **`row_id`** | A server-minted, structural row identity on every plan row — never a grid column, never exported; the identity living trackers link to |
| **Deferred community reference** | A submission naming a community whose MOB-04 is not yet approved: accepted with a null anchor and linked automatically on materialization |
| **Superseded** | A record retired by its own author's correction before review began. **Terminal, and not a verdict** |
| **Tier A / Tier B** | The two optional AI sub-tiers: text drafting, and vision extraction |
| **The seam** | The thin, unprivileged boundary (`/api/v1/public/*` + signed webhooks) through which the DHIS2 middleware connects |
| **Single-owner submission model** | A submission belongs to one device until approved, which is what makes conflict resolution tractable offline |

---

*End of document. Governing requirement sources are listed at the head of this PRD; where this document and an SRD requirement disagree, the SRD is authoritative.*
