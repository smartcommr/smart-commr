"""
REP-03's `digitize` takes a row lock, so it needs a transaction — and no ordinary test
here could ever have told us whether it had one.

`pytest.mark.django_db` wraps each test in a transaction and rolls it back, which means
`select_for_update()` always finds an enclosing atomic block under test and never
raises. Both `digitize` methods therefore shipped **without** one, passed every test,
and raised `TransactionManagementError: select_for_update cannot be used outside of a
transaction` the first time a real request reached them. MON-04's `digitize` had it too
and is covered by the mirror of this file in `monitoring/tests`; this one is REP-03's,
where that same button sends a page of account numbers to the model.

So these run with `transaction=True`: no outer atomic block, autocommit on, the way the
server actually runs. That is the only configuration in which the assertion means
anything, and it is the reason this file exists separately from the feature's own tests
rather than as two more cases inside them.

The same reasoning applies to any service method that locks a row. If one is added, it
belongs here.
"""

import pytest
from django.test import override_settings

from ai_gateway.tests.factories import StubVisionClient, sheet_image_bytes
from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from media_svc.tests.factories import MediaObjectFactory
from monitoring.enums import ActivitySource
from projects.tests.factories import make_community
from reporting.services import PaymentExtractService

# The real thing: no surrounding transaction, so a missing `atomic` raises here exactly
# as it does in a request.
pytestmark = pytest.mark.django_db(transaction=True)

TIER_OFF = override_settings(AI_TIER="none")
# Tier **on**, because that is the only way the method reaches the lock at all: the tier
# check comes first and returns `SERVICE_UNAVAILABLE` before any query. The first draft
# of this file asserted against Tier B off and passed even with the fix reverted — it
# was testing the guard clause, not the locking.
TIER_B = override_settings(AI_TIER="b", AI_TEXT_MODEL="stub-model:7b", AI_VISION_MODEL="stub-vlm:7b")


@pytest.fixture
def vlm(monkeypatch):
    """Extraction runs in-process against a pinned empty response: what is under test is
    that the method completes, not what the model said."""
    from ai_gateway import tasks
    from ai_gateway.services import AIGatewayService

    monkeypatch.setattr(tasks.run_extract_job, "delay", lambda job_id: AIGatewayService.run_extract_job(job_id))
    monkeypatch.setattr("media_svc.services.MediaService.read_bytes", staticmethod(lambda media_id: sheet_image_bytes((600, 800))))
    client = StubVisionClient({"header": {}, "rows": []})
    monkeypatch.setattr("ai_gateway.services.build_vision_client", lambda: client)
    return client


def _reviewer():
    return user_with_permissions(
        Permission.MANAGE_MONITORING,
        Permission.MANAGE_PAYMENTS,
        Permission.EDIT_COMMUNITY_MAPPING,
        email="reviewer-tx@test.local",
    )


def test_digitizing_a_missing_payment_sheet_answers_not_found_rather_than_raising():
    """The payment mirror of the case above."""
    user = _reviewer()
    with TIER_B:
        result = PaymentExtractService.digitize(user, "01a08c4d-de2b-7a70-bcb9-b9ee12aed089")

    assert result["success"] is False
    assert result["error_code"] == "NOT_FOUND"


def test_digitizing_a_parked_payment_sheet_does_not_raise_outside_a_transaction(vlm):
    """The mirror, which had the identical defect and no report against it yet."""
    user = _reviewer()
    community = make_community(settlement_name="Dambam tx pay")
    parked = PaymentExtractService.park(
        user,
        {
            "source_images": [str(MediaObjectFactory(created_by=user).id)],
            "community": str(community.id),
            "activity_title": "Deployment of WDC",
            "activity_source": ActivitySource.UNPLANNED.value,
        },
    )
    assert parked["success"], parked["message"]

    with TIER_B:
        result = PaymentExtractService.digitize(user, parked["data"]["id"])

    assert result["success"] is True, result["message"]

    with TIER_OFF:
        refused = PaymentExtractService.digitize(user, parked["data"]["id"])
    assert refused["error_code"] == "SERVICE_UNAVAILABLE"
