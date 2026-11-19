"""factory-boy factories for workflow tests."""

import uuid

import factory
from factory.django import DjangoModelFactory

from workflow.enums import SubmissionState
from workflow.models import Submission


class SubmissionFactory(DjangoModelFactory):
    class Meta:
        model = Submission

    device_id = factory.Sequence(lambda n: f"device-{n}")
    client_uuid = factory.LazyFunction(uuid.uuid4)
    tool_code = "mob05_stakeholder"
    form_version = 1
    state = SubmissionState.SYNCED
    payload = factory.LazyFunction(dict)
