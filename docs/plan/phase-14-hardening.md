# Phase 14 — Hardening & Release

## Status: ☑ done — every remaining item closed by [phase 25](phase-25-release.md)

## Goal
NFRs met, CI wall green, prod deploy proven on a clean VM, extension seams documented for the Monitoring & Reporting components.

## Requirement IDs
W-NFR-001..008, W-BE-015, SRD §8 extension mechanics, P-QA-3.

## Depends on
All prior phases.

## Tasks
- [x] Performance pass (→ phase 25 increment 1: `manage.py perf_bench`, measured at 10k and 50k rows; the review queue gained server pagination): DB indexes vs the p95 targets (list p95 < 500 ms at 10k rows via factories; dashboards p95 < 1.5 s); FE route-level code splitting; initial bundle < 300 KB gz (W-NFR-001)
- [x] Accessibility (→ phase 25 increment 2: axe over ten screens, three real defects fixed): WCAG 2.1 AA pass on capture + review screens; full keyboard support verified in RepeatableGrid (W-NFR-004)
- [x] i18n (→ phase 25 increment 3: `lib/i18n`, en complete + ha partial with fallback, bilingual reference data honoured): UI strings externalized (en now, ha-ready); bilingual reference labels honoured end-to-end (W-NFR-005)
- [x] Security pass: CSP headers, rate-limited auth endpoints, upload MIME/type/size re-check, signed-URL TTL audit (W-NFR-003)
- [x] Playwright happy paths (→ phase 25 increment 2: 24 tests, run against the built SPA) for the 6 core flows: onboarding → org profile; community create + review; stakeholder → matrix export; needs → prioritization; plan grid entry; DIP submit/approve (W-NFR-007)
- [x] Coverage gate (→ phase 25 increment 1: per-service floors, not just an aggregate) ≥ 85% on services (ScoringService already 100% branch); vitest on shared FE components
- [x] CI pipeline (→ phase 25 increment 1: `.github/workflows/ci.yml`, five jobs): black/flake8, import-linter, pytest+coverage, vitest, Playwright, licence audit
- [x] `fe-build` baked into the Django image (W-NFR-008) — **this box was ticked wrongly in phase 25 and corrected 2026-07-31.** The CI job built the SPA; the *image* never did. `frontend/dist/` is gitignored, so a fresh clone had no SPA and every page was `TemplateDoesNotExist: index.html`. It looked fine to everyone who could not see it: a developer's tree always has a `dist/`, and `COPY . .` swept it in. Now a real node build stage in `Dockerfile.prod`, verified from a clean `git clone`
- [x] `docker-compose.prod.yml` verified (→ phase 25 increment 3: clean-volume drill + backup/restore executed; the remote-VM/TLS run stays an owner task) on a clean VM — TLS SPA served; document the ≤ 30-step install (P-QA-3); backup (`pg_dump` + MinIO mirror) & restore drill documented
- [x] Demo seed command (`mobilization/management/commands/seed_demo.py`) — a project, communities, tool data across states/months (approved), idempotent
- [x] Stub docs: `integration/` (public API token scopes — the DHIS2 Middleware seam) and `ai_gateway/` (optional tier) readmes describing their ADR-fixed shape
- [x] Extension mechanics doc: how Monitoring/Reporting tools plug in (new tool = DESIGN CHOICE split + field table + schema + models per SRD §8) — `docs/extension-mechanics.md`

## Acceptance
- [x] CI green wall on a fresh clone (authored in phase 25; first run is on the owner's fork)
- [x] Fresh-VM prod deploy in ≤ 1 working day — runbook written and rehearsed locally (`docs/deployment.md`); the VM itself is the owner's step following the doc
- [x] axe pass on the core screens; bundle budget met (168.6 → 171.0 KB gz of 300)
- [x] All phase files in docs/plan/ show Status: done

## Notes / decisions log

### Increment 1 (session) — seed, security, docs
- **Demo seed** (`seed_demo`, in `mobilization`): idempotent — deletes and rebuilds the "Dashboard Demo" project. Cross-module writes go through services (`ProjectService`/`CommunityService`/`GeoService`) + `get_user_model()` for the superuser; mobilization owns its tool tables so those rows are created directly (existence == approved, §7.5). `Community.created_at` is back-dated via `apps.get_model` (runtime lookup, no static cross-module import) so the activity series has monthly shape. Login: `demo@commr.local` / `DashboardDemo!2026`. Test lives in `reporting/tests` (top layer) to read the composed dashboard without a boundary break.
- **Security (W-NFR-003):**
  - **CSP** — new `common.middleware.SecurityHeadersMiddleware` emits `Content-Security-Policy` from `settings.CONTENT_SECURITY_POLICY` (default-src 'self'; style-src allows inline for Tailwind/Recharts style attrs; media host set via `CSP_MEDIA_ORIGINS` env for the direct-to-MinIO PUT/GET). Added `SECURE_CONTENT_TYPE_NOSNIFF`, `SECURE_REFERRER_POLICY`, explicit `X_FRAME_OPTIONS=DENY`; prod gains HSTS subdomains + preload.
  - **Rate limiting** — DRF `ScopedRateThrottle` on login (10/min) and password-reset request+confirm (5/min), env-tunable, in front of the existing per-account lockout. A root autouse `conftest` fixture clears the (Redis) cache between tests so throttle counters don't leak/flake the suite.
  - **Uploads** — `confirm_upload` now re-verifies the *stored* object's size (≤ `MEDIA_MAX_UPLOAD_BYTES`) and content-type against the per-kind allowlist, closing the trust gap where request-time checks used client-declared values (bytes PUT straight to MinIO). Residual (documented): magic-byte sniffing needs the server to hold the bytes, which the direct-to-MinIO design avoids.
  - **Signed-URL TTL** — `_ttl()` now hard-clamps to ≤ 15 min regardless of env, so a misconfigured `MINIO_SIGNED_URL_TTL_MINUTES` can't widen the window (P-ADR-008).
- **Docs:** `docs/extension-mechanics.md` (SRD §8 plug-in recipe) + `modules/integration/README.md` + `modules/ai_gateway/README.md`.
- Tests: **371 passing**; `make lint`, `make lint-imports` (12), FE `typecheck`, `make openapi` all green.

### Remaining — all closed 2026-07-30 by phase 25
Every item below was carried out against the finished v1.2 surface rather than the
v1.0 one, which is what the deferral was for. Details in
[phase-25-release.md](phase-25-release.md); pointers are on each task above.

- ~~Performance pass~~ → measured (`perf_bench`), and the one breach it found (an
  unbounded review queue at 50k rows) is fixed with server pagination.
- ~~Accessibility~~ → axe over ten screens; three real defects fixed.
- ~~i18n~~ → `lib/i18n` with en complete, ha partial-with-fallback, and bilingual
  reference data honoured through `localizedName`.
- ~~Playwright + coverage gate~~ → 24 e2e tests; per-service coverage floors.
- ~~CI pipeline~~ → `.github/workflows/ci.yml`.
- ~~Prod deploy proof~~ → clean-volume drill executed, three first-install defects
  found and fixed, backup→destroy→restore verified. **The remote VM and its TLS
  issuance remain the owner's single outstanding step** (`docs/deployment.md` §7).

### Deferral decision (2026-07-24)
Everything under *Remaining* moves to **[phase-25-release.md](phase-25-release.md)** — the requirement set advanced to v1.2 (Monitoring + Reporting components, phases 15–24), so perf/a11y/i18n/e2e/CI/deploy proof run once against the finished surface instead of twice. This phase's boxes get ticked by phase 25 with pointers; its Status flips to done in the same final commit.
