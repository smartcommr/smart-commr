"""Structural PII exclusion for donor-role sessions (W-SYS-004)."""

import pytest

from identity.enums import Permission
from identity.serializers import UserSerializer

from .factories import UserFactory, user_with_permissions

pytestmark = pytest.mark.django_db


def _pii_field_names() -> list[str]:
    return [name for name, field in UserSerializer().fields.items() if getattr(field, "pii", False)]


def test_serializer_declares_at_least_one_pii_field():
    # Guards against the donor assertion below becoming vacuous.
    assert _pii_field_names()


def test_donor_output_contains_no_pii_fields():
    donor = user_with_permissions(Permission.VIEW_DASHBOARDS)  # deliberately no view_pii
    target = UserFactory(phone="08012345678")
    data = UserSerializer(target, context={"requester": donor}).data
    for name in _pii_field_names():
        assert name not in data


def test_view_pii_holder_sees_pii_fields():
    viewer = user_with_permissions(Permission.VIEW_PII)
    target = UserFactory(phone="08012345678")
    data = UserSerializer(target, context={"requester": viewer}).data
    assert data.get("phone") == "08012345678"


def test_missing_requester_fails_closed():
    target = UserFactory(phone="08012345678")
    data = UserSerializer(target).data
    assert "phone" not in data
