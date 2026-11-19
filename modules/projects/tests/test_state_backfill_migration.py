"""
The 0007 backfill: every legacy project ends up covering somewhere (W-SYS-023).

This migration is the reason `state_out_of_scope` can fail closed on an empty
set. If it were wrong — if a project could come out the other side covering
nothing — the constraint would refuse every community on that project rather
than the wrong ones, so both branches of the rule are pinned here.

The migration's function is called directly against the real app registry rather
than replayed through `MigrationExecutor`: the logic is what needs pinning, and
running it against live models is what makes this readable a year from now.
"""

import pytest
from django.apps import apps as real_apps

from projects.models import ProjectState
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import StateFactory, WardFactory

pytestmark = pytest.mark.django_db


def _backfill():
    """The migration's own function, run against the real registry."""
    from importlib import import_module

    module = import_module("projects.migrations.0007_backfill_project_states")
    module.backfill(real_apps, None)


def test_a_project_inherits_the_states_of_its_communities():
    ward_a, ward_b = WardFactory(), WardFactory()
    project = ProjectFactory()
    make_community(project=project, ward=ward_a)
    make_community(project=project, ward=ward_b)
    ProjectState.objects.filter(project=project).delete()  # back to the pre-migration state

    _backfill()

    covered = set(ProjectState.objects.filter(project=project).values_list("state_id", flat=True))
    assert covered == {ward_a.lga.state_id, ward_b.lga.state_id}


def test_a_project_with_no_communities_gets_every_active_state():
    """Empty would mean "covers nowhere", which fails closed on every mapping."""
    live, retired = StateFactory(), StateFactory(active=False)
    project = ProjectFactory()

    _backfill()

    covered = set(ProjectState.objects.filter(project=project).values_list("state_id", flat=True))
    assert live.id in covered
    assert retired.id not in covered


def test_the_backfill_is_idempotent():
    ward = WardFactory()
    project = ProjectFactory()
    make_community(project=project, ward=ward)
    ProjectState.objects.filter(project=project).delete()

    _backfill()
    _backfill()

    assert ProjectState.objects.filter(project=project, state_id=ward.lga.state_id).count() == 1
