"""Smoke test: the audit app is installed and importable under its short label."""

from django.apps import apps


def test_app_installed():
    assert apps.is_installed("audit")


def test_services_importable():
    import audit.services  # noqa: F401
