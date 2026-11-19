"""Tier B at the gateway: the extraction contract, its guardrail, and the job (SAD §13).

What is asserted here is deliberately *not* about attendance. The gateway is handed an
image and a column contract, and these tests pin that it stays that ignorant — the
semantics (what a phone number is, which duplicates matter) live in `monitoring`,
which is where the deterministic validators are tested.
"""

import json

import pytest
from django.test import override_settings

from ai_gateway.client import InferenceError
from ai_gateway.enums import DraftStatus, JobSurface
from ai_gateway.services import AIGatewayService, table_contract, vision_enabled
from identity.enums import Permission
from identity.tests.factories import user_with_permissions

from .factories import StubVisionClient, sheet_image_bytes

pytestmark = pytest.mark.django_db

TIER_B = override_settings(AI_TIER="b", AI_TEXT_MODEL="stub-model:7b", AI_VISION_MODEL="stub-vlm:7b")

CONTRACT = table_contract(
    columns=[
        {"key": "full_name", "label": "Name", "type": "text"},
        {"key": "phone", "label": "Phone number", "type": "text", "hint": "Digits exactly as written."},
        {"key": "present", "label": "Signature", "type": "boolean"},
    ],
    header_fields=[{"key": "stated_total", "label": "Total", "type": "number"}],
    row_label="attendee row",
)

MEDIA_ID = "01920000-0000-7000-8000-000000000001"
SUBJECT_ID = "01920000-0000-7000-8000-000000000002"


def _user():
    return user_with_permissions(Permission.MANAGE_MONITORING)


def _answering(monkeypatch, payload=None, *, raises=None) -> StubVisionClient:
    """Point the gateway at a VLM that answers with `payload` (or raises), reading its
    image from a stubbed object store."""
    client = StubVisionClient(payload, raises=raises)
    monkeypatch.setattr("ai_gateway.services.build_vision_client", lambda: client)
    monkeypatch.setattr("media_svc.services.MediaService.read_bytes", staticmethod(lambda media_id: sheet_image_bytes((400, 500))))
    return client


def _extract(requester=None, **kwargs):
    return AIGatewayService.extract_table(
        requester or _user(),
        permission=Permission.MANAGE_MONITORING,
        subject_id=kwargs.pop("subject_id", SUBJECT_ID),
        media_id=kwargs.pop("media_id", MEDIA_ID),
        contract=kwargs.pop("contract", CONTRACT),
        **kwargs,
    )


# --- tier gating ----------------------------------------------------------- #
@override_settings(AI_TIER="a", AI_TEXT_MODEL="stub-model:7b")
def test_tier_a_offers_drafting_but_refuses_extraction(stub_client):
    """Tier A is not "Tier B without the button": the endpoint refuses too, because a
    frontend is not where a capability is enforced (W-MON04-110)."""
    assert vision_enabled() is False

    result = _extract()

    assert (result["success"], result["error_code"]) == (False, "SERVICE_UNAVAILABLE")


@override_settings(AI_TIER="b", AI_TEXT_MODEL="stub-model:7b", AI_VISION_MODEL="")
def test_tier_b_without_a_pinned_vlm_advertises_no_vision(stub_client):
    """A half-configured Tier B must not advertise a paper path that fails inside a
    worker minutes after the reviewer presses the button."""
    assert AIGatewayService.capability_map()["vision"] is False
    assert _extract()["error_code"] == "SERVICE_UNAVAILABLE"


@TIER_B
def test_extraction_is_permission_gated_at_the_gateway(stub_vision_client):
    without = user_with_permissions()  # authenticated, no monitoring permission

    result = _extract(without)

    assert (result["success"], result["error_code"]) == (False, "FORBIDDEN")
    assert stub_vision_client.calls == []


