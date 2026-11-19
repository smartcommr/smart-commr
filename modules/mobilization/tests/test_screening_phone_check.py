"""
A screening's phone is digits only, whichever schema version captured it
(W-MOB02-030).

mob02 v2 carries `NG_PHONE_PATTERN`, so a current handset is stopped at capture
and the web serializer has always validated. The gap this closes is **v1**: a
published schema is never mutated, in-flight submissions keep the version they
were validated against (P-QA-5), and v1's `phone` had only `minLength: 1`. A
record sitting in an old device's outbox can therefore still arrive with letters
in it, and nothing on the ingest path objected.

It matters more than a formatting nicety because `phone` is the dedupe key —
`_link_mobilizer` matches a re-screening to an existing mobilizer by it. A number
with letters cannot match anything, so it silently creates a second mobilizer for
the same person: a duplicate nobody finds until a payment sheet is short.
"""

import pytest

from mobilization.services import CODE_SCREENING_PHONE_INVALID, check_screening

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("phone", ["08012345678", "07011111111", "09099999999", "08112345678"])
def test_a_valid_nigerian_number_passes(phone):
    assert check_screening({"phone": phone}) == []


@pytest.mark.parametrize(
    "phone",
    [
        "0801234567a",   # a letter smuggled into the last position
        "abcdefghijk",   # letters only — the v1 hole in its plainest form
        "080-1234-5678",  # punctuation
        "+2348012345678",  # international form: right person, wrong contract
        "0801234567",    # ten digits
        "080123456789",  # twelve
        "08 012345678",  # a space, as pasted out of a chat app
    ],
)
def test_anything_that_is_not_eleven_digits_is_refused(phone):
    violations = check_screening({"phone": phone})

    assert [v["code"] for v in violations] == [CODE_SCREENING_PHONE_INVALID]
    assert violations[0]["path"] == "phone"
    # The reason reaches the worker, so it has to say what a good one looks like.
    assert "08012345678" in violations[0]["message"]


@pytest.mark.parametrize("payload", [{}, {"phone": ""}, {"phone": "   "}, {"phone": None}])
def test_a_missing_phone_is_the_schemas_business_not_this_check(payload):
    """Required-ness is declared in the schema. Reporting it here too would give
    the worker two different sentences about one empty field."""
    assert check_screening(payload) == []


def test_the_check_is_registered_for_mob02():
    """Registration is the whole mechanism — every assertion above passes without it."""
    from workflow.services import _VALIDATORS

    assert _VALIDATORS.get("mob02_screening") is check_screening


# --------------------------------------------------------------------------- #
# The hole this closes, at the seam it closes it
# --------------------------------------------------------------------------- #
def _push(payload: dict, version: int, document: dict) -> dict:
    from forms_engine.tests.factories import FormSchemaFactory
    from identity.tests.factories import UserFactory
    from workflow.services import WorkflowService
    import uuid

    FormSchemaFactory(code="mob02_screening", version=version, document=document)
    return WorkflowService.create_submission(
        UserFactory(),
        {
            "device_id": f"dev-v{version}",
            "client_uuid": uuid.uuid4(),
            "tool_code": "mob02_screening",
            "form_version": version,
            "payload": payload,
        },
    )


# v1 as published: `phone` is a string with a minimum length and no pattern.
V1 = {"type": "object", "properties": {"phone": {"type": "string", "minLength": 1}}, "required": ["phone"]}


def test_a_v1_capture_with_letters_is_now_refused_at_ingest():
    """The record v1's schema would have waved through.

    Before this check the schema was the only thing looking, and v1 was not
    looking for digits — so this landed, was reviewed by somebody who had no
    reason to doubt it, and became a mobilizer nothing could ever match.
    """
    result = _push({"phone": "0801234567a"}, 1, V1)

    assert result["success"] is False
    assert result["error_code"] == "VALIDATION_ERROR"
    assert "08012345678" in result["message"]


def test_a_v1_capture_with_a_real_number_still_lands():
    """The check is about digits, not about deprecating v1. An old handset with a
    good number keeps working — its outbox is not the worker's fault."""
    assert _push({"phone": "08012345678"}, 1, V1)["success"] is True
