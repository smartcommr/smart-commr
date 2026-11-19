"""factory-boy factories for forms_engine tests."""

import factory
from django.utils import timezone
from factory.django import DjangoModelFactory

from forms_engine.models import FormSchema


class FormSchemaFactory(DjangoModelFactory):
    class Meta:
        model = FormSchema

    code = factory.Sequence(lambda n: f"tool_{n}")
    version = 1
    title = "Test schema"
    document = factory.LazyFunction(lambda: {"type": "object"})
    published_at = factory.LazyFunction(timezone.now)
