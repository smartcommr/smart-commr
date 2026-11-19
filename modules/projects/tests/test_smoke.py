"""Smoke test: the projects app is installed and importable under its short label."""

from django.apps import apps


def test_app_installed():
    assert apps.is_installed("projects")


def test_services_importable():
    import projects.services  # noqa: F401
