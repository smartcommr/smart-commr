# Phase 53 — Project-scoped RBAC, the super admin, and "no permission" redirects

## Status: ☑ done (backend + web)

## Goal
A user sees only the projects they are assigned to — and only those projects' communities, plans, trackers, DIPs, reports, payment sheets, review queues, dashboards and exports. A page they may not see sends them home with "You do not have permission to view this page." A super admin is exempt from every RBAC restriction. Asked for 2026-10-11.

## Requirement IDs
W-SYS-002 (authorization at the service layer), W-SYS-024 (project assignment), W-UI-006 (routes render only when the session allows).

## Depends on
1 (identity), 4 (projects/communities), 26 (project assignment).

## Tasks
- [x] `identity.is_super_admin` — `is_superuser`, **or** a holder of the seeded system role "Instance Super Admin" (`SUPER_ADMIN_ROLE_NAME`); role holders carry the whole permission catalogue, so they pass `authorize()` without an audited bypass (a role-less superuser still bypasses on the record); `scope_queryset` exempts them; the session carries `is_super_admin`
- [x] `visible_project_ids` / `can_see_project` / `scope_to_projects` / `project_forbidden`; `scope_queryset(..., project_field=...)` now also narrows to visible projects, so every list that already named its project column follows
- [x] Projects: list filtered; get/update/delete → `FORBIDDEN`; the creator of a project is assigned to it
- [x] Communities: list, export, dashboard querysets filtered; get/update/delete → `FORBIDDEN`; `in_scope`/`in_scope_ids` (and with them every community-anchored tool) require a visible project; community import + template
- [x] DIPs, screenings (an unattributed screening stays visible — it is the programme-wide roster), resources export, plan backfill
- [x] Reports (list, official pool, export, every by-id path), payment sheets (list + every by-id path), attendance sessions
- [x] `manage.py users_without_projects`
- [x] Web: `RequirePermission` redirects home with a toast; `/organization` guarded; project/community hubs, DIP planner, report editor, payment sheet and screening detail redirect on a `FORBIDDEN`/`NOT_FOUND` load (`app/denied.tsx`); `hasPermission` honours `is_super_admin`
- [x] Tests: `project_scoped` suites in identity, projects, mobilization (DIP), workflow (queue), reporting (reports, payments, dashboard); vitest `guards.test.tsx`; e2e `16-project-scoping.spec.ts`

## Acceptance
- [x] A user assigned to one project lists one project; another project's URL lands on the dashboard with the permission toast
- [x] A route their permissions don't grant does the same
- [x] Superuser and Instance Super Admin role holders see every project
- [x] `make test`, `make lint`, `make lint-imports` pass

## Notes / decisions log
- **Policy reversal.** Project assignment used to gate only the handset (sign-in and push); web visibility was deliberately mobile-only (`workflow._refuse_out_of_scope`). It now scopes the web too, and fails **closed**: a non-super-admin with no assignment sees nothing. Geo scope is unchanged and still fails open.
- **Super admin = superuser or the "Instance Super Admin" system role.** System roles cannot be renamed or deleted, so the name is a stable key; a custom role of the same name (not `is_system`) does not count.
- **The handset gate keeps no exemption** (decided 2026-10-11): a super admin still needs an assignment to sign in on a phone, so a handset only ever carries projects someone chose. `assigned_project_ids` has no shortcut; `visible_project_ids` is the web question.
- A refusal of a project-owned record by id is `FORBIDDEN` with a permission message; records filtered out of a scoped queryset (DIPs, extracts) stay `NOT_FOUND`. The web treats both as "go home".
- **Tests written before this phase** build users with permissions and no assignment. The root conftest relaxes web visibility for them (`visible_project_ids → None`) unless a test is marked `project_scoped`; the rule itself is pinned by the marked suites. The handset gate (`assigned_project_ids`) is never relaxed.
- **Shared queries on the web.** Every reader of a project or community uses `projectQueryOptions` / `communityQueryOptions` (`features/projects/queries.ts`): TanStack Query runs whichever observer's `queryFn` fetches first, and one consumer that turned a refusal into `null` hid the `FORBIDDEN` from the hub (found by e2e spec 16).
- A holder of `manage_users` can still grant roles — including Instance Super Admin — and assign projects, as before; this phase adds no new path to the exemption.
- `seed_demo` assigns the e2e report-author account to the demo project; on an existing dev DB run `manage.py assign_projects --project "Dashboard Demo" --email e2e.reader@commr.local --add`.
- **Before deploying** to UAT / norm-dev: run `python manage.py users_without_projects`, then `assign_projects` for anyone listed — they will otherwise see an empty platform.
