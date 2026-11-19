"""
Outbound webhooks: the event registry, HMAC signing, backoff, the delivery log —
and the property that matters most, that none of it can hold up an approval.

These tests run with `transaction=True` because delivery is queued on
`transaction.on_commit`: inside pytest-django's default wrapping transaction the
callbacks would never fire, and the suite would prove nothing.
"""

import hashlib
import hmac
import json
import urllib.error

import pytest

from audit.services import AuditService
from identity.tests.factories import UserFactory, assign_to_project
from integration.enums import DeliveryStatus, WebhookEvent
from integration.models import Webhook, WebhookDelivery
from integration.services import MAX_DELIVERY_ATTEMPTS, RETRY_BACKOFF_SECONDS, WebhookService
from projects.tests.factories import make_community
from workflow.enums import SubmissionState
from workflow.services import WorkflowService
from workflow.tests.factories import SubmissionFactory

from .factories import RecordingEndpoint, integration_admin, register_webhook, stub_webhook_delivery

pytestmark = pytest.mark.django_db(transaction=True)


def _approve_a_submission(admin):
    community = make_community()
    submission = SubmissionFactory(tool_code="mob01_tor_ack", community=community, project=community.project, state=SubmissionState.SYNCED)
    WorkflowService.review(admin, submission.id, "approve")
    return submission


# --------------------------------------------------------------------------- #
# Registration
# --------------------------------------------------------------------------- #
def test_registration_shows_the_signing_secret_once():
    admin = integration_admin()
    secret, webhook = register_webhook(admin, [WebhookEvent.SUBMISSION_APPROVED])
    assert secret
    listed = WebhookService.list_webhooks(admin)["data"][0]
    assert "secret" not in listed
    assert listed["events"] == [WebhookEvent.SUBMISSION_APPROVED]


def test_webhook_administration_requires_manage_integrations():
    outsider = UserFactory()
    assert WebhookService.list_webhooks(outsider)["error_code"] == "FORBIDDEN"
    assert WebhookService.create(outsider, {"url": "https://x.test/h", "events": [WebhookEvent.REPORT_APPROVED]})["error_code"] == "FORBIDDEN"


def test_unknown_events_and_empty_subscriptions_are_rejected():
    admin = integration_admin()
    assert WebhookService.create(admin, {"url": "https://x.test/h", "events": ["submission.eaten"]})["error_code"] == "VALIDATION_ERROR"
    assert WebhookService.create(admin, {"url": "https://x.test/h", "events": []})["error_code"] == "VALIDATION_ERROR"


def test_rotating_the_secret_changes_what_signs_deliveries(monkeypatch):
    admin = integration_admin()
    old_secret, webhook = register_webhook(admin, [WebhookEvent.SUBMISSION_APPROVED])
    new_secret = WebhookService.rotate_secret(admin, webhook["id"])["data"]["secret"]
    assert new_secret != old_secret

    endpoint = stub_webhook_delivery(monkeypatch)
    _approve_a_submission(admin)
    request = endpoint.requests[-1]
    expected = hmac.new(new_secret.encode(), request["headers"]["x-commr-timestamp"].encode() + b"." + request["body"], hashlib.sha256).hexdigest()
    assert request["headers"]["x-commr-signature"] == f"sha256={expected}"


# --------------------------------------------------------------------------- #
# The event registry fires
# --------------------------------------------------------------------------- #
def test_approving_a_submission_delivers_a_signed_notification(monkeypatch):
    admin = integration_admin()
    secret, webhook = register_webhook(admin, [WebhookEvent.SUBMISSION_APPROVED])
    endpoint = stub_webhook_delivery(monkeypatch)

    submission = _approve_a_submission(admin)

    assert len(endpoint.requests) == 1
    request = endpoint.requests[0]
    body = json.loads(request["body"])
    assert body["event"] == WebhookEvent.SUBMISSION_APPROVED
    assert body["data"]["submission"] == str(submission.id)
    assert body["data"]["tool_code"] == "mob01_tor_ack"
    # HMAC over "<timestamp>.<body>", verifiable by the consumer.
    timestamp = request["headers"]["x-commr-timestamp"]
    expected = hmac.new(secret.encode(), timestamp.encode() + b"." + request["body"], hashlib.sha256).hexdigest()
    assert request["headers"]["x-commr-signature"] == f"sha256={expected}"
    assert request["headers"]["x-commr-event"] == WebhookEvent.SUBMISSION_APPROVED

    delivery = WebhookDelivery.objects.get(webhook_id=webhook["id"])
    assert delivery.status == DeliveryStatus.DELIVERED
    assert delivery.attempts == 1
    assert delivery.payload_hash == hashlib.sha256(json.dumps(delivery.payload, sort_keys=True, default=str).encode()).hexdigest()


