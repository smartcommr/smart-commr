# Phase 56 — Notifications: the module and the in-app bell

## Status: ☑ done (backend + web)

## Goal
Asked for 2026-10-15: *"add notifications to the system especially for submitted records needing reviews or report studio interactions, this should be in app and via email, but with the constraint of open source."* This phase builds the module and the web bell; email and the bundled mail server are phase 57, a mobile inbox phase 58.

## Requirement IDs
W-SYS-002 (who is told = who may open it), W-BE-001 (module boundaries), W-UI-006, W-NFR-001 (the polled endpoint stays cheap).

## Depends on
1 (identity), 5 (workflow), 19–20 (Report Studio), 24 (`common.events`), 53 (project-scoped RBAC).

## Tasks
- [x] New top-layer module `notifications` beside `integration` (`MODULES`, `/api/v1/notifications/`, `TASK_PACKAGES`, import-linter layer `integration | notifications`, contract "notifications is a leaf")
- [x] Events published (one call each, no knowledge of listeners): `submission.received` (`create_submission`, generic queue only), `submission.reviewed` (approve / reject / redo), `report.submitted` (Studio submit **and** field-report ingest), `report.gate_signed` (non-final gate), `report.comment_added`; `report.approved` reused unchanged (webhook contract)
- [x] Subscribers only `transaction.on_commit(fan_out.delay)` — a rolled-back action notifies nobody, and nothing slows the publisher
- [x] Recipients asked of the owning module: `identity.users_who_can` (grant + project, super admin exempt, actor excluded), `WorkflowService.in_review_scope` (the queue's own `scope_queryset`), `identity.active_users_seeing_project`; `reporting.report_notification_context` / `report_comment_excerpt` (ids and labels only)
- [x] `Notification` + `NotificationPreference` (migration `notifications.0001`); grouping by `group_key` — a sync of 200 records is one row per reviewer whose count climbs; Postgres advisory lock per group so parallel workers cannot split it (found live: two workers created two rows)
- [x] Unread summary cached per user in Redis, invalidated on every change, DB fallback when Redis is down; nightly purge of read rows older than 90 days (beat)
- [x] Web: bell in the header (45 s poll, no polling in hidden tabs, badge capped 99+), dropdown of the latest 10 + mark all read, `/notifications` page (All / Unread, paginated), `/settings/notifications` (per kind: in-app on/off, email immediate / digest / never), nav entry; `make openapi`
- [x] Tests: `notifications/tests/test_notifications.py` (resolver, grouping, geo scope, rollback, verdicts, Studio submit/comment/approve, preferences, bell, envelope); vitest `NotificationBell.test.tsx`

## Acceptance
- [x] A record synced into a reviewer's queue appears in their bell, grouped per project and tool; a reviewer outside its geography is not told
- [x] Submitting, signing, commenting on and approving a report reaches approvers / authors / commenters, never the actor
- [x] `make test`, `make lint`, `make lint-imports`, `make fe-test`, `make fe-bundle` pass
- [ ] Manual: browser walkthrough of the bell, page and settings

## Notes / decisions log
- **Polling, not sockets.** Production runs 3 sync Gunicorn workers; SSE or long-poll would hold one per open tab. The poll answers `{count, latest_at}` from Redis; the list loads only when the bell opens.
- **No "AI draft ready" notice.** Enhancement results are collected when the Studio polls (`collect_enhancement`); there is no server-side completion moment to announce. Revisit if collection moves to a task.
- **Payment sheets and attendance** (surface-owned, finance's surface) are not announced yet — a later kind if finance asks.
- **Verdicts on handset records** reach the field user's web bell; on the handset they already arrive through sync. A mobile inbox is phase 58.
- `email_mode` is stamped on each row now so phase 57's mailer reads it without a migration.
