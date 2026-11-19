# Phase 1 — Identity, RBAC & Audit Spine

## Status: done

## Goal
Anyone can log in; every write is auditable; the permission machinery every later phase relies on exists. Session auth per W-SYS-001; permission checks live in services, never only in views.

## Requirement IDs
W-SYS-001, W-SYS-002 (geo-scoping hooks stubbed until Phase 2), W-SYS-004, W-SYS-041 (write path), W-BE-002.

## Depends on
Scaffold (Phase 0).

## Tasks
- [x] `identity`: custom `User` model (UUIDv7 via `common.mixins`, email login, phone, language pref); set `AUTH_USER_MODEL` **before first migrate of anything else**
- [x] `identity`: `Role` (name + permission-code list, admin-editable) and a `Permission` catalogue enum in `enums.py` (e.g. `manage_tor`, `edit_community_mapping`, `review_submissions`, `manage_reference_data`, `view_dashboards`, …) — extend per phase
- [x] `identity`: `GeoScopeAssignment` model shell (user FK; state/LGA/ward/project FKs land in Phase 2) 
- [x] `identity`: `authorize(user, permission, scope=None)` service helper — the single gate all services call (W-SYS-002)
- [x] JWT: SimpleJWT wired for 15-min access + rotating refresh delivered in an **httpOnly cookie** (custom token views), logout = blacklist; login/logout/refresh endpoints under `/api/v1/auth/`
- [x] Lockout: 10 failed attempts → locked 30 min or until admin unlock (W-SYS-001); store failure counter on user or cache
- [x] Password reset by email (console backend in dev)
- [x] PII convention: `PIIField` marker / `pii=True` on serializer fields + a serializer mixin that strips PII fields for donor-role sessions (W-SYS-004 — structural, not UI)
- [x] `audit`: `AuditEvent` append-only model (actor, verb, entity type/id, payload sha256, ip, ts) + `AuditService.record()`; wire login/logout/refresh/lockout events
- [x] FE: auth provider (refresh-on-401 interceptor in `lib/api/client.ts`), login page, app shell (sidebar/topbar), permission-driven nav (W-UI-006)
- [x] FE: `/settings/users` and `/settings/roles` CRUD screens
- [x] `make openapi` regenerated; commit the typed client

## Acceptance
- [x] pytest: token issue/refresh/rotate/blacklist lifecycle; lockout after 10 fails + cooldown unlock
- [x] pytest: `authorize()` grants/denies by role bundle; service without permission returns `error_code=FORBIDDEN`
- [x] pytest: donor-role serializer output contains zero `pii=True` fields (structural test)
- [x] pytest: audit rows written on login/logout with payload hash
- [x] Manual: login on FE → shell renders → users/roles CRUD round-trip; expired access silently refreshed

