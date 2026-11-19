"""Schema publication immutability + validation + version binding (P-ADR-004, P-QA-5)."""

import pytest

from forms_engine.models import FormSchema
from forms_engine.services import FormsEngineService
from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions

from .factories import FormSchemaFactory

pytestmark = pytest.mark.django_db


def _publisher():
    return user_with_permissions(Permission.MANAGE_FORMS)


def test_create_draft_requires_permission():
    assert FormsEngineService.create_draft(UserFactory(), "t", {"type": "object"})["error_code"] == "FORBIDDEN"


def _contract_valid_doc() -> dict:
    """Minimal document satisfying the rendering contract (publication gate)."""
    return {
        "type": "object",
        "properties": {"name": {"type": "string"}},
        "render": {
            "contract": "rendering-v1",
            "tool": "T-01",
            "title": {"en": "Screening", "ha": ""},
            "mode": "form",
            "sections": [{"id": "main", "label": {"en": "Main", "ha": ""}, "fields": [{"id": "name", "widget": "text", "label": {"en": "Name", "ha": ""}}]}],
            "hidden": [],
        },
    }


def test_create_and_publish_cycle():
    admin = _publisher()
    draft = FormsEngineService.create_draft(admin, "screening", _contract_valid_doc(), title="Screening")
    assert draft["success"] and draft["data"]["published"] is False
    published = FormsEngineService.publish(admin, draft["data"]["id"])
    assert published["data"]["published"] is True


def test_published_schema_is_immutable():
    schema = FormSchemaFactory(document={"type": "object", "properties": {"a": {"type": "string"}}})
    schema.document = {"type": "object", "properties": {"a": {"type": "number"}}}
    with pytest.raises(ValueError):
        schema.save()


def test_validation_reports_field_paths():
    FormSchemaFactory(code="mob05", version=1, document={"type": "object", "required": ["name"], "properties": {"name": {"type": "string"}, "influence_level": {"enum": ["high", "low"]}}})
    result = FormsEngineService.validate("mob05", 1, {"influence_level": "medium"})
    assert result["success"] is False
    paths = {e["path"] for e in result["errors"]}
    assert "(root)" in paths  # missing required "name"
    assert "influence_level" in paths  # bad enum


def test_validation_unknown_schema_not_found():
    assert FormsEngineService.validate("nope", 1, {})["error_code"] == "NOT_FOUND"


def test_submission_binds_to_capture_version():
    # v1 requires "x"; v2 relaxes it. Validating against v1 keeps v1's rules (P-QA-5).
    FormSchemaFactory(code="t1", version=1, document={"type": "object", "required": ["x"], "properties": {"x": {"type": "string"}}})
    FormSchemaFactory(code="t1", version=2, document={"type": "object"})
    assert FormsEngineService.validate("t1", 1, {})["success"] is False
    assert FormsEngineService.validate("t1", 2, {})["success"] is True


def test_draft_not_used_for_validation():
    # An unpublished draft is not a validation target.
    FormSchema.objects.create(code="draftonly", version=1, document={"type": "object"}, published_at=None)
    assert FormsEngineService.validate("draftonly", 1, {})["error_code"] == "NOT_FOUND"


def test_list_returns_latest_published_per_code():
    user = UserFactory()
    FormSchemaFactory(code="a", version=1)
    FormSchemaFactory(code="a", version=2)
    listing = FormsEngineService.list_schemas(user)
    a = [s for s in listing["data"] if s["code"] == "a"][0]
    assert a["version"] == 2


def test_get_schema_latest_specific_and_missing():
    user = UserFactory()
    FormSchemaFactory(code="b", version=1)
    FormSchemaFactory(code="b", version=2)
    assert FormsEngineService.get_schema(user, "b")["data"]["version"] == 2
    assert FormsEngineService.get_schema(user, "b", 1)["data"]["version"] == 1
    assert FormsEngineService.get_schema(user, "missing")["error_code"] == "NOT_FOUND"


def test_list_requires_auth():
    from django.contrib.auth.models import AnonymousUser

    assert FormsEngineService.list_schemas(AnonymousUser())["error_code"] == "UNAUTHORIZED"


def test_publish_not_found_and_already_published():
    import uuid

    admin = _publisher()
    assert FormsEngineService.publish(admin, uuid.uuid4())["error_code"] == "NOT_FOUND"
    already = FormSchemaFactory()  # published by default
    assert FormsEngineService.publish(admin, already.id)["error_code"] == "VALIDATION_ERROR"


def test_title_for_resolves_and_falls_back():
    FormSchemaFactory(code="mytool", title="My Full Tool Name")
    assert FormsEngineService.title_for("mytool") == "My Full Tool Name"
    assert FormsEngineService.title_for("unknown_code") == "unknown_code"


def test_serialized_schema_exposes_category():
    user = UserFactory()
    FormSchemaFactory(code="catt", category="monitoring", title="A Monitoring Tool")
    got = FormsEngineService.get_schema(user, "catt")
    assert got["data"]["category"] == "monitoring"
    assert got["data"]["title"] == "A Monitoring Tool"


def test_seed_applies_full_titles_and_category():
    from django.core.management import call_command
    from forms_engine.models import FormSchema

    call_command("seed_form_schemas")
    stakeholder = FormSchema.objects.get(code="mob05_stakeholder", version=1)
    assert stakeholder.title == "Stakeholder Identification and Mapping Tool"
    assert stakeholder.category == "mobilization"


def test_reconciling_a_document_advances_the_delta_key():
    """A revised document must reach devices, not merely change in the table.

    `/sync/schemas` filters and orders on `updated_at` (`list_schemas_delta`), and
    the reconcile path uses `QuerySet.update()`, which bypasses `auto_now`. Found on
    the dev instance 2026-08-07: mob04's document had been rewritten minutes before
    and `updated_at` still read a week earlier, so every handset whose cursor was
    past that timestamp would have gone on rendering the superseded document while
    the server reported a successful publish.
    """
    from django.core.management import call_command
    from forms_engine.models import FormSchema

    call_command("seed_form_schemas")
    schema = FormSchema.objects.get(code="mob04_community", version=1)
    before = schema.updated_at

    FormSchema.objects.filter(pk=schema.pk).update(document={"stale": True})
    call_command("seed_form_schemas")

    schema.refresh_from_db()
    assert schema.document != {"stale": True}, "the reconcile must restore the document"
    assert schema.updated_at > before, "…and say so on the stream the device reads"
