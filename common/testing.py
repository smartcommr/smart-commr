"""Test helpers shared across module suites (imported by test modules, not app code)."""

import pytest


def minio_available() -> bool:
    """Whether the MinIO server is reachable — integration tests skip if not."""
    from django.conf import settings
    from minio import Minio

    try:
        client = Minio(
            settings.MINIO_ENDPOINT,
            access_key=settings.MINIO_ACCESS_KEY,
            secret_key=settings.MINIO_SECRET_KEY,
            secure=settings.MINIO_USE_TLS,
        )
        client.bucket_exists(settings.MINIO_BUCKET)
        return True
    except Exception:  # noqa: BLE001
        return False


requires_minio = pytest.mark.skipif(not minio_available(), reason="MinIO not reachable (start docker-dev)")
