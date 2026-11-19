"""Smoke test: the ai_gateway app is installed and importable under its short label."""

from django.apps import apps


def test_app_installed():
    assert apps.is_installed("ai_gateway")


def test_services_importable():
    import ai_gateway.services  # noqa: F401
