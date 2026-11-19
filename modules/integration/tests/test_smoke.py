"""Smoke test: the integration app is installed and importable under its short label."""

from django.apps import apps


def test_app_installed():
    assert apps.is_installed("integration")


def test_services_importable():
    import integration.services  # noqa: F401