def test_only_subscribed_and_active_webhooks_receive(monkeypatch):
    admin = integration_admin()
    register_webhook(admin, [WebhookEvent.REPORT_APPROVED], url="https://other.test/hooks")  # wrong event
    _, muted = register_webhook(admin, [WebhookEvent.SUBMISSION_APPROVED], url="https://muted.test/hooks")
    WebhookService.update(admin, muted["id"], {"active": False})
    endpoint = stub_webhook_delivery(monkeypatch)

    _approve_a_submission(admin)
    assert endpoint.requests == []
    assert WebhookDelivery.objects.count() == 0


def test_a_rejection_is_not_an_event(monkeypatch):
    admin = integration_admin()
    register_webhook(admin, list(WebhookEvent.values))
    endpoint = stub_webhook_delivery(monkeypatch)

    community = make_community()
    submission = SubmissionFactory(tool_code="mob01_tor_ack", community=community, project=community.project, state=SubmissionState.SYNCED)
    WorkflowService.review(admin, submission.id, "reject", reason_code="incomplete", reason="Missing GPS")
    assert endpoint.requests == []


# --------------------------------------------------------------------------- #
# Retries and the log
# --------------------------------------------------------------------------- #
def test_a_failing_endpoint_is_retried_with_backoff_then_marked_failed(monkeypatch):
    admin = integration_admin()
    register_webhook(admin, [WebhookEvent.SUBMISSION_APPROVED])
    endpoint = stub_webhook_delivery(monkeypatch, RecordingEndpoint([500] * (MAX_DELIVERY_ATTEMPTS + 2)))

    _approve_a_submission(admin)

    delivery = WebhookDelivery.objects.get()
    assert delivery.attempts == MAX_DELIVERY_ATTEMPTS
    assert len(endpoint.requests) == MAX_DELIVERY_ATTEMPTS
    assert delivery.status == DeliveryStatus.FAILED
    assert delivery.next_attempt_at is None
    assert delivery.response_status == 500


def test_a_transient_failure_recovers_and_the_backoff_is_recorded(monkeypatch):
    admin = integration_admin()
    register_webhook(admin, [WebhookEvent.SUBMISSION_APPROVED])
    stub_webhook_delivery(monkeypatch, RecordingEndpoint([503, urllib.error.URLError("connection refused"), 200]))

    _approve_a_submission(admin)

    delivery = WebhookDelivery.objects.get()
    assert delivery.status == DeliveryStatus.DELIVERED
    assert delivery.attempts == 3
    assert delivery.delivered_at is not None
    # The schedule is exponential, not a flat re-poll.
    assert list(RETRY_BACKOFF_SECONDS) == sorted(RETRY_BACKOFF_SECONDS) and RETRY_BACKOFF_SECONDS[0] < RETRY_BACKOFF_SECONDS[-1]


def test_a_dead_endpoint_never_blocks_the_approval(monkeypatch):
    """The whole point of the async seam: approval succeeds, the record is
    approved, and the failure lives in the delivery log where an operator sees it."""
    admin = integration_admin()
    register_webhook(admin, [WebhookEvent.SUBMISSION_APPROVED])
    stub_webhook_delivery(monkeypatch, RecordingEndpoint([urllib.error.URLError("no route to host")] * 10))

    submission = _approve_a_submission(admin)
    submission.refresh_from_db()
    assert submission.state == SubmissionState.APPROVED
    assert WebhookDelivery.objects.get().status == DeliveryStatus.FAILED


def test_a_subscriber_that_explodes_cannot_break_an_approval(monkeypatch):
    """Belt and braces: even a bug in the dispatcher itself is swallowed by the bus."""
    from integration import services as integration_services

    admin = integration_admin()
    register_webhook(admin, [WebhookEvent.SUBMISSION_APPROVED])
    monkeypatch.setattr(integration_services.WebhookService, "dispatch", staticmethod(lambda *a, **k: 1 / 0))

    submission = _approve_a_submission(admin)
    submission.refresh_from_db()
    assert submission.state == SubmissionState.APPROVED


