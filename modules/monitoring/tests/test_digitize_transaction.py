"""
`digitize` takes a row lock, so it needs a transaction — and no ordinary test here
could ever have told us whether it had one.

`pytest.mark.django_db` wraps each test in a transaction and rolls it back, which means
`select_for_update()` always finds an enclosing atomic block under test and never
raises. Both `digitize` methods therefore shipped **without** one, passed every test,
and raised `TransactionManagementError: select_for_update cannot be used outside of a
transaction` the first time a real request reached them. On the attendance side that was
the day phase 41 wired the button. REP-03's identical `digitize` is covered by the mirror
of this file in `reporting/tests`: it cannot live here, because monitoring sits below
reporting in the layering and may not import it (W-BE-001).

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
from monitoring.enums import ExtractState
from monitoring.services import AttendanceExtractService
from projects.tests.factories import make_community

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


def test_digitizing_a_parked_attendance_sheet_does_not_raise_outside_a_transaction(vlm):
    """The reported failure, reproduced at the service layer.

    Before the fix this raised `TransactionManagementError` on the row lock instead of
    returning anything at all — a 500 on the button phase 41 had just wired.
    """
    user = _reviewer()
    community = make_community(settlement_name="Dambam tx")
    parked = AttendanceExtractService.park(
        user,
        {
            "source_images": [str(MediaObjectFactory(created_by=user).id)],
            "community": str(community.id),
            "activity_title": "Deployment of WDC",
        },
    )
    assert parked["success"], parked["message"]
    assert parked["data"]["state"] == ExtractState.UPLOADED

    with TIER_B:
        result = AttendanceExtractService.digitize(user, parked["data"]["id"])

    # A dict, not an exception, and the sheet actually moved off `uploaded`.
    assert result["success"] is True, result["message"]
    assert result["data"]["state"] != ExtractState.UPLOADED

    # And with the tier off it still answers rather than raising — the guard clause
    # returns before the lock, which is worth keeping true.
    with TIER_OFF:
        refused = AttendanceExtractService.digitize(user, parked["data"]["id"])
    assert refused["error_code"] == "SERVICE_UNAVAILABLE"


def test_digitizing_a_missing_attendance_sheet_answers_not_found_rather_than_raising():
    """The lock is taken before the row is known to exist, so the not-found path runs
    inside the same block. It has to come back as a refusal too."""
    user = _reviewer()
    with TIER_B:
        result = AttendanceExtractService.digitize(user, "01a08c4d-de2b-7a70-bcb9-b9ee12aed088")

    assert result["success"] is False
    assert result["error_code"] == "NOT_FOUND"
