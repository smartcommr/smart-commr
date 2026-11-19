"""The 7-day batch-replay cache is purged past its window (architecture §7.1)."""

from datetime import timedelta

import pytest
from django.utils import timezone

from syncapi.models import SyncBatch
from syncapi.services import SyncapiService

from .factories import SyncBatchFactory

pytestmark = pytest.mark.django_db


def test_purge_drops_only_expired_batches():
    old = SyncBatchFactory()
    SyncBatch.objects.filter(id=old.id).update(created_at=timezone.now() - timedelta(days=8))
    fresh = SyncBatchFactory()

    result = SyncapiService.purge_expired_batches()

    assert result["data"]["deleted"] == 1
    assert SyncBatch.objects.filter(id=fresh.id).exists()
    assert not SyncBatch.objects.filter(id=old.id).exists()
