"""
Notification services (phase 56).

Two halves:

* **Fan-out** — `NotificationService.handle_event` turns a domain event into
  rows for the right people. It runs in a Celery task after the publishing
  transaction commits (`events.py`), so a rolled-back approval tells nobody. Who
  is told is always asked of the module that owns the record — identity for the
  permission and project, workflow for the review queue's own scope — so a
  person is notified about exactly what they can open.
* **The bell** — the reads and marks behind `/api/v1/notifications/`. The unread
  count is the hot path (every open tab polls it), so it is cached per user and
  invalidated on every change; a poll normally never reaches Postgres.
"""

import logging
from datetime import timedelta
from typing import Any, Callable, Optional

from django.conf import settings
from django.core.cache import cache
from django.db import connection, transaction
from django.db.models import Max
from django.utils import timezone

from identity.enums import Permission
from identity.services import resolve_projects, users_who_can

from .enums import DEFAULT_EMAIL_MODE, EmailMode, NotificationKind
from .models import Notification, NotificationPreference

logger = logging.getLogger(__name__)

PAGE_SIZE = 20
MAX_PAGE_SIZE = 100
_UNREAD_TTL = 300


def _authenticated(user: Any) -> bool:
    return user is not None and getattr(user, "is_authenticated", False) and getattr(user, "is_active", False)


def _unread_key(user_id: Any) -> str:
    return f"notif:unread:{user_id}"


def _invalidate(user_ids) -> None:
    """Drop cached unread summaries. A cache that is down costs a DB count, never an error."""
    try:
        cache.delete_many([_unread_key(u) for u in user_ids])
    except Exception:  # noqa: BLE001 — Redis is an optimisation here, not a dependency
        logger.warning("notification cache unavailable; unread counts will be recomputed")


def _serialize(n: Notification) -> dict:
    return {
        "id": str(n.id),
        "kind": n.kind,
        "title": n.title,
        "body": n.body,
        "link": n.link,
        "count": n.count,
        "project": str(n.project_id) if n.project_id else None,
        "read": n.read_at is not None,
        "created_at": n.created_at.isoformat(),
        "updated_at": n.updated_at.isoformat(),
    }


def _plural(count: int, one: str, many: str) -> str:
    return one if count == 1 else many


