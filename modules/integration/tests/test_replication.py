"""
Form-definition replication — the single inbound path (SAD §5.4, I-ADR-002).

What must hold: a replicated definition goes through `forms_engine`'s ordinary
publication workflow (new version, never a mutation of a published one), a
malformed definition is rejected *with reasons* and leaves nothing behind, and the
path is structurally incapable of writing reporting data.
"""

import copy
import json
from pathlib import Path

import pytest
from django.apps import apps

from forms_engine.services import FormsEngineService
from integration.enums import TokenScope
from integration.services import FormReplicationService

from .factories import integration_admin

pytestmark = pytest.mark.django_db

GOLDEN = Path(__file__).resolve().parents[2] / "forms_engine" / "tests" / "golden" / "rendering" / "documents" / "mon02_supervision.v1.json"


def _definition(**overrides) -> dict:
    """A real, contract-valid rendering document — the middleware replicates the
    same shape the form builder publishes."""
    document = json.loads(GOLDEN.read_text())
    return {"code": "mon02_supervision", "title": "Supervision visit", "document": document, **overrides}


# --------------------------------------------------------------------------- #
# Publication
# --------------------------------------------------------------------------- #
def test_replication_publishes_a_new_version():
    admin = integration_admin()
    scopes = [TokenScope.FORMS_REPLICATE]

    first = FormReplicationService.receive(admin, scopes, _definition())
    assert first["success"] and first["data"]["version"] == 1

    second = FormReplicationService.receive(admin, scopes, _definition())
    assert second["data"]["version"] == 2

    # The published v1 is untouched — versions are immutable (P-ADR-004).
    v1 = FormsEngineService.get_schema(admin, "mon02_supervision", version=1)["data"]
    assert v1["published"] is True
    assert v1["id"] == first["data"]["id"]


def test_replicated_schema_is_immediately_servable_to_devices():
    """It lands in the ordinary publication workflow, so the sync schema stream
    picks it up with no extra wiring (P-QA-5)."""
    admin = integration_admin()
    FormReplicationService.receive(admin, [TokenScope.FORMS_REPLICATE], _definition())
    codes = {s["code"] for s in FormsEngineService.list_schemas(admin)["data"]}
    assert "mon02_supervision" in codes


# --------------------------------------------------------------------------- #
# Rejection
# --------------------------------------------------------------------------- #
def test_malformed_definitions_are_rejected_with_reasons():
    admin = integration_admin()
    scopes = [TokenScope.FORMS_REPLICATE]

    no_render = _definition(document={"type": "object", "properties": {"x": {"type": "string"}}})
    rejected = FormReplicationService.receive(admin, scopes, no_render)
    assert rejected["success"] is False
    assert rejected["error_code"] == "VALIDATION_ERROR"
    assert any(error["code"] == "RENDER_MISSING" for error in rejected["data"]["errors"])

    assert FormReplicationService.receive(admin, scopes, _definition(code=""))["error_code"] == "VALIDATION_ERROR"
    assert FormReplicationService.receive(admin, scopes, _definition(document=None))["error_code"] == "VALIDATION_ERROR"
    assert FormReplicationService.receive(admin, scopes, _definition(document=[]))["error_code"] == "VALIDATION_ERROR"


def test_a_rejected_definition_does_not_consume_a_version_number():
    """The draft is rolled back, so the next good definition is still v1 — a
    partner retrying after a fix does not leave gaps in the version history."""
    admin = integration_admin()
    scopes = [TokenScope.FORMS_REPLICATE]
    broken = _definition(document={"type": "object", "render": {"contract": "rendering-v0"}})
    assert FormReplicationService.receive(admin, scopes, broken)["success"] is False

    good = FormReplicationService.receive(admin, scopes, _definition())
    assert good["data"]["version"] == 1
    FormSchema = apps.get_model("forms_engine", "FormSchema")
    assert FormSchema.objects.filter(code="mon02_supervision").count() == 1


# --------------------------------------------------------------------------- #
# Scope + the one-way invariant
# --------------------------------------------------------------------------- #
def test_a_read_token_cannot_replicate():
    admin = integration_admin()
    denied = FormReplicationService.receive(admin, [TokenScope.SUBMISSIONS_READ, TokenScope.FACTS_READ], _definition())
    assert denied["error_code"] == "FORBIDDEN"
    assert "forms:replicate" in denied["message"]


def test_replication_cannot_touch_any_reporting_table():
    """I-ADR-002: the inbound path is incapable of carrying reporting values.

    Asserted the only way that means anything — send a payload stuffed with
    reporting-shaped keys and show that every reporting-side table is exactly as
    empty afterwards, and that the extra keys reached nothing but the schema
    document they were nested in.
    """
    admin = integration_admin()
    # Models fetched through the app registry rather than imported: the module
    # boundary applies to this test file too (W-BE-001).
    tables = [
        apps.get_model(*ref)
        for ref in (
            ("workflow", "Submission"),
            ("reporting", "ReportInstance"),
            ("reporting", "ReportFacts"),
            ("monitoring", "TallySheet"),
            ("monitoring", "NonComplianceRecord"),
            ("reporting", "PaymentSheet"),
        )
    ]
    before = {model.__name__: model.objects.count() for model in tables}

    payload = _definition()
    payload["submissions"] = [{"tool_code": "rep07_tally", "payload": {"households": [{"n": 1, "children_u5": 9}]}}]
    payload["dataValues"] = [{"dataElement": "abc", "value": 42}]
    payload["document"] = copy.deepcopy(payload["document"])
    payload["document"]["x-dhis2-values"] = [{"dataElement": "abc", "value": 42}]

    assert FormReplicationService.receive(admin, [TokenScope.FORMS_REPLICATE], payload)["success"] is True
    assert {model.__name__: model.objects.count() for model in tables} == before

    # The stowaway keys are inert: they are part of a JSON-Schema document, which is
    # the only thing this path can write.
    published = FormsEngineService.get_schema(admin, "mon02_supervision")["data"]
    assert "x-dhis2-values" in published["document"]
    assert "submissions" not in published["document"]
