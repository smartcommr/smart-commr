"""
Phase 58: the CoMM-R indicator snapshot pushed to the DHIS2 middleware — daily from
beat, or on demand from the Integrations page — and its pull counterpart.

`transaction=True` for the same reason as test_webhooks: delivery is queued on
`transaction.on_commit`.
"""

import datetime as dt
import json

import pytest
from django.utils import timezone

from audit.services import AuditService
from identity.tests.factories import UserFactory
from integration.enums import TokenScope, WebhookEvent
from integration.events import _HANDLERS
from integration.models import WebhookDelivery
from integration.services import IndicatorPushService, WebhookService
from integration.tasks import push_indicator_snapshot
from mobilization.tests.factories import StakeholderFactory
from projects.tests.factories import make_community

from .factories import integration_admin, issue_token, register_webhook, stub_webhook_delivery

pytestmark = pytest.mark.django_db(transaction=True)

EVENT = WebhookEvent.INDICATORS_SNAPSHOT


def _a_stakeholder():
    community = make_community()
    StakeholderFactory(community=community, sex="female")
    return community


def test_nothing_is_computed_or_sent_without_a_subscriber(monkeypatch):
    from reporting.services import IndicatorService

    monkeypatch.setattr(IndicatorService, "snapshot", lambda *a, **k: pytest.fail("computed with no subscriber"))
    result = IndicatorPushService.run_scheduled()
    assert result["success"] and result["data"]["deliveries"] == []
    assert not WebhookDelivery.objects.exists()


def test_the_scheduled_push_delivers_one_signed_snapshot_per_subscriber(monkeypatch):
    admin = integration_admin()
    register_webhook(admin, [EVENT], url="https://a.test/hooks")
    register_webhook(admin, [EVENT], url="https://b.test/hooks")
    register_webhook(admin, [WebhookEvent.SUBMISSION_APPROVED], url="https://c.test/hooks")
    endpoint = stub_webhook_delivery(monkeypatch)
    community = _a_stakeholder()

    push_indicator_snapshot()

    assert sorted(r["url"] for r in endpoint.requests) == ["https://a.test/hooks", "https://b.test/hooks"]
    request = endpoint.requests[0]
    assert request["headers"]["x-commr-event"] == EVENT
    assert request["headers"]["x-commr-signature"].startswith("sha256=")
    body = json.loads(request["body"])
    assert body["event"] == EVENT
    snapshot = body["data"]
    from reporting.services import IndicatorService

    assert snapshot["periods"] == IndicatorService.recent_periods()
    value = next(v for v in snapshot["values"] if v["indicator"] == "CMR-IND-15")
    assert {"indicator": "CMR-IND-15", "category": "female", "value": 1}.items() <= value.items()
    assert value["org_unit"]["level"] == "settlement" and value["org_unit"]["lga_code"] == community.lga.code
    deliveries = WebhookDelivery.objects.filter(event=EVENT)
    assert deliveries.count() == 2 and {d.entity_id for d in deliveries} == {snapshot["snapshot_id"]}
    # The same document went to both: computed once.
    assert len({d.payload_hash for d in deliveries}) == 1


def test_push_now_is_for_integration_admins_and_is_audited(monkeypatch):
    admin = integration_admin()
    register_webhook(admin, [EVENT])
    stub_webhook_delivery(monkeypatch)
    assert IndicatorPushService.push_now(UserFactory())["error_code"] == "FORBIDDEN"

    result = IndicatorPushService.push_now(admin)
    assert result["success"] and len(result["data"]["deliveries"]) == 1
    assert AuditService.exists(entity_type="integration.IndicatorSnapshot", entity_id=result["data"]["snapshot_id"], actor=admin)


def test_send_now_targets_one_subscribed_webhook(monkeypatch):
    admin = integration_admin()
    _, target = register_webhook(admin, [EVENT], url="https://target.test/hooks")
    register_webhook(admin, [EVENT], url="https://other.test/hooks")
    _, unsubscribed = register_webhook(admin, [WebhookEvent.REPORT_APPROVED], url="https://report.test/hooks")
    endpoint = stub_webhook_delivery(monkeypatch)

    assert IndicatorPushService.send_now(admin, unsubscribed["id"])["error_code"] == "VALIDATION_ERROR"
    assert IndicatorPushService.send_now(admin, "01a17879-0000-7000-8000-000000000000")["error_code"] == "NOT_FOUND"
    assert IndicatorPushService.send_now(UserFactory(), target["id"])["error_code"] == "FORBIDDEN"
    assert IndicatorPushService.send_now(admin, target["id"])["success"]
    assert [r["url"] for r in endpoint.requests] == ["https://target.test/hooks"]


