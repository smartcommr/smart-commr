# SMART CoMM-R Platform

Django 5 modular monolith + React (TypeScript) SPA digitizing eHealth Africa's CoMM-R framework — Mobilization component first, with Monitoring & Reporting extension seams.

- **Requirements:** `docs/srd/` (Web SRD is the source of truth; requirement IDs `W-…`)
- **Build plan:** `docs/plan/00-overview.md` — phased, checkbox-tracked, resumable
- **Deploying it:** `docs/deployment.md` — ≤ 30 steps, backup/restore, upgrades
- **Conventions:** `CLAUDE.md`
- **Contracts:** [`docs/sync-contract-v1.md`](docs/sync-contract-v1.md) (mobile) ·
  [`docs/rendering-contract-v1.md`](docs/rendering-contract-v1.md) (form rendering) ·
  [`docs/integration-contract-v1.md`](docs/integration-contract-v1.md) (DHIS2 middleware)

## Quick start

```bash
cp envs/.env.example envs/.env    # fill in values
make dev-install                  # Python deps (needs Python 3.12)
make fe-install                   # npm deps
make migrate
make run                          # Django on :8000
make fe-dev                       # Vite on :5173 (proxies /api → :8000)
```

Or the full stack (Postgres 16, Redis, MinIO, worker, scheduler):

```bash
make docker-dev
```

The AI drafting tier is optional and off by default. To enable it, set `AI_TIER=a`
in `envs/.env` and start the stack with the Ollama sidecar (this pulls a
multi-gigabyte model on first run):

```bash
make docker-ai
```

API docs at `http://localhost:8000/api/docs/swagger/` when `DEBUG=True`.

## Release gates

What CI enforces, all runnable locally:

```bash
make coverage     # pytest + ≥85% per-service coverage (ScoringService 100% branch)
make licences     # Apache-2.0 audit of every dependency and AI model (P-ADR-009)
make perf-bench   # p95 vs the W-NFR-001 targets at 10k rows
make fe-test      # vitest over the shared frontend surface
make fe-bundle    # initial bundle vs the 300 KB gz budget
make e2e          # Playwright flows + axe accessibility, against the built SPA
```

## License

Apache-2.0 (P-ADR-009).
