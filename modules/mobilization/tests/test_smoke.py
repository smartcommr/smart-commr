"""Smoke test: the mobilization app is installed and importable under its short label."""

from django.apps import apps


def test_app_installed():
    assert apps.is_installed("mobilization")


def test_services_importable():
    import mobilization.services  # noqa: F401
