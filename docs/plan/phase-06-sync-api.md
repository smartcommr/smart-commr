# Phase 6 — Sync API (Mobile Contract)

## Status: ☑ done

## Goal
The Flutter team can build against a stable, published contract. Retried pushes are structurally incapable of duplicating (P-QA-2); pulls are cursored delta streams.

## Requirement IDs
Architecture §7.1; SRD-M §5 (M-DATA-001..004, M-SYS-011); W-NFR-002 / P-QA-8.

## Depends on
Phase 5.

## Tasks
- [x] Device registration/binding: device_id claim in JWT for mobile sessions (architecture §9.1)
- [x] `POST /api/v1/sync/batch`: ≤ 200 records; `Idempotency-Key = device_id + batch_no`; one DB transaction per batch; per-record results (server_id mapping, plain-language rejection reasons); full response cached 7 days and returned **byte-identical** on retransmit
- [x] client_uuid → server_id remapping for cross-tool references (M-DATA-004)
- [x] Server-authoritative time: stamp `received_at`, log per-session clock skew; `captured_at` + monotonic seq accepted from device
- [x] Pull streams with per-stream cursors: `GET /api/v1/sync/schemas`, `/sync/reference` (geo registries + option lists + **scoring weight-sets**), `/sync/inbox` (review outcomes, DIP schedule from Phase 12, wipe instructions); tombstones for deactivations
- [x] Author the concrete request/response JSON schemas; **freeze a versioned OpenAPI slice as the mobile contract artifact** (`docs/sync-contract-v1.md` + schema file)
- [x] `management/commands/fake_device.py` — scripted device: pushes batches (incl. a deliberate retry), pulls all three streams; used by later phases' round-trip tests
- [x] Light load sanity: ~50 concurrent batch pushes against docker-dev (`scripts/sync_load_smoke.py`, not CI-gating) — P-QA-8 smoke
- [x] `make openapi` regenerated

## Acceptance
- [x] pytest: double-push of the same batch → 0 duplicates, byte-identical response replay
- [x] pytest: mixed batch (valid + invalid records) → per-record accept/reject with reasons; valid records committed
- [x] pytest: cursors monotonic; resume from cursor returns only deltas; tombstones delivered
- [x] pytest: cross-tool client_uuid reference remapped to server_id
- [x] Manual: `fake_device` completes 3 batches incl. retry + full pull cycle against docker-dev

## Notes / decisions log
- **Device binding via login JWT claim** — `device_id` is an optional field on `AuthService.login`, embedded as the `JWT_DEVICE_CLAIM` claim (config setting) and preserved across refresh rotation. No new identity model; the `Device` row is upserted lazily by syncapi on first push. Sync views read the claim off `request.auth`; a body/token device mismatch is `FORBIDDEN`.
- **Idempotency + byte-identical replay** — a `SyncBatch` row (unique `idempotency_key = device_id:batch_no`) caches the exact response `data`; a retransmit short-circuits and returns it verbatim. Rows purged after 7 days by `purge_expired_sync_batches_task`.
- **Per-record savepoints** — `WorkflowService.create_submission` wraps its `create()` in a savepoint so a bad-FK record rolls back only itself; the batch commits in one outer transaction with valid records intact. Schema-invalid records fail before any write.
- **Correction (2026-07-30): that savepoint claim was false in practice, and the sentence above stood for two years' worth of reading as if it were true.** Django creates FKs `DEFERRABLE INITIALLY DEFERRED`, so a submission carrying an unresolvable `project`/`community` saved without complaint and the violation was raised at the **outer** `COMMIT` in `push_batch` — past `create_submission`'s `except IntegrityError`, and past the savepoint, which had nothing to catch. The endpoint returned **500 for the whole batch**. `common/db.py::assert_constraints()` was written for exactly this class of bug and names this exact failure mode; `create_submission` simply never called it. It does now, and two tests in `syncapi/tests/test_batch_mixed.py` fail without it.
  **Why this mattered so much more than a tidy-up:** a 500 is a *transport* failure by the mobile contract, so a handset retries the identical bytes indefinitely; and because an in-flight batch holds the head of the device's outbox queue, one stale reference stopped a real device syncing **anything at all**, taking up to 200 healthy captures down with it on every attempt. Found from the mobile side after days of it looking like a client sync bug. The lesson worth keeping: a savepoint plus `except IntegrityError` reads like reference validation and is not one — on Postgres, deferred constraints mean the check has to be asked for.
  **Related, and not fixed here:** the reference was dangling because a project had been *recreated* server-side under a new id. Re-seeding projects in a live instance silently invalidates every device's stored project choice as well. Stable ids or a migration.
- **Cursors** — shared helpers in `common/cursors.py`. schemas + inbox use a composite `(updated_at, id)` cursor (exact quiescence); reference uses an `updated_at` high-water mark and sends a full snapshot on any change (reference data is small and changes rarely — P-QA-5). Tombstones = `active=false` entries.
- **Reserved contract slots** — `scoring_weights` (reference) and `dip_schedule` (inbox) are frozen empty now; Phase 8 / Phase 12 populate them with no contract change.
- **State vocabulary** — server state machine is authoritative; the mobile↔server mapping table is documented in `docs/sync-contract-v1.md` §4.
- **New cross-module service helpers** (kept model access in the owning module): `FormsEngineService.list_schemas_delta`, `WorkflowService.list_device_outcomes` / `id_map_for_device`, `refdata.services.reference_delta`.
