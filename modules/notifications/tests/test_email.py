"""Phase 57 — notification email: immediate, digest, unsubscribe, the kill switch."""

import pytest
from django.core import mail
from django.core.management import call_command

from identity.tests.factories import user_with_permissions
from notifications import mailer
from notifications.enums import EmailMode, NotificationKind
from notifications.models import Notification
from notifications.services import NotificationService

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def email_inline(settings, monkeypatch):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.NOTIFICATIONS_EMAIL_ENABLED = True
    settings.FRONTEND_URL = "https://commr.example.org"
    settings.DEFAULT_FROM_EMAIL = "notifications@commr.example.org"
    from notifications import tasks

    monkeypatch.setattr(tasks.send_notification_email, "delay", lambda nid: NotificationService.send_immediate(nid))


def _approved(user, *, captured, title="Approved: Week 10"):
    with captured(execute=True):
        NotificationService.notify(NotificationKind.REPORT_APPROVED, [user], title=lambda n: title, body="Weekly report · Kano", link="/reports/weekly/abc")


def test_an_immediate_notice_is_emailed_once_with_both_parts_and_one_click_unsubscribe(django_capture_on_commit_callbacks):
    author = user_with_permissions(first_name="Amina", last_name="Bello")
    _approved(author, captured=django_capture_on_commit_callbacks)

    assert len(mail.outbox) == 1
    msg = mail.outbox[0]
    assert msg.to == [author.email]
    assert msg.subject == "Approved: Week 10"
    assert msg.from_email == "notifications@commr.example.org"
    assert "https://commr.example.org/reports/weekly/abc" in msg.body
    assert msg.alternatives and msg.alternatives[0][1] == "text/html"
    assert msg.extra_headers["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert msg.extra_headers["List-Unsubscribe"].startswith("<https://commr.example.org/api/v1/notifications/unsubscribe?token=")
    assert "Hello Amina Bello" in msg.body

    n = Notification.objects.get(recipient=author)
    assert n.emailed_at is not None
    # Sending again is a no-op: the row is stamped.
    assert NotificationService.send_immediate(n.id) is False
    assert len(mail.outbox) == 1


def test_the_kill_switch_stops_email_but_not_the_bell(settings, django_capture_on_commit_callbacks):
    settings.NOTIFICATIONS_EMAIL_ENABLED = False
    author = user_with_permissions()
    _approved(author, captured=django_capture_on_commit_callbacks)
    assert mail.outbox == []
    assert NotificationService.unread_summary(author)["data"]["count"] == 1


def test_the_digest_bundles_unread_rows_once_and_skips_what_was_read():
    reviewer = user_with_permissions()
    for tool in ("Community Mapping", "Stakeholders", "Screening"):
        for _ in range(2):
            NotificationService.notify(
                NotificationKind.SUBMISSION_RECEIVED,
                [reviewer],
                title=lambda n, t=tool: f"{n} new {t} records awaiting review",
                link="/projects/p/review",
                group_key=f"received:p:{tool}",
            )
    seen = Notification.objects.get(recipient=reviewer, title__contains="Screening")
    NotificationService.mark_read(reviewer, seen.id)

    assert NotificationService.send_digests() == 1
    assert len(mail.outbox) == 1
    digest = mail.outbox[0]
    assert digest.subject == "4 updates waiting for you in SMART CoMM-R"
    assert "2 new Community Mapping records awaiting review" in digest.body
    assert "Screening" not in digest.body

    # Nothing new → nothing sent; a new arrival starts a fresh group and goes next time.
    assert NotificationService.send_digests() == 0
    NotificationService.notify(NotificationKind.SUBMISSION_RECEIVED, [reviewer], title=lambda n: f"{n} new Stakeholders records awaiting review", group_key="received:p:Stakeholders")
    assert Notification.objects.filter(recipient=reviewer, group_key__endswith="Stakeholders").count() == 2
    assert NotificationService.send_digests() == 1


def test_one_click_unsubscribe_turns_that_email_off_and_cancels_what_was_queued():
    reviewer = user_with_permissions()
    NotificationService.notify(NotificationKind.SUBMISSION_RECEIVED, [reviewer], title=lambda n: "x", group_key="g")

    refused = NotificationService.unsubscribe("forged")
    assert refused["error_code"] == "VALIDATION_ERROR"

    token = mailer.unsubscribe_token(reviewer.pk, "digest")
    done = NotificationService.unsubscribe(token)
    assert done["success"] and NotificationKind.SUBMISSION_RECEIVED in [k["kind"] for k in done["data"]["kinds"]]
    prefs = {p["kind"]: p for p in NotificationService.get_preferences(reviewer)["data"]["items"]}
    assert prefs[NotificationKind.SUBMISSION_RECEIVED]["email_mode"] == EmailMode.OFF
    assert prefs[NotificationKind.SUBMISSION_RECEIVED]["in_app"] is True  # the bell is untouched
    assert NotificationService.send_digests() == 0
    assert mail.outbox == []


def test_unsubscribe_is_post_only_and_needs_no_sign_in(api_client):
    user = user_with_permissions()
    token = mailer.unsubscribe_token(user.pk, NotificationKind.REPORT_COMMENTED)
    assert api_client.get(f"/api/v1/notifications/unsubscribe?token={token}").status_code == 405
    body = api_client.post(f"/api/v1/notifications/unsubscribe?token={token}").json()
    assert body["status"] is True


def test_an_inactive_user_is_not_emailed(django_capture_on_commit_callbacks):
    gone = user_with_permissions(is_active=False)
    _approved(gone, captured=django_capture_on_commit_callbacks)
    assert mail.outbox == []


def test_send_test_email_uses_the_configured_sender():
    call_command("send_test_email", "check@example.org")
    assert mail.outbox[0].to == ["check@example.org"]
    assert mail.outbox[0].from_email == "notifications@commr.example.org"
