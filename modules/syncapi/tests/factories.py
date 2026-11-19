"""factory-boy factories for syncapi tests."""

import factory
from django.utils import timezone
from factory.django import DjangoModelFactory

from syncapi.models import Device, SyncBatch


class DeviceFactory(DjangoModelFactory):
    class Meta:
        model = Device

    device_id = factory.Sequence(lambda n: f"device-{n}")
    registered_at = factory.LazyFunction(timezone.now)
    last_seen_at = factory.LazyFunction(timezone.now)


class SyncBatchFactory(DjangoModelFactory):
    class Meta:
        model = SyncBatch

    device_id = factory.Sequence(lambda n: f"device-{n}")
    batch_no = factory.Sequence(lambda n: n)
    idempotency_key = factory.LazyAttribute(lambda o: f"{o.device_id}:{o.batch_no}")
    response = factory.LazyFunction(dict)
    received_at = factory.LazyFunction(timezone.now)
