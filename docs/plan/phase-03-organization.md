# Phase 3 — Media, Organization Onboarding (MOB-03), ToR (MOB-01), PDF Foundation

## Status: done

## Goal
Fresh-instance onboarding works end-to-end (Government Recognition gate), the Organization Profile shows compliance progress, the ToR page ships, and the first branded PDF export lands.

## Requirement IDs
W-SYS-003, W-SYS-030 (PDF path), W-MOB03-010..050, W-MOB01-010..040, W-BE-013 (WeasyPrint part), W-BE-014.

## Depends on
Phases 1, 2 (states/LGAs, regulatory authorities dropdowns).

## Tasks
- [x] `media_svc`: `MediaObject` model (sha256, bucket key, mime, size, kind, uploaded flag); `POST /api/v1/media/uploads` issues MinIO signed PUT URLs (TTL ≤ 15 min, W-NFR-003); MIME/type/size validation; confirm-upload endpoint
- [x] `media_svc`: Celery task — EXIF strip (keep capture time + intentional geotag per §10.3) and thumbnail generation
- [x] `organization`: `Organization` singleton (only `org_name` required; MOB-03 content in `profile` JSONB; `compliance` JSONB `{element: {supplied, mov_media_ids[]}}` over the 18 elements); singleton enforced by a unique sentinel column
- [x] `organization`: `CompletionService` — compliance % = supplied/18, per-element checklist; recompute on profile PATCH (W-BE-014)
- [x] `organization`: `ToRDocument` versioned model (one active per org); edit gated by `manage_tor` (W-MOB01-020); seed the 6 standard key responsibilities; audit every edit (W-MOB01-040)
- [x] `reporting`: `ExportService` v1 — WeasyPrint render of a Django template with org letterhead + logo (W-SYS-030); export audit events; ToR PDF endpoint
- [x] Onboarding gate: server-signalled flag (`GET /organization/onboarding-status`) consumed by the FE router guard (W-SYS-003 / W-MOB03-010)
- [x] FE: `/onboarding` — org-name entry + 18-element checklist with per-element supply panel + MOV FileDrop (signed-URL flow) + compliance progress bar
- [x] FE: `/organization` profile page (render + compliance bar + "Provide now" actions + logo upload)
- [x] FE: `/tor` — printed-layout display, permission-gated edit mode, PDF export button
- [x] `make openapi` regenerated

## Acceptance
- [x] pytest: completion % math across 0/18 → 18/18 incl. MOV attachment states
- [x] pytest: signed-URL issuance validates MIME/size; TTL ≤ 15 min; integration test against docker-dev MinIO
- [x] pytest: ToR versioning (edit creates version, one active), permission gate
- [x] pytest: onboarding-gate redirect flag until org_name saved, lifted after
- [x] Manual: fresh DB → first login lands on `/onboarding`; save org name → gate lifts; upload logo + one MOV; export ToR PDF with letterhead (verified via live-server smoke test)

