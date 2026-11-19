"""Smoke test: the identity app is installed and importable under its short label."""

from django.apps import apps


def test_app_installed():
    assert apps.is_installed("identity")


def test_services_importable():
    import identity.services  # noqa: F401