# --- the guardrail --------------------------------------------------------- #
@TIER_B
def test_the_payload_is_one_image_and_a_column_contract_and_nothing_else(stub_vision_client):
    """The Tier-B privacy surface, asserted rather than promised.

    A model shown the answer will reproduce it, so an extraction that could be handed
    "the attendees we expect" would be worthless as a transcription. It is handed the
    column keys, their labels and the image — no community, no project, no roster.
    """
    _extract()

    call = stub_vision_client.last
    assert len(call["images"]) == 1 and isinstance(call["images"][0], bytes)
    payload = f"{call['system']}\n{call['prompt']}"
    for column in ("full_name", "phone", "present", "stated_total"):
        assert column in payload
    assert SUBJECT_ID not in payload and MEDIA_ID not in payload
    # Transcription-only, stated to the model as well as enforced around it.
    assert "Do not correct spelling" in call["system"]
    assert "never add or remove a digit" in call["system"].lower()
    assert "return null" in call["system"].lower()


@TIER_B
def test_the_job_records_which_model_and_which_instructions_read_the_page(stub_vision_client):
    job = _extract()["data"]

    assert job["surface"] == JobSurface.ATTENDANCE_SHEET
    assert job["model_tag"] == "stub-vlm:7b"  # the vision tag, never the text one
    assert job["prompt_version"] == "extract_table@v1/v1"
    assert job["status"] == DraftStatus.DONE


# --- normalization --------------------------------------------------------- #
@TIER_B
def test_a_model_answering_in_the_wrong_containers_still_normalizes(monkeypatch):
    """Small VLMs deviate in *shape* far more often than they produce invalid JSON:
    a bare value where `{value, confidence}` was asked for, a column keyed by its human
    label, a stringified number, a rows array under another name. Every one of those is
    a coercion, not a failure — the reviewer needs the transcription, not a retry."""
    _answering(
        monkeypatch,
        {
            "header": {"Total": "12"},
            "attendees": [
                {"full_name": "Aisha Bello", "Phone number": {"value": "08031234567", "confidence": "92"}, "present": "yes"},
            ],
        },
    )

    result = _extract()["data"]["result"]

    row = result["rows"][0]["cells"]
    assert row["full_name"] == {"value": "Aisha Bello", "confidence": 0.0}  # bare value → unknown confidence, not high
    assert row["phone"] == {"value": "08031234567", "confidence": 0.92}  # 0–100 spelling folded to 0–1
    assert row["present"]["value"] is True
    assert result["header"]["stated_total"]["value"] == 12


@TIER_B
def test_a_cell_the_model_omitted_is_null_and_never_a_guess(monkeypatch):
    _answering(monkeypatch, {"rows": [{"cells": {"full_name": {"value": "Yusuf Garba", "confidence": 0.9}}}]})

    cells = _extract()["data"]["result"]["rows"][0]["cells"]

    assert cells["phone"] == {"value": None, "confidence": 0.0}


@TIER_B
def test_a_text_cell_is_never_tidied_up(monkeypatch):
    """Normalizing a transcription is how a misread becomes invisible: 'Ibrahin' must
    reach the reviewer as 'Ibrahin', beside the photograph, not titled into a name that
    looks right (SAD §13.3)."""
    _answering(monkeypatch, {"rows": [{"cells": {"full_name": {"value": "  ibrahin  musa ", "confidence": 0.88}, "phone": {"value": "0803 456 789", "confidence": 0.8}}}]})

    cells = _extract()["data"]["result"]["rows"][0]["cells"]

    assert cells["full_name"]["value"] == "ibrahin  musa"  # outer whitespace only
    assert cells["phone"]["value"] == "0803 456 789"  # not reformatted into 11 digits


# --- failure modes --------------------------------------------------------- #
@TIER_B
def test_a_model_that_answers_with_prose_fails_the_job_rather_than_half_a_sheet(monkeypatch):
    """Queueing succeeded, so the *request* succeeded; the failure lives on the job,
    where the calling surface can show it and offer a retry (the drafting precedent —
    a model outage is a state, not an exception)."""
    _answering(monkeypatch, raises=InferenceError("The model did not return valid JSON."))

    job = _extract()["data"]

    assert job["status"] == DraftStatus.FAILED
    assert "valid JSON" in job["error"]
    assert job["result"] == {}


