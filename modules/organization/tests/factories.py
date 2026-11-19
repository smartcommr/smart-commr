"""factory-boy factories for organization tests."""

from factory.django import DjangoModelFactory

from organization.models import Organization


class OrganizationFactory(DjangoModelFactory):
    class Meta:
        model = Organization

    org_name = "Test Organization"
