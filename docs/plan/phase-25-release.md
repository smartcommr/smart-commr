# Phase 25 — Hardening & release (closes phase 14)

## Status: ☑ complete — one item is explicitly the owner's (a real VM for the TLS/fresh-host deploy; see §7 of `docs/deployment.md`)

## Goal
Everything deliberately deferred from phase 14, run once against the finished v1.2 surface, plus the new-scope equivalents. Ends with a releasable, fresh-VM-deployable instance and every phase file flipped to done.

## Requirement IDs
W-NFR-001..008, P-QA-3, P-QA-8; phase-14 leftovers (decision 2026-07-24).

## Depends on
All phases.

## Tasks
- [x] **CI pipeline** (from phase 14): black/flake8, import-linter, pytest with coverage gate ≥ 85% on services (ScoringService 100% branch), vitest, Playwright, `fe-build`, licence audit (P-ADR-009 — including AI model licences) — `.github/workflows/ci.yml`, five jobs each failing for one reason
- [x] **Performance pass** (W-NFR-001/002): measured, not assumed — `manage.py perf_bench` seeds the requirement's 10k rows and reports p50/p95 per scenario against the targets. Every scenario passes at 10k; at 50k the review queue breached (550 ms vs 500 ms) and now **pages on the server**, taking it to 45 ms. Bundle budget scripted (`frontend/scripts/bundle-budget.mjs`): 168.6 KB gz initial load of a 300 KB budget, Recharts correctly lazy. No new indexes were needed — the numbers said so
- [x] **Accessibility** (W-NFR-004): axe (WCAG 2.1 A/AA) over ten screens, run for real in Chromium; serious/critical findings fail the build. Three defects found and fixed — sidebar section label at 3.76:1, the shared `warning` Badge at 3.99:1, and a per-row status dropdown with no accessible name. Keyboard support in RepeatableGrid is pinned by vitest (increment 1)
- [x] **i18n** (W-NFR-005): `frontend/src/lib/i18n` — dotted-key catalogues, interpolation, one/other plurals, and English fallback so a partial locale never breaks a screen. English complete for the shell, auth, capture and review surfaces; Hausa a reviewed-vocabulary-only first pass that says so in the file. Bilingual reference data honoured via `localizedName()` (the geo cascades read `name_ha` when the locale is Hausa). Language switcher in the account menu, defaulting to the user's stored preference
- [x] **Playwright happy paths** (W-NFR-007): 24 tests across 8 specs, run against **Django serving the built SPA** (not the Vite dev server). Covers the original core flows plus the tracker stale-version conflict (raced across two real browser pages), the campaign dashboard's approved-only actuals, weekly report → official pool → PDF, and the payment-sheet masked-role check
- [x] `seed_demo` extended with monitoring, campaign, and reporting data so a demo instance shows the full v1.2 surface — via `seed_demo_monitoring` / `seed_demo_reporting`, dispatched with `call_command` so each app seeds (and purges) only the tables it owns
- [x] `docker-compose.prod.yml` proven from **clean volumes** (`down -v` → `up -d --build`), with `docs/deployment.md` as the ≤ 30-step runbook (P-QA-3) and the backup/restore drill **executed**, not just written. Three first-install defects found and fixed. The remote-VM + TLS half is flagged as the owner's step rather than quietly ticked
- [x] **Pre-approval corrections — `supersedes` on the push record** (M-MOB05-040, M-DATA-003, contract §7.6): mobile-blocking gap found by the Flutter team, closed here rather than in a later phase because a device had no correct way to correct a delivered record
- [x] Sync-contract doc final review: v1 frozen with a status header — every §7 extension is additive, so a handset built against original v1 still works; the one open question (`supersedes` window) is named. OpenAPI regenerated; the rendering and integration contracts are cross-linked from it
- [x] Flip phase 14's remaining boxes (with pointers here), then flip 14, 15–25 Status to done — this file and the overview table in the same final commit

