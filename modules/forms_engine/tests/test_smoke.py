"""Smoke test: the forms_engine app is installed and importable under its short label."""

from django.apps import apps


def test_app_installed():
    assert apps.is_installed("forms_engine")


def test_services_importable():
    import forms_engine.services  # noqa: F401