## Notes / decisions log
- **The "18 elements" is derived, not enumerated verbatim in the SRD.** The MOB-03 field table has 19 rows; we take the 18 elements as those rows **minus `org_name`** (the mandatory onboarding baseline, always supplied before you proceed — not something you "progress" toward). Encoded in `organization.enums.ComplianceElement`. **Flag for eHA to confirm** (the alternative reading excludes `org_logo`). The enum order drives the onboarding checklist layout.
- **Organization is a singleton** enforced by a unique sentinel column (`singleton=1`); services use `get_or_create(singleton=1)`. First-super-admin bootstrap is the deployment-seeded admin + the onboarding gate (no separate bootstrap requirement). Since there is exactly one row, only `org_name` and `logo_media_id` are columns (hot: gate + PDF letterhead); all other MOB-03 content lives in `profile` JSONB keyed by element (§5.2 hybrid model).
- **New permission `manage_organization`** added to `identity.enums.Permission` and granted to Instance Super Admin + Programme Manager via data migration `identity/0004_grant_manage_organization` (the documented per-phase pattern for extending system roles). ToR edits use the existing `manage_tor`.
- **Media references are soft UUIDs**, resolved to short-lived signed GET URLs on demand via `media_svc.services.MediaService.resolve_download_urls` — organization never imports media models or touches the bucket. (Media refs are never aggregated/joined for reporting, so this does not contradict the Phase 4 real-FK rule for geo.) MOV ids live in the compliance JSONB per element; the logo is a column.
- **EXIF policy** (architecture §10.3): strip everything **except** capture time (DateTime/DateTimeOriginal/DateTimeDigitized) and the intentional GPS geotag; a 400px thumbnail is generated. Implemented in `media_svc.services.process_image` (synchronous core; the Celery task just delegates, so it is testable without a broker).
- **ToR PDF renders synchronously and streams** `application/pdf` (a single small document). The Celery + download-link async path (W-SYS-031, > 5k rows) is deferred to the Phase 4 bulk-export ExportService v2. `reporting` (top layer) imports `organization.services` to fetch the ToR + org for the branded template; WeasyPrint is imported lazily.
- **ToR `location_state`/`location_lga`** are real string-ref FKs to refdata (per the Phase 4 geo-FK decision), `on_delete=PROTECT`. The ToR edit form currently omits the geo pickers (optional fields) — a follow-up; the field types for rich MOB-03 element widgets (multi-select for thematic_areas etc.) are likewise rendered as generic text for now and flagged for enhancement.
- **WeasyPrint native libs** (`pango cairo gdk-pixbuf libffi`) were installed via `brew` — the documented macOS setup step; the Dockerfiles already carry them. **MinIO integration tests** skip gracefully when the server is unreachable via `common.testing.requires_minio`, so `make test` is green with or without docker-dev.
- Coverage: media_svc.services 88%, organization.services 95%, reporting.services 89%; full suite 155 tests green (`make test`, `make lint`, `make lint-imports`, `make openapi`, fe typecheck/build).

### Post-release — a media host the browser cannot reach (2026-08-06)

User testing on a deployed instance: *"I can't upload an organization photo, and the one I uploaded
yesterday shows as a broken image."* Both halves are one cause, and it is configuration — but the code
was complicit in making it undiagnosable.

- **Not** an expiring stored URL (the usual suspect): `Organization.logo_media_id` holds an id and
  `get_profile` mints a fresh presigned URL per read, so the 15-minute TTL never reaches the DB. The cause
  is `MINIO_PUBLIC_ENDPOINT` unset, so URLs are signed for the API's own `127.0.0.1:9000`: the browser's
  direct PUT cannot reach it, an HTTPS page blocks it as mixed content, and `img-src`/`connect-src` are
  derived from the same wrong value — every upload fails and every stored photograph breaks at once.
- `docs/deployment.md` §troubleshooting already described this symptom verbatim, which is the point:
  documentation did not prevent it. **`media_svc/checks.py`** now fails `manage.py check` when `DEBUG=False`
  and the signing host is unset, identical to the internal one, or loopback, and warns when a split host is
  signed as plain `http`. `media.localhost` still passes, so the deployment drill in the Caddyfile is
  unaffected. This failure leaves *nothing* in the server log — a startup error naming the variable is the
  only thing that turns it into a five-minute fix.
- **The 2 MB logo cap was enforced one request too late.** `FileDrop` toasted "Uploaded" and `patchProfile`
  then refused with *"Logo must be ≤ 2 MB"*, because the platform-wide media cap is 25 MB. A phone photo is
  3–8 MB, so the ordinary case uploaded, orphaned an object, and never attached. `FileDrop` takes `maxBytes`
  and checks before a byte leaves the browser.
- **`accept` was narrower than the server** in one direction and wider in another: `webp` is allowed and was
  not offered, while an iPhone's default HEIC is not allowed and the picker simply greyed it out. Added
  `webp`; HEIC is now stated in the UI rather than left to be discovered. Server-side HEIC conversion was
  deliberately *not* added — it needs a new decode dependency and is the owner's call.
- A logo that is stored but unreachable now says so, instead of rendering the browser's broken-image icon
  identically to "no logo yet".