def test_the_delivery_log_is_visible_filterable_and_audited(monkeypatch):
    admin = integration_admin()
    _, webhook = register_webhook(admin, [WebhookEvent.SUBMISSION_APPROVED])
    stub_webhook_delivery(monkeypatch)
    _approve_a_submission(admin)

    log = WebhookService.list_deliveries(admin, {"webhook": webhook["id"], "status": DeliveryStatus.DELIVERED})["data"]
    assert len(log) == 1
    assert log[0]["event"] == WebhookEvent.SUBMISSION_APPROVED
    assert log[0]["attempts"] == 1
    assert WebhookService.list_deliveries(admin, {"status": DeliveryStatus.FAILED})["data"] == []
    assert AuditService.search(filters={"entity_type": "integration.WebhookDelivery"})["data"]["count"] >= 1

    assert Webhook.objects.get(id=webhook["id"]).last_delivery_status == DeliveryStatus.DELIVERED


def test_an_operator_can_requeue_a_failed_delivery(monkeypatch):
    admin = integration_admin()
    register_webhook(admin, [WebhookEvent.SUBMISSION_APPROVED])
    endpoint = stub_webhook_delivery(monkeypatch, RecordingEndpoint([500] * MAX_DELIVERY_ATTEMPTS))
    _approve_a_submission(admin)
    delivery = WebhookDelivery.objects.get()
    assert delivery.status == DeliveryStatus.FAILED

    endpoint.statuses = [200]
    assert WebhookService.retry(admin, delivery.id)["success"] is True
    delivery.refresh_from_db()
    assert delivery.status == DeliveryStatus.DELIVERED
    # …and a delivery that already succeeded cannot be replayed by mistake.
    assert WebhookService.retry(admin, delivery.id)["error_code"] == "VALIDATION_ERROR"


def test_retry_requires_permission():
    admin = integration_admin()
    _, webhook = register_webhook(admin, [WebhookEvent.SUBMISSION_APPROVED])
    assert WebhookService.retry(UserFactory(), webhook["id"])["error_code"] == "FORBIDDEN"


# --------------------------------------------------------------------------- #
# The other two events
# --------------------------------------------------------------------------- #
def test_report_approval_fires_only_on_the_final_gate(monkeypatch):
    from projects.tests.factories import ProjectFactory
    from reporting import tasks
    from reporting.services import ReportService

    admin = integration_admin()
    monkeypatch.setattr(tasks.build_report_facts, "delay", lambda report_id: ReportService.run_facts_build(report_id))
    register_webhook(admin, [WebhookEvent.REPORT_APPROVED])
    endpoint = stub_webhook_delivery(monkeypatch)

    project = ProjectFactory(name="Kano Polio Mobilization")
    report = ReportService.create_report(admin, "weekly", {"project": str(project.id), "period_start": "2026-08-01", "period_end": "2026-08-07"})["data"]
    ReportService.submit_for_review(admin, report["id"], template="weekly")
    assert endpoint.requests == []  # in review is not approved

    ReportService.approve(admin, report["id"], template="weekly")
    body = json.loads(endpoint.requests[-1]["body"])
    assert body["event"] == WebhookEvent.REPORT_APPROVED
    assert body["data"]["report"] == report["id"]
    assert body["data"]["template"] == "weekly"


def test_tally_materialization_fires_the_tally_event(monkeypatch):
    import uuid

    from mobilization.services import DIPService
    from monitoring.services import materialize_tally
    from projects.tests.factories import ProjectFactory
    from refdata.tests.factories import WardFactory

    admin = integration_admin()
    register_webhook(admin, [WebhookEvent.TALLY_APPROVED])
    endpoint = stub_webhook_delivery(monkeypatch)

    project = ProjectFactory()
    ward = WardFactory()
    dip = DIPService.create_dip(
        admin,
        {"project": str(project.id), "round_type": "ipd", "year": 2026, "state": str(ward.lga.state_id), "lga": str(ward.lga_id), "ward": str(ward.id), "team_code": "T-09"},
    )["data"]
    assign_to_project(admin, project.id)
    day = DIPService.save_days(admin, dip["id"], [{"day_date": "2026-08-03", "assigned_to": str(admin.id), "settlement_name": "Unguwar Rimi", "households_planned": 10}])["data"]["days"][0]
    DIPService.submit(admin, dip["id"])
    DIPService.approve(admin, dip["id"], "team_supervisor")

    class _FakeSubmission:
        id = uuid.uuid4()
        payload = {"dip_day": str(day["id"]), "implementation_date": "2026-08-03", "households": [{"n": 1, "children_u5": 3, "children_immunized": 3}]}
        created_by = admin
        project_id = project.id
        community_id = None

    materialize_tally(_FakeSubmission())
    body = json.loads(endpoint.requests[-1]["body"])
    assert body["event"] == WebhookEvent.TALLY_APPROVED
    assert body["data"]["children_immunized"] == 3
    assert body["data"]["dip_day"] == str(day["id"])
