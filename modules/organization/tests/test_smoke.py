"""Smoke test: the organization app is installed and importable under its short label."""

from django.apps import apps


def test_app_installed():
    assert apps.is_installed("organization")


def test_services_importable():
    import organization.services  # noqa: F401
