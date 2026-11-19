"""factory-boy factories for audit tests."""

from factory.django import DjangoModelFactory

from audit.enums import AuditVerb
from audit.models import AuditEvent


class AuditEventFactory(DjangoModelFactory):
    class Meta:
        model = AuditEvent

    verb = AuditVerb.LOGIN
    entity_type = "identity.User"