## Acceptance
- [x] CI green wall on a fresh clone — the workflow is authored and every job's command verified locally; the first hosted run happens on the owner's fork (no CI runner here)
- [x] ≤ 30 CLI steps (27, four of them optional Docker install); restore drill **passes** — backup → destroy → restore verified row-for-row and object-for-object. ⚠️ **Fresh-VM + TLS not rehearsed**: no VM in this environment. `docs/deployment.md` §7 states exactly what is and is not proven
- [x] axe pass on ten core screens (serious/critical = build failure); bundle budget met at 171.0 KB gz of 300
- [x] Full pytest + vitest + Playwright suites green; coverage gate enforced in CI
- [x] Overview table: every phase ☑

## Notes / decisions log
- Phase-14 items were deferred here by decision 2026-07-24 (recorded in phase-14 and the overview): running perf/a11y/i18n/e2e once against the finished surface instead of twice around the Monitoring/Reporting build.

### Pre-approval corrections (`supersedes`) — closed 2026-07-29

**Why it was urgent.** The Flutter team reported shipping M-MOB05-040 ("add/edit own records
until approved") narrower than the SRD asks: a record can only be withdrawn while it still
sits in the device outbox. Their diagnosis was right, and the gap was wider than reported —
the backend had **no correct path at all** for correcting a delivered record:

- re-pushing the same `client_uuid` hit the idempotency branch, which returns the stored
  record and **silently discards the corrected payload** — the device is told "already
  recorded";
- pushing a new `client_uuid` produced a second submission, and `materialize_stakeholder`
  keys on `source_submission_id`, so approval created a **second stakeholder** in the
  supervisor's matrix;
- `Submission.supersedes` had existed since phase 5 and `sync-contract §4` had documented
  after-rejection versioning since v1 — **nothing anywhere populated it.** The documented
  path was unimplemented too.

Their decision to ship the narrow window was the right call: a duplicate stakeholder in a
supervisor's matrix is worse than a short edit window. Their interim behaviour needs no
rework — the device widens the window and keeps the outbox path as a no-round-trip shortcut.

**Why the SRD didn't catch it.** M-MOB05-040 promises editing "until approved" while
M-DATA-003 only defines a mechanism for edits *after rejection*. The `synced → approved`
window was never specified. Recorded in the overview's standing risks for eHA.

**The window closes at `under_review`, not at `approved`.** Marginally narrower than
M-MOB05-040's wording, and deliberate: pulling a record out from under a reviewer costs them
real work and makes the review trail read as though the record changed under their hands.
M-DATA-003's single-owner stance is the tie-breaker. **Pending eHA confirmation** — if they
want the literal reading, the change is to allow `under_review` and release the reviewer's
claim, and the refusal message is the only thing that has to move.

**Additive, so the server ships ahead of the app** (§7.6, not a v2 bump): an optional request
field plus one terminal state that is only reachable on a record the sending device itself
superseded. A client that never sends the field cannot even receive the state.

**Two designs rejected, so nobody reaches for them later:**
- *A `mob05_stakeholder_update` delta channel* (the MON-01 `register_delta_handler`
  precedent) — would let a device mutate approved programme data with no review, breaking
  the review gate (§7.5). It is the right shape only if eHA later wants stakeholders to be
  living records like MON-01 trackers.
- *Letting a same-`client_uuid` re-push update the payload* — cheapest, and it destroys the
  P-QA-2 idempotency guarantee the whole sync design rests on, since a retried batch would be
  indistinguishable from an intentional correction.

**No materializer changed.** Only approved records materialize and `superseded` has no edge
to `approved`, so the duplicate is impossible by construction rather than by a filter someone
must remember. Pinned by a test in `mobilization` (the two modules cannot import each other,
so the guarantee needs stating on both sides).

### Increment 1 (2026-07-30) — CI, quality gates, performance, demo seed

**CI** (`.github/workflows/ci.yml`) — five jobs, each with one reason to go red:
`quality` (black/flake8/import-linter), `backend` (pytest on real Postgres+Redis,
`makemigrations --check`, coverage gate), `frontend` (typecheck, vitest, build,
bundle budget), `licences`, `e2e` (Playwright, wired for increment 2). `AI_TIER` is
unset everywhere: the tier is optional and the suite must pass without it (P-ADR-006).

**Coverage gate** — `--cov-fail-under=85` on the aggregate *plus*
`scripts/coverage_gate.py`, which enforces the floor **per `services.py`** and
ScoringService's 100% branch requirement. An aggregate hides the thing worth
catching: one module rotting while a well-tested neighbour carries the average.
Two modules were under the per-file floor and are now over it, with tests that were
worth writing on their own account — `media_svc` 82 → 95% (the phase-14 upload
re-verification control had *no* coverage) and `mobilization` 84.8 → 89.5%.

**Licence audit** (`scripts/licence_audit.py`, P-ADR-009) — Python distributions,
`node_modules`, and the **configured AI models**. Dependency-free by construction.
Five Python packages needed hand adjudication and each carries the licence relied on
plus the reason (all weak copyleft consumed unmodified: pyphen's MPL branch,
psycopg2, python-crontab, python-dateutil, ptyprocess). The model gate is the useful
half: pointing `AI_VISION_MODEL` at an undeclared model **fails the build**, which is
exactly the standing risk the overview records about model selection.

**Performance** — `manage.py perf_bench` measures rather than asserts. At the
requirement's 10k rows every scenario passed; pushing to 50k exposed the one real
defect: `list_queue` returned the *entire* backlog (550 ms vs the 500 ms target), and
W-NFR-001 names "server pagination" for precisely this reason. The queue now returns
one bounded page plus the total count — **45 ms at 50k**, and the review page grew a
pager. Response shape changed from a bare array to `{items, count, limit, offset}`
(FE + tests + OpenAPI updated). No index changes were needed anywhere; that is a
measurement, not an assumption, and `perf_bench` is how it stays one.

**A defect class found while writing the coverage tests.** Django creates PostgreSQL
FKs `DEFERRABLE INITIALLY DEFERRED`, so a row referencing a geo id that does not
exist saves happily and only fails at `COMMIT` — *after* the `except IntegrityError:`
that was written to catch it. Five handlers across three modules were therefore dead
code: two web paths meant to answer `VALIDATION_ERROR` returned 500s, and three
materializers meant to degrade gracefully would instead have rolled back **the
reviewer's approval**. `common/db.py::assert_constraints()` (savepoint + explicit
check) makes them reachable; `monitoring/tests/test_deferred_constraints.py` keeps
them that way. `projects.materialize_community` already did this by hand — the fix
generalizes what one module had discovered and the others had not.