@TIER_B
def test_an_unreadable_image_fails_the_job_before_the_model_is_called(monkeypatch, stub_vision_client):
    monkeypatch.setattr("media_svc.services.MediaService.read_bytes", staticmethod(lambda media_id: None))

    job = _extract()["data"]

    assert job["status"] == DraftStatus.FAILED
    assert "could not be read" in job["error"]
    assert stub_vision_client.calls == []


@TIER_B
def test_extraction_requires_an_image(stub_vision_client):
    assert _extract(media_id=None)["error_code"] == "VALIDATION_ERROR"


# --- preprocessing --------------------------------------------------------- #
@TIER_B
def test_the_image_is_preprocessed_before_the_model_sees_it(stub_vision_client):
    """Deskew/contrast is part of the pipeline, not an optimization (SAD §13.3). What
    runs depends on whether OpenCV is installed; that something ran does not."""
    job = _extract()["data"]

    assert job["preprocessing"]["steps"], "preprocessing recorded no steps"
    sent = stub_vision_client.last["images"][0]
    assert sent != b"" and isinstance(sent, bytes)


@TIER_B
@override_settings(AI_EXTRACT_MAX_TOKENS=4096, AI_EXTRACT_CONTEXT_TOKENS=8192)
def test_the_context_window_covers_the_image_as_well_as_the_answer(stub_vision_client):
    """Ollama's default window is 4096 tokens for image + prompt + answer *together*, and
    a photographed page spends much of it before the model writes a character — so asking
    for a 4096-token answer inside a 4096-token window truncates the JSON and fails the
    job. Observed on the first live run: `ollama ps` reported `CONTEXT 4096`."""
    _extract()

    call = stub_vision_client.last
    assert call["context_tokens"] > call["max_tokens"], "the window must hold the answer plus the image"


@TIER_B
def test_the_run_records_what_it_cost_so_the_window_can_be_sized_from_evidence(stub_vision_client):
    """Sizing a context window by estimate is how the 4096 default went unnoticed. Every
    run now reports what it actually used, and the remaining headroom, onto the job."""
    usage = _extract()["data"]["usage"]

    assert usage["prompt_tokens"] > 0 and usage["answer_tokens"] > 0
    assert usage["headroom_tokens"] == usage["context_tokens"] - usage["prompt_tokens"] - usage["answer_tokens"]
    assert usage["done_reason"] == "stop"


@TIER_B
def test_an_answer_cut_off_by_the_window_is_reported_as_that_and_not_as_bad_json(monkeypatch):
    """`done_reason: "length"` is the runtime saying it ran out of room. That is a
    configuration fault with an obvious remedy, and reporting it as a JSON parse error
    sends the operator to inspect the model instead of the setting."""
    from ai_gateway.client import OllamaClient

    client = OllamaClient(base_url="http://stub", model_tag="stub-vlm:7b")
    # A perfectly-formed but truncated-by-length answer: parseable JSON is not the point.
    monkeypatch.setattr(
        client,
        "_post",
        lambda path, payload: {"response": '{"rows": []}', "done_reason": "length", "prompt_eval_count": 1800, "eval_count": 4096},
    )

    with pytest.raises(Exception) as raised:
        client.extract_json(system="s", prompt="p", images=[b"x"], max_tokens=4096, context_tokens=4096)

    message = str(raised.value)
    assert "cut off after 4096 tokens" in message
    assert "1800 of a 4096-token window" in message
    assert "AI_EXTRACT_CONTEXT_TOKENS" in message


@TIER_B
def test_the_models_raw_answer_is_kept_verbatim_beside_the_normalized_result(stub_vision_client):
    """Normalization is lossy by design, so the answer itself is provenance: "what did
    the model actually say" must stay answerable after the shape was coerced."""
    stub_vision_client.payload = {"rows": [{"cells": {"full_name": "Aisha Bello"}}]}

    job = _extract()["data"]

    assert json.loads(job["draft_text"]) == stub_vision_client.payload
