"""Smoke test: the workflow app is installed and importable under its short label."""

from django.apps import apps


def test_app_installed():
    assert apps.is_installed("workflow")


def test_services_importable():
    import workflow.services  # noqa: F401