One consequence worth recording: `materialize_supervision_visit`'s fallback nulled
`community_id`, but that column is `NOT NULL` — it could never have run. MON-02 now
**skips** the visit with a warning (the `materialize_community` precedent) instead of
pretending a visit to nowhere is a record.

**Demo seed** — `seed_demo` now covers the v1.2 surface by dispatching to
`seed_demo_monitoring` and `seed_demo_reporting` with `call_command`: `mobilization`
sits below both, so it cannot touch their tables, and a runtime dispatch keeps the
boundary intact for a piece of dev tooling. Campaign rows go through the **real
materializer**, so no tally exists without an approval behind it. Adding them broke
the seeder's idempotency (an executed DIP day is PROTECTed by its tally, W-REP-007);
each app now purges what it owns before a rebuild.

Frontend test harness added (vitest + Testing Library): 19 tests over the shared
surface — `RepeatableGrid` keyboard contract and row algebra, `DataTable`'s four
states, and the API client's refresh-and-replay (including the single-flight refresh
under concurrent 401s). Feature screens are left to Playwright in increment 2.

**Verification:** 860 pytest · 19 vitest · `make lint` · `make lint-imports` (17
contracts) · typecheck · build · bundle budget · licence audit — all green.

### Still open (increments 2–3)
- Playwright happy paths + axe accessibility, run for real (increment 2).
- i18n infrastructure + core screens (increment 3, scope confirmed 2026-07-30).
- `docker-compose.prod.yml` proven locally from clean volumes, ≤30-step install doc,
  backup/restore drill executed (increment 3). **A true remote-VM deploy stays an
  owner task** — there is no VM in this environment, and that half of P-QA-3 cannot
  honestly be ticked from here.
- Sync-contract final review + phase-14/15–25 status flips (last increment).

### Increment 2 (2026-07-30) — Playwright + axe, run for real