def test_the_overview_reports_subscribers_last_delivery_and_next_run(monkeypatch, settings):
    settings.INDICATOR_PUSH_HOUR = 2
    admin = integration_admin()
    register_webhook(admin, [EVENT])
    stub_webhook_delivery(monkeypatch)
    assert IndicatorPushService.overview(UserFactory())["error_code"] == "FORBIDDEN"
    assert IndicatorPushService.overview(admin)["data"]["last_delivery"] is None

    IndicatorPushService.push_now(admin)
    data = IndicatorPushService.overview(admin)["data"]
    assert data["event"] == EVENT and len(data["subscribers"]) == 1
    assert data["last_delivery"]["status"] == "delivered"
    assert len(data["catalogue"]) == 30 and data["documentation"] == "docs/dhis2-indicator-push.md"
    assert dt.datetime.fromisoformat(data["next_run_at"]) > timezone.now()


def test_next_run_is_today_before_the_hour_and_tomorrow_after(settings):
    settings.INDICATOR_PUSH_HOUR = 2
    before = timezone.make_aware(dt.datetime(2026, 10, 26, 1, 0))
    after = timezone.make_aware(dt.datetime(2026, 10, 26, 3, 0))
    assert timezone.localtime(IndicatorPushService.next_run(before)).date() == dt.date(2026, 10, 26)
    assert timezone.localtime(IndicatorPushService.next_run(after)).date() == dt.date(2026, 10, 27)


def test_the_snapshot_event_is_offered_but_not_bus_subscribed():
    admin = integration_admin()
    assert EVENT in [e["code"] for e in WebhookService.catalogue(admin)["data"]["events"]]
    assert EVENT not in _HANDLERS


def test_the_public_pull_needs_the_aggregates_scope(api_client):
    admin = integration_admin()
    _a_stakeholder()
    plaintext, _ = issue_token(admin, [TokenScope.SUBMISSIONS_READ])
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {plaintext}")
    assert api_client.get("/api/v1/public/aggregates/indicators").status_code == 403

    plaintext, _ = issue_token(admin, [TokenScope.AGGREGATES_READ])
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {plaintext}")
    response = api_client.get("/api/v1/public/aggregates/indicators")
    assert response.status_code == 200, response.content
    assert response.data["data"]["complete"] is True and any(v["indicator"] == "CMR-IND-15" for v in response.data["data"]["values"])
    assert api_client.get("/api/v1/public/aggregates/indicators?period_from=202401&period_to=202610").status_code == 400


def test_the_public_metadata_read_needs_the_aggregates_scope(api_client):
    admin = integration_admin()
    assert api_client.get("/api/v1/public/indicators/metadata").status_code == 401

    plaintext, _ = issue_token(admin, [TokenScope.SUBMISSIONS_READ])
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {plaintext}")
    assert api_client.get("/api/v1/public/indicators/metadata").status_code == 403

    plaintext, _ = issue_token(admin, [TokenScope.AGGREGATES_READ])
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {plaintext}")
    response = api_client.get("/api/v1/public/indicators/metadata")
    assert response.status_code == 200, response.content
    assert response.data["status"] is True
    data = response.data["data"]
    assert len(data["indicators"]) == 30 and {"states", "lgas", "wards", "settlements"} <= data["org_units"].keys()


def test_the_public_pull_passes_its_filters_through(api_client):
    admin = integration_admin()
    _a_stakeholder()
    plaintext, _ = issue_token(admin, [TokenScope.AGGREGATES_READ])
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {plaintext}")
    response = api_client.get("/api/v1/public/aggregates/indicators?indicator=CMR-IND-15")
    assert response.status_code == 200, response.content
    data = response.data["data"]
    assert data["complete"] is False and data["filters"]["indicator"] == ["CMR-IND-15"]
    assert data["values"] and {v["indicator"] for v in data["values"]} == {"CMR-IND-15"}
    assert api_client.get("/api/v1/public/aggregates/indicators?indicator=NOPE").status_code == 400
    by_ward = api_client.get("/api/v1/public/aggregates/indicators?ward_code=NOWHERE").data["data"]
    assert by_ward["filters"]["ward_code"] == "NOWHERE" and by_ward["values"] == []
