"""factory-boy factories for projects tests."""

import factory
from factory.django import DjangoModelFactory

from projects.models import Community, Project, ProjectState
from refdata.tests.factories import WardFactory


class ProjectFactory(DjangoModelFactory):
    class Meta:
        model = Project

    name = factory.Sequence(lambda n: f"Project {n}")


def cover_states(project, *states) -> None:
    """Declare the states a test project covers (W-SYS-023).

    A bare `ProjectFactory()` covers nowhere, and `state_out_of_scope` fails
    closed on that — so any test that maps a community *through the service*
    has to say where the project works, exactly as a real administrator does at
    creation. Tests that build communities straight through the ORM don't need
    it, but `make_community` calls it anyway so fixtures stay internally
    consistent with the invariant.
    """
    for state in states:
        ProjectState.objects.get_or_create(project=project, state=state)


def make_community(*, project=None, ward=None, settlement_name="Village", **kwargs) -> Community:
    """Create a Community with a consistent state→lga→ward chain."""
    project = project or ProjectFactory()
    ward = ward or WardFactory()
    cover_states(project, ward.lga.state)
    return Community.objects.create(
        project=project,
        state=ward.lga.state,
        lga=ward.lga,
        ward=ward,
        settlement_name=settlement_name,
        **kwargs,
    )