24 e2e tests over 8 specs, plus an axe pass on ten screens. They run against Django
serving `frontend/dist` on :8010 — the artifact a deployment ships, not the Vite dev
server, and a dedicated port so a running `make docker-dev` stack cannot silently
become the system under test.

**Five real defects, none of which any unit test could have caught.** That ratio is
the argument for the suite:

1. **The report PDF button was broken for every user.** It was an `<a href>` to a
   JWT-protected endpoint; the access token lives in memory (W-SYS-001), so a plain
   link sends no `Authorization` header and the API answered **401**. Fixed by
   routing it through `downloadBinary`, which the DIP Excel export already used —
   the infrastructure existed, this one button just wasn't using it.
2. **The theme guard was disabled in production by our own CSP.** `frontend/index.html`
   runs a small inline script so a dark-theme instance does not flash white; the
   policy said `script-src 'self'` with no hash, so the browser refused it on every
   production load. Invisible in dev, where Vite serves the page without Django's
   headers. Fixed by allowing that one script **by hash** (never `unsafe-inline`),
   with a test that recomputes the hash from the file so the two cannot drift.
3. **A stale-closure race in the community mapping form.** Every field did
   `setForm({ ...form, … })` from a render closure, so selecting a ward and
   immediately typing the settlement name dropped the ward — while the Radix trigger
   still displayed it, because `value={value || undefined}` quietly makes the select
   uncontrolled. The user saw a filled-in form and a disabled button with no
   explanation. All 19 occurrences across four files are now functional updates, and
   the cascading selects are keyed on their parent so a reset visibly clears.
4. **Three accessibility violations** (W-NFR-004): the sidebar's section label at
   3.76:1, the shared `warning` Badge at 3.99:1 (every warning badge in the product),
   and the MON-01 per-row status dropdown with no accessible name — a screen-reader
   user heard "combobox" with no way to tell which activity it belonged to.
5. **`seed_demo` was not idempotent for reporting.** `PaymentSheet.project` is
   SET_NULL, so deleting the demo project orphaned its sheets instead of removing
   them; six identical sheets had accumulated. Each app now purges what it owns.

**Two things the suite taught us about the product, both of which the product got right:**

- *A shared Playwright `storageState` cannot work here.* Refresh tokens rotate and
  the old one is blacklisted on use, so a saved session is single-use and the second
  context to present it is correctly rejected. The suite signs in per test instead.
- *The login rate limit (10/min) will throttle any suite that signs in per test.*
  Raised for the e2e server only; the real limit stays asserted by
  `test_login_endpoint_is_rate_limited`, which is a steadier place to prove it.

Also added: `05-console-and-csp.spec.ts` fails the build on any unexpected browser
console error or CSP violation — that is how defect 2 surfaced, and it is cheap
insurance against the next one.

**Verification:** 861 pytest · 19 vitest · **24 Playwright** · 10 axe screens · lint ·
import-linter (17 contracts) · typecheck · build · bundle budget (168.6 KB of 300).

### Increment 3 (2026-07-30) — i18n, the deployment drill, and the freeze

**i18n (W-NFR-005).** `frontend/src/lib/i18n` — about 120 lines rather than i18next,
because what the product needs is lookup, interpolation and a one/other plural, and
40 KB of library against a 300 KB budget aimed at a 2G connection is a poor trade.
`t()` is the only thing the app sees, so swapping the implementation later is
contained. English covers the shell, auth, capture and review surfaces. **Hausa is a
first pass covering common UI vocabulary only, and the file says so in `_meta`** —
programme terms (Terms of Reference, Dissemination, Screening, Ward vs Settlement,
every tool name) are deliberately *absent* rather than guessed, because a
plausible-but-wrong word on a mobilizer's screen is worse than the English they
already recognise. Missing keys fall back to English by design, so a partial
catalogue is a supported state. eHA completes it; no redeploy is needed for the
*data* half, since option-list and geo labels live in the database (`name_ha`) and
are edited in Reference Data (W-SYS-012).

**The deployment drill (P-QA-3).** `docker-compose.prod.yml` brought up from genuinely
clean volumes under its own compose project, seeded, verified, backed up, destroyed
and restored. It found three defects, every one of them on the path a first-time
installer walks — and none of them reachable by any test in the suite:

1. **`depends_on` does not wait for readiness.** `web` ran `migrate` against a
   Postgres that had started but was not yet accepting connections, and died. It only
   bites on a cold host — a first install, or a VM slower than a developer's laptop.
   Fixed with healthchecks on db/redis/minio and `condition: service_healthy`.
2. **`collectstatic` failed with EACCES on a first install.** The image runs as
   `appuser`, but a named volume mounted onto a path the image does not contain is
   created root-owned — so `/app/staticfiles` was unwritable and the SPA served no CSS
   or JS at all. Existing installs never saw it; their volumes predate the non-root
   user. Fixed by creating the mount points in the image.
3. **nginx cached the upstream IP, so every upgrade broke the site.** `upstream` names
   resolve once at startup; a recreated `web` container gets a new IP, and nginx went
   on proxying to nothing while the app was perfectly healthy. Restarting nginx
   "fixed" it — exactly the folklore a deployment should not need. Fixed by resolving
   through Docker's DNS with the upstream in a variable; verified by recreating `web`
   and watching nginx recover unaided.

Also added because the runbook needed them to be real rather than aspirational:
`/healthz` (db + cache + storage, unauthenticated, terse by design, and *reporting*
the optional AI tier without ever failing on it), `scripts/backup.sh`,
`scripts/restore.sh`, and `scripts/generate_secrets.py`.

**What is *not* proven, stated plainly.** There is no VM in this environment, so the
fresh-host install (steps 1–3) and TLS issuance against a public DNS name were not
rehearsed. `docs/deployment.md` §7 lists exactly what was executed and what was not,
rather than letting a green checkbox imply more than was done.

**Freeze.** Sync contract v1 reviewed and headed with its release status — all §7
extensions are additive, so a handset built against the original v1 still works, and
the single open question (`supersedes` closing at *claim* rather than *approval*) is
named for eHA. OpenAPI regenerated; rendering and integration contracts cross-linked.

**Verification:** 864 pytest · 27 vitest · 24 Playwright · 10 axe screens · lint ·
import-linter (17 contracts) · typecheck · build · bundle budget (171.0 KB of 300) ·
licence audit · a clean-volume production stack that came up, served, backed up and
restored.

### Follow-up (same day) — Caddy as the default edge

Asked whether nginx-proxy + acme-companion could provide TLS. It could, but it wants
`/var/run/docker.sock` in an internet-facing container, which on a single VM holding
health PII under NDPA 2023 is a root-equivalent escalation path to accept for a
convenience — and avoiding it means a third container (docker-socket-proxy) to guard
the second. Meanwhile the SAD already names **`Caddy (default) or Nginx`** for the
edge, with "Automatic TLS" as its stated responsibility, and two facts made the swap
nearly free: WhiteNoise is already in the middleware chain (so the edge need not
serve `/static/`), and nothing writes to `MEDIA_ROOT` (media is MinIO signed URLs,
P-ADR-008 — the old `/media/` alias was vestigial). The edge's whole job is TLS plus
one proxy pass.

So the edge is now Caddy: one container, a ~25-line Caddyfile, no Docker socket, and
**no TLS step in the runbook at all** — install drops from 27 commands to 22, and the
four-step certbot dance (bring nginx up, issue, hand-edit the 443 block, restart)
disappears. nginx + certbot stay available behind `--profile nginx-edge` for anyone
who wants that config surface or already runs nginx.

One defect found and fixed while proving it: the `reverse_proxy` health probe dialled
with `Host: web:8000`, which `ALLOWED_HOSTS` correctly rejects (400), so Caddy
concluded its only upstream was down and served **503 for everything** while the
application was perfectly healthy. Fixed with `health_headers { Host {$DOMAIN} }` —
the probe presents the public host, and ALLOWED_HOSTS stays as tight as it should be
rather than being widened to satisfy a health check.

