"""Smoke test: the refdata app is installed and importable under its short label."""

from django.apps import apps


def test_app_installed():
    assert apps.is_installed("refdata")


def test_services_importable():
    import refdata.services  # noqa: F401