## Notes / decisions log
- **RBAC design chosen: SRD-native, not the xchangebox/shinobi reference.** Shinobi enforces in a view mixin with a maker-checker workflow and per-permission monetary limits — a fintech shape that contradicts W-SYS-002 (service-layer gate), the `TextChoices` catalogue convention, and geo-scoping. We kept only its good ideas: audit-on-every-protected-action, an idempotent seed for the catalogue, and per-request permission caching (shinobi re-queried per request).
- `Permission` is a `TextChoices` enum in `identity/enums.py`; `Role.permissions` is a Postgres `ArrayField` of codes (P-ADR-010 → Postgres-only, so ArrayField over JSONField), validated against the enum in the model `clean()` and the serializers.
- **User inherits `ModelMixin + AbstractBaseUser + PermissionsMixin`.** `UserRole` is an explicit through model (not the implicit M2M table) so each grant carries a UUIDv7 pk + `created_by` (W-BE-002); this forced `through_fields=("user","role")` because `ModelMixin.created_by` is a second FK to User.
- **`authorize()` returns the service-result dict directly** — a denial (`error_code=FORBIDDEN`/`UNAUTHORIZED`) is forwarded unchanged and mapped to 403/401 by `APIResponse.from_service`. Effective permissions are one query, memoized on the user instance (per-request cache, no Redis).
- **Lockout on User DB fields** (`failed_login_attempts`, `locked_until`), not cache: W-SYS-001 requires admin unlock (a visible field write) and it keeps `make test` free of a Redis dependency. Added `ACCOUNT_LOCKED` (+`VALIDATION_ERROR`) to `common/exceptions.py` `error_status_map`.
- **JWT refresh cookie** `commr_refresh`: httpOnly, `SameSite=Lax`, `Secure=not DEBUG` (forced True in `prod.py`), `Path=/api/v1/auth`. Access token returned in the body for the SPA to hold in memory. Custom token views (not stock SimpleJWT) so the envelope + lockout + audit run.
- **Audit via direct `AuditService.record()` calls, not signals** (signals can't distinguish verbs or carry ip, and fire on fixtures). Added `AuditService.exists()/count()` as the public query API so other modules' tests never import `audit.models`. `payload_hash` = sha256 of canonical JSON of the validated input dict.
- **PII marker survives DRF field deep-copy** by retyping the field to a cached `pii=True` subclass (an instance attribute is lost when DRF rebuilds fields on serializer init). The mixin keys on the `view_pii` permission code, not role name — so any role without it is PII-free by construction; the Donor role is guarded from ever gaining it.
- **DB recreation was required**: the dev DB had already migrated against the default `auth.User`, so swapping `AUTH_USER_MODEL` needed a `dropdb && createdb && make migrate`. On any existing environment, recreate the database when pulling this phase.
- **import-linter**: added the missing `audit.models is private` contract, and set `allow_indirect_imports = "true"` on **all** per-module `*.models is private` contracts. Without it the services pattern is illegal — any higher module importing a lower module's `services` (which imports its own models) creates an indirect chain the forbidden contract would flag. W-BE-001 forbids *direct* model imports, which is exactly what these now enforce.
- **Response typing**: auth/identity endpoints annotate `@extend_schema(responses={200: None})`, so the generated `schema.d.ts` carries paths but not response-body shapes; the FE uses hand-written interfaces for the envelope `data`. Registering output serializers with drf-spectacular to generate those shapes is deferred (not required by this phase's acceptance).
- Seed roles (SRD §1.4) are created by data migration `identity/0002_seed_system_roles`, `is_system=True`, idempotent. Super Admin is seeded with the full Phase-1 catalogue; **each later phase that adds permission codes must append them to the system roles in its own migration.**
- A verification superuser `live@test.local` was created in the dev DB during manual testing — delete it before any shared use.

### Post-release — deactivation was a one-way door in the UI (2026-08-06)

User testing: *"When a user is deactivated there's no option to reactivate. Also, a Delete User button
would help."*

- **Reactivate was purely a missing affordance.** `UserService.update_user` has always accepted
  `is_active`, the route exists, and `features/identity/api.ts` even had `updateUser` written — it was
  never imported. An inactive row rendered the "Inactive" badge and *no actions at all*.
- **Delete now exists as `POST /identity/users/<id>/archive`** → `UserService.archive_user`, a soft delete:
  the account leaves the list and can never sign in, but the row stays. That is deliberate, not a
  half-measure — `audit.AuditEvent.actor` is `SET_NULL` with an `actor_email` snapshot specifically so a
  departure cannot rewrite history (W-SYS-041), and `created_by` FKs from every module point here, so
  dropping the row would strip authorship from every record the person ever created. Confirmed in the UI,
  with copy that says what survives.
- A separate route rather than overloading `DELETE`, which already means *deactivate* to the SPA;
  promoting it would have turned a reversible button into an irreversible one.
- `update_user` refuses `is_active: True` on an archived user — otherwise a deleted account could be
  revived by id while staying invisible to the list.
