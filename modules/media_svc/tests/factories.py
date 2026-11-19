"""factory-boy factories for media_svc tests."""

import factory
from factory.django import DjangoModelFactory

from media_svc.models import MediaObject


class MediaObjectFactory(DjangoModelFactory):
    class Meta:
        model = MediaObject

    kind = "image"
    original_filename = "file.jpg"
    mime = "image/jpeg"
    size = 1024
    bucket_key = factory.Sequence(lambda n: f"image/test-{n}.jpg")
    uploaded = True
