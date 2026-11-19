"""Smoke test: the media_svc app is installed and importable under its short label."""

from django.apps import apps


def test_app_installed():
    assert apps.is_installed("media_svc")


def test_services_importable():
    import media_svc.services  # noqa: F401