class NotificationService:
    # ------------------------------------------------------------------ #
    # Delivery
    # ------------------------------------------------------------------ #
    @staticmethod
    def _preferences(user_ids, kind: str) -> dict:
        """{user_id: (in_app, email_mode)} — the stored choice or the default."""
        default = (True, DEFAULT_EMAIL_MODE.get(kind, EmailMode.IMMEDIATE))
        stored = {str(p.user_id): (p.in_app, p.email_mode) for p in NotificationPreference.objects.filter(user_id__in=list(user_ids), kind=kind)}
        return {str(u): stored.get(str(u), default) for u in user_ids}

    @staticmethod
    @transaction.atomic
    def notify(
        kind: str,
        recipients,
        *,
        title: Callable[[int], str],
        body: str = "",
        link: str = "",
        entity_type: str = "",
        entity_id: Any = None,
        project_id: Any = None,
        group_key: str = "",
    ) -> int:
        """Give each recipient a notification, or bump their unread grouped one.

        `title` is a function of the count so a grouped row can say "37 new …".
        Returns how many rows were created or bumped. A recipient who turned both
        the bell and email off for this kind gets nothing.
        """
        ids = list(dict.fromkeys(str(getattr(r, "pk", r)) for r in recipients if r))
        if not ids:
            return 0
        prefs = NotificationService._preferences(ids, kind)
        touched = []
        to_email = []
        for uid in ids:
            in_app, email_mode = prefs[uid]
            if not in_app and email_mode == EmailMode.OFF:
                continue
            existing = None
            if group_key:
                key = f"{uid}:{group_key}"
                # Two fan-outs for the same burst run in parallel workers, and a row
                # lock cannot guard a row that does not exist yet — both would create
                # one. A transaction-scoped advisory lock on the group key serializes
                # them, so the second always finds the first's row and bumps it.
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [key])
                existing = Notification.objects.filter(recipient_id=uid, group_key=key, read_at__isnull=True, emailed_at__isnull=True).first()
            if existing:
                existing.count += 1
                existing.title = title(existing.count)[:255]
                existing.body = body[:500]
                existing.save(update_fields=["count", "title", "body", "updated_at"])
                row = existing
            else:
                row = Notification.objects.create(
                    recipient_id=uid,
                    kind=kind,
                    title=title(1)[:255],
                    body=body[:500],
                    link=link[:500],
                    entity_type=entity_type,
                    entity_id=entity_id,
                    project_id=project_id,
                    group_key=f"{uid}:{group_key}" if group_key else "",
                    in_app=in_app,
                    email_mode=email_mode,
                )
            if email_mode == EmailMode.IMMEDIATE:
                to_email.append(str(row.id))
            touched.append(uid)
        transaction.on_commit(lambda: _invalidate(touched))
        if to_email and email_enabled():
            from .tasks import send_notification_email

            transaction.on_commit(lambda: [send_notification_email.delay(nid) for nid in to_email])
        return len(touched)

    # ------------------------------------------------------------------ #
    # Events → recipients and wording
    # ------------------------------------------------------------------ #
    @staticmethod
    def handle_event(event: str, payload: dict) -> int:
        handler = _HANDLERS.get(event)
        if handler is None:
            return 0
        return handler(payload or {})

    @staticmethod
    def _submission_received(p: dict) -> int:
        from forms_engine.services import FormsEngineService
        from workflow.services import WorkflowService

        tool = p.get("tool_code") or ""
        project = p.get("project")
        reviewers = [u for u in users_who_can(Permission.REVIEW_SUBMISSIONS, project_id=project, exclude=p.get("actor")) if WorkflowService.in_review_scope(u, p.get("submission"))]
        if not reviewers:
            return 0
        tool_title = FormsEngineService.titles_for([tool]).get(tool, tool)
        project_name = _project_name(project)
        return NotificationService.notify(
            NotificationKind.SUBMISSION_RECEIVED,
            reviewers,
            title=lambda n: f"{n} new {tool_title} {_plural(n, 'record', 'records')} awaiting review",
            body=f"Project: {project_name}" if project_name else "",
            link=f"/projects/{project}/review?tool={tool}" if project else "",
            entity_type="workflow.Submission",
            entity_id=p.get("submission"),
            project_id=project,
            group_key=f"received:{project}:{tool}",
        )

    @staticmethod
    def _submission_reviewed(p: dict) -> int:
        from forms_engine.services import FormsEngineService
        from workflow.enums import SubmissionState

        submitter = p.get("submitter")
        if not submitter or submitter == p.get("actor"):
            return 0
        tool = p.get("tool_code") or ""
        tool_title = FormsEngineService.titles_for([tool]).get(tool, tool)
        state = p.get("state")
        project = p.get("project")
        if state == SubmissionState.APPROVED:
            # Approvals arrive in batches; one running total is enough.
            return NotificationService.notify(
                NotificationKind.SUBMISSION_REVIEWED,
                [submitter],
                title=lambda n: f"{n} of your {tool_title} {_plural(n, 'record was', 'records were')} approved",
                project_id=project,
                group_key=f"approved:{project}:{tool}",
            )
        verdict = "needs to be redone" if state == SubmissionState.REDO_REQUESTED else "was rejected"
        return NotificationService.notify(
            NotificationKind.SUBMISSION_REVIEWED,
            [submitter],
            title=lambda n: f"Your {tool_title} record {verdict}",
            body=(p.get("reason") or "")[:500],
            entity_type="workflow.Submission",
            entity_id=p.get("submission"),
            project_id=project,
        )

    @staticmethod
    def _report_submitted(p: dict) -> int:
        from reporting.services import report_notification_context

        ctx = report_notification_context(p.get("report"))
        if not ctx:
            return 0
        approvers = users_who_can(Permission.APPROVE_REPORTS, project_id=ctx["project"], exclude=p.get("actor"))
        if not approvers:
            return 0
        label = ctx["template_label"]
        if ctx["source"] == "field":
            # Field reports can arrive several to a sync; one running total per template.
            return NotificationService.notify(
                NotificationKind.REPORT_SUBMITTED,
                approvers,
                title=lambda n: f"{n} new field {label} {_plural(n, 'report', 'reports')} awaiting review",
                body=f"Project: {_project_name(ctx['project'])}",
                link="/reports",
                project_id=ctx["project"],
                group_key=f"report_submitted:field:{ctx['project']}:{ctx['template']}",
            )
        return NotificationService.notify(
            NotificationKind.REPORT_SUBMITTED,
            approvers,
            title=lambda n: f"{label} awaiting sign-off: {ctx['title']}",
            body=f"Project: {_project_name(ctx['project'])}",
            link=ctx["link"],
            entity_type="reporting.ReportInstance",
            entity_id=ctx["id"],
            project_id=ctx["project"],
        )

    @staticmethod
    def _report_gate_signed(p: dict) -> int:
        from reporting.services import report_notification_context

        ctx = report_notification_context(p.get("report"))
        if not ctx or not ctx["gates_remaining"]:
            return 0
        signed = set(ctx["signed_user_ids"])
        approvers = [u for u in users_who_can(Permission.APPROVE_REPORTS, project_id=ctx["project"], exclude=p.get("actor")) if str(u.pk) not in signed]
        remaining = ", ".join(ctx["gates_remaining"])
        return NotificationService.notify(
            NotificationKind.REPORT_GATE_SIGNED,
            approvers,
            title=lambda n: f"{ctx['title']} needs the next sign-off",
            body=f"Still open: {remaining}",
            link=ctx["link"],
            entity_type="reporting.ReportInstance",
            entity_id=ctx["id"],
            project_id=ctx["project"],
        )

    @staticmethod
    def _report_approved(p: dict) -> int:
        from reporting.services import report_notification_context

        ctx = report_notification_context(p.get("report"))
        if not ctx:
            return 0
        # `report.approved` is the webhook contract and names no actor; whoever
        # signed it already knows, so the signatories are left out instead.
        signed = set(ctx["signed_user_ids"])
        authors = [u for u in ctx["author_ids"] if u not in signed]
        return NotificationService.notify(
            NotificationKind.REPORT_APPROVED,
            _visible(authors, ctx["project"]),
            title=lambda n: f"Approved: {ctx['title']}",
            body=f"{ctx['template_label']} · {_project_name(ctx['project'])}",
            link=ctx["link"],
            entity_type="reporting.ReportInstance",
            entity_id=ctx["id"],
            project_id=ctx["project"],
        )

    @staticmethod
    def _report_commented(p: dict) -> int:
        from identity.services import user_display_name
        from reporting.services import report_comment_excerpt, report_notification_context

        ctx = report_notification_context(p.get("report"))
        if not ctx:
            return 0
        actor = p.get("actor")
        people = [u for u in dict.fromkeys(ctx["author_ids"] + ctx["commenter_ids"]) if u != actor]
        who = user_display_name(actor) or "Someone"
        return NotificationService.notify(
            NotificationKind.REPORT_COMMENTED,
            _visible(people, ctx["project"]),
            title=lambda n: f"{who} commented on {ctx['title']}",
            body=report_comment_excerpt(p.get("comment")),
            link=ctx["link"],
            entity_type="reporting.ReportInstance",
            entity_id=ctx["id"],
            project_id=ctx["project"],
        )

    # ------------------------------------------------------------------ #
    # The bell
    # ------------------------------------------------------------------ #
    @staticmethod
    def unread_summary(requester) -> dict:
        """`{count, latest_at}` — the polled endpoint, so cached per user."""
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        key = _unread_key(requester.pk)
        data = None
        try:
            data = cache.get(key)
        except Exception:  # noqa: BLE001
            logger.warning("notification cache unavailable; counting from the database")
        if data is None:
            agg = Notification.objects.filter(recipient=requester, in_app=True, read_at__isnull=True).aggregate(latest=Max("updated_at"))
            count = Notification.objects.filter(recipient=requester, in_app=True, read_at__isnull=True).count()
            data = {"count": count, "latest_at": agg["latest"].isoformat() if agg["latest"] else None}
            try:
                cache.set(key, data, _UNREAD_TTL)
            except Exception:  # noqa: BLE001
                pass
        return {"success": True, "message": "Unread notifications.", "data": data}

    @staticmethod
    def list_notifications(requester, filters: Optional[dict] = None) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        filters = filters or {}
        qs = Notification.objects.filter(recipient=requester, in_app=True)
        if str(filters.get("unread", "")).lower() in ("1", "true", "yes"):
            qs = qs.filter(read_at__isnull=True)
        limit = _bounded(filters.get("limit"), PAGE_SIZE, 1, MAX_PAGE_SIZE)
        offset = _bounded(filters.get("offset"), 0, 0, None)
        total = qs.count()
        rows = list(qs.order_by("-updated_at", "-id")[offset : offset + limit])
        return {"success": True, "message": "Notifications.", "data": {"items": [_serialize(n) for n in rows], "count": total, "limit": limit, "offset": offset}}

    @staticmethod
    def mark_read(requester, notification_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        n = Notification.objects.filter(id=notification_id, recipient=requester).first()
        if not n:
            # Another user's notification is indistinguishable from a missing one.
            return {"success": False, "message": "Notification not found.", "error_code": "NOT_FOUND"}
        if n.read_at is None:
            n.read_at = timezone.now()
            n.save(update_fields=["read_at", "updated_at"])
            _invalidate([requester.pk])
        return {"success": True, "message": "Marked as read.", "data": _serialize(n)}

    @staticmethod
    def mark_all_read(requester) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        updated = Notification.objects.filter(recipient=requester, read_at__isnull=True).update(read_at=timezone.now(), updated_at=timezone.now())
        _invalidate([requester.pk])
        return {"success": True, "message": f"{updated} marked as read.", "data": {"updated": updated}}

    @staticmethod
    def get_preferences(requester) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        stored = {p.kind: p for p in NotificationPreference.objects.filter(user=requester)}
        items = []
        for kind, label in NotificationKind.choices:
            pref = stored.get(kind)
            default = DEFAULT_EMAIL_MODE.get(kind, EmailMode.IMMEDIATE)
            items.append(
                {
                    "kind": kind,
                    "label": label,
                    "in_app": pref.in_app if pref else True,
                    "email_mode": pref.email_mode if pref else default,
                    "default_email_mode": default,
                }
            )
        return {"success": True, "message": "Notification preferences.", "data": {"items": items}}

    @staticmethod
    @transaction.atomic
    def set_preferences(requester, items: list) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        for item in items or []:
            mode = item.get("email_mode") or DEFAULT_EMAIL_MODE.get(item["kind"], EmailMode.IMMEDIATE)
            NotificationPreference.objects.update_or_create(user=requester, kind=item["kind"], defaults={"in_app": bool(item.get("in_app", True)), "email_mode": mode})
            # Queued, not-yet-emailed rows follow the new choice — "never" means never,
            # including the digest that was about to go out.
            Notification.objects.filter(recipient=requester, kind=item["kind"], emailed_at__isnull=True).update(email_mode=mode)
        return NotificationService.get_preferences(requester)

    # ------------------------------------------------------------------ #
    # Email (phase 57)
    # ------------------------------------------------------------------ #
    @staticmethod
    def send_immediate(notification_id) -> bool:
        """Email one immediate-mode notification, once. Raises on a transport failure
        so the Celery task can retry; a recipient the server refuses is not retried."""
        from . import mailer

        if not email_enabled():
            return False
        with transaction.atomic():
            n = Notification.objects.select_for_update().select_related("recipient").filter(id=notification_id).first()
            if n is None or n.emailed_at is not None or n.email_mode != EmailMode.IMMEDIATE:
                return False
            user = n.recipient
            if not (user.is_active and user.archived_at is None and user.email):
                n.emailed_at = timezone.now()
                n.save(update_fields=["emailed_at"])
                return False
            accepted = mailer.send(
                user,
                subject=n.title,
                template="immediate",
                context={"notification": n, "link": mailer.absolute(n.link)},
                kind=n.kind,
            )
            # Stamped either way: a refused address must not be retried every minute.
            n.emailed_at = timezone.now()
            n.save(update_fields=["emailed_at"])
            return accepted

    @staticmethod
    def send_digests(limit_per_user: int = 20) -> int:
        """One summary email per person with unread, un-emailed digest notifications.

        Read ones are skipped (seen in the bell already). Each row is stamped once
        it has been included, so the next run starts from what is new, and a new
        arrival for the same group starts a fresh row rather than reviving it.
        """
        from . import mailer

        if not email_enabled():
            return 0
        pending = (
            Notification.objects.filter(email_mode=EmailMode.DIGEST, emailed_at__isnull=True, read_at__isnull=True, recipient__is_active=True, recipient__archived_at__isnull=True)
            .exclude(recipient__email="")
            .values_list("recipient_id", flat=True)
            .distinct()
        )
        sent = 0
        for user_id in list(pending):
            with transaction.atomic():
                rows = list(
                    Notification.objects.select_for_update(skip_locked=True)
                    .select_related("recipient")
                    .filter(recipient_id=user_id, email_mode=EmailMode.DIGEST, emailed_at__isnull=True, read_at__isnull=True)
                    .order_by("-updated_at")
                )
                if not rows:
                    continue
                user = rows[0].recipient
                shown = rows[:limit_per_user]
                items = [{"title": n.title, "body": n.body, "link": mailer.absolute(n.link)} for n in shown]
                if len(rows) > limit_per_user:
                    items.append({"title": f"…and {len(rows) - limit_per_user} more", "body": "", "link": mailer.absolute("/notifications")})
                total = sum(n.count for n in rows)
                subject = f"{total} {_plural(total, 'update', 'updates')} waiting for you in SMART CoMM-R"
                accepted = mailer.send(
                    user,
                    subject=subject,
                    template="digest",
                    context={"items": items, "subject": subject, "inbox_url": mailer.absolute("/notifications")},
                    kind="digest",
                )
                Notification.objects.filter(id__in=[n.id for n in rows]).update(emailed_at=timezone.now())
                sent += int(accepted)
        return sent

    @staticmethod
    @transaction.atomic
    def unsubscribe(token: str) -> dict:
        """One-click unsubscribe (RFC 8058) — no sign-in, the signed token is the proof.

        A token names a kind, or `digest` for the summary email (which turns off
        email for every digest-mode kind)."""
        from . import mailer

        data = mailer.read_unsubscribe_token(token)
        if data is None:
            return {"success": False, "message": "This unsubscribe link is not valid.", "error_code": "VALIDATION_ERROR"}
        user_id, kind = data["u"], data["k"]
        if kind == "digest":
            kinds = [k for k in NotificationKind.values if NotificationService._preferences([user_id], k)[str(user_id)][1] == EmailMode.DIGEST]
        elif kind in NotificationKind.values:
            kinds = [kind]
        else:
            return {"success": False, "message": "This unsubscribe link is not valid.", "error_code": "VALIDATION_ERROR"}
        for k in kinds:
            in_app = NotificationService._preferences([user_id], k)[str(user_id)][0]
            NotificationPreference.objects.update_or_create(user_id=user_id, kind=k, defaults={"in_app": in_app, "email_mode": EmailMode.OFF})
        Notification.objects.filter(recipient_id=user_id, kind__in=kinds, emailed_at__isnull=True).update(email_mode=EmailMode.OFF)
        labels = dict(NotificationKind.choices)
        return {"success": True, "message": "You will no longer receive these emails.", "data": {"kinds": [{"kind": k, "label": labels[k]} for k in kinds]}}

    @staticmethod
    def purge_read(days: int = 90) -> int:
        """Delete read notifications older than `days` (nightly, Celery beat)."""
        cutoff = timezone.now() - timedelta(days=days)
        deleted, _ = Notification.objects.filter(read_at__lt=cutoff).delete()
        return deleted


def email_enabled() -> bool:
    """The kill switch: in-app notifications carry on when email is off."""
    return bool(getattr(settings, "NOTIFICATIONS_EMAIL_ENABLED", True))


def _bounded(value, default: int, low: int, high: Optional[int]) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    n = max(low, n)
    return min(high, n) if high is not None else n


def _project_name(project_id) -> str:
    if not project_id:
        return ""
    resolved = resolve_projects([project_id])
    return resolved[0]["name"] if resolved else ""


def _visible(user_ids, project_id) -> list:
    """Of these users, the active ones who can still see the project — a report's
    author may have been moved off it since they wrote it."""
    from identity.services import active_users_seeing_project

    return active_users_seeing_project(user_ids, project_id)


_HANDLERS = {
    "submission.received": NotificationService._submission_received,
    "submission.reviewed": NotificationService._submission_reviewed,
    "report.submitted": NotificationService._report_submitted,
    "report.gate_signed": NotificationService._report_gate_signed,
    "report.approved": NotificationService._report_approved,
    "report.comment_added": NotificationService._report_commented,
}
