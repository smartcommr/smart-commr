"""Smoke test: the syncapi app is installed and importable under its short label."""

from django.apps import apps


def test_app_installed():
    assert apps.is_installed("syncapi")


def test_services_importable():
    import syncapi.services  # noqa: F401