Rehearsed end to end with `DOMAIN=localhost` (Caddy's internal CA): certificate
issued, `/healthz` and the SPA and the 535 KB asset bundle served over TLS, HSTS
present, HTTP/2 negotiated, http→https redirect in place. Then `web` was forced onto
a different container IP (`172.21.0.6 → 172.21.0.8`, by parking a squatter on the old
address) with Caddy untouched: 502 while the app booted, then 200s — the upgrade
failure mode from increment 3 stays fixed under the new edge. What remains unproven
is the same as before and no larger: the ACME round trip against Let's Encrypt on a
public DNS name.

### Follow-up — production had no working media at all (found writing the deploy guide)

Writing the server runbook meant checking every claim it would make, and one did not
survive: **media was broken in any real deployment**, and the drill had missed it
because the demo seed creates no media and my own check put an object into the bucket
server-side with `mc` rather than through a browser.

The chain: photographs are PUT and GET **directly between the browser and MinIO** over
signed URLs (P-ADR-008) — they never transit Django. But `docker-compose.prod.yml`
publishes no MinIO port, so there was no route from a browser to storage at all. And
even given a route, `_signing_client()` shared `MINIO_USE_TLS` with the internal
client, so the signature could not be minted for `https://` while the API spoke plain
HTTP to `minio:9000`. Uploads would fail and every photograph would render as a broken
icon — including the Tier-B review screen, whose entire job is comparing a
transcription against a photograph.

Three changes, and one more defect found while proving them:

  * `MINIO_PUBLIC_USE_TLS`, separate from `MINIO_USE_TLS`. The two genuinely differ in
    every deployment and one flag could not say so; the CSP media origin derives from
    the public one now, as it always should have.
  * A `MEDIA_DOMAIN` site block on the edge, proxying to `minio:9000`. A **subdomain**,
    not a path: SigV4 covers the whole canonical URI, so a prefix rewrite invalidates
    the signature and surfaces as `403 SignatureDoesNotMatch` — a routing bug wearing
    a credentials bug's clothes.
  * …which is exactly what my first attempt produced. I had added
    `header_up Host {host}`, and Caddy's `{host}` **drops the port**, so MinIO
    recomputed the signature over `media.localhost` while the URL was signed for
    `media.localhost:8443`. Caddy passes Host through untouched by default; the line
    was not merely unnecessary but actively wrong. Removed, with a comment saying why.

Verified the whole round trip through the edge over TLS: signed PUT → **200**, confirm
→ **uploaded**, signed GET → **200, 1829 bytes, image/jpeg**. Three tests pin the
scheme split, its default, and the CSP origin.

The deploy guide (`docs/deployment.md`) was rewritten around this: two DNS records
rather than one, a §5 verification list whose fifth item is the media round trip
("the logo upload *is* the media round trip"), and a troubleshooting table that names
the failure modes by the symptom an operator actually sees.

### Post-release — "Network Error" was the API client's own wording (2026-08-06)

The most expensive single line in this repo's user testing:

```ts
return (await res.json().catch(() => ({ status: false, message: "Network error", data: null })))
```

`res.json()` throws whenever the body is not JSON, which in production means a Django 500 page or an HTML
502/504 from the edge. So a **server crash** was reported to the user — and by the user to us — as a
connectivity problem. Two of the seven findings from that session (the option-list 500 and the media host)
were unreportable for this reason alone: there was no way to tell a crashed request from a dead button.

`client.ts` now names the status and sets `error_code: "NON_JSON_RESPONSE"`, with three bands, because the
first attempt (log everything) broke the e2e console gate and taught us why:

- **5xx** — `Server error (500). Please report this.`, and logged. The server broke and nobody finds out
  unless the user says so.
- **4xx** — `Request failed (401).`, *not* logged. An unreadable 4xx body happens benignly on every cold
  start: an anonymous visitor's `/auth/me` 401 has its body read cancelled when `onAuthLost` redirects to
  the login page. `05-console-and-csp.spec.ts` caught this immediately — a gate that cries wolf on every
  boot stops being a gate.
- **no status** — the only genuine `"Network error"`.

The duplicated copy in `features/refdata/api.ts` reuses the exported helper rather than repeating it.

The related trap is worth writing down: `api()` never rejects for an HTTP error, but a `fetch` rejection
propagates straight *through* it — so any mutation without `onError` fails in complete silence. That is
what made two separate defects present identically. Mutations touched in this round all have one now, but
the pattern is repo-wide and worth auditing when next in the area.
