"""Smoke test: the reporting app is installed and importable under its short label."""

from django.apps import apps


def test_app_installed():
    assert apps.is_installed("reporting")


def test_services_importable():
    import reporting.services  # noqa: F401
