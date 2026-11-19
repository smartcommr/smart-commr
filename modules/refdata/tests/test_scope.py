"""identity.scope_queryset narrows lists by a user's geo assignment (W-SYS-002)."""

import pytest
from django.contrib.auth import get_user_model

from identity.services import assign_geo_scope, scope_queryset
from refdata.models import LGA, State

from .factories import LGAFactory, StateFactory

pytestmark = pytest.mark.django_db

User = get_user_model()


def _user(email):
    return User.objects.create_user(email=email, password="Str0ngPass!99")


def test_state_scope_filters_lgas():
    user = _user("scoped@test.local")
    state_a, state_b = StateFactory(), StateFactory()
    lga_a = LGAFactory(state=state_a)
    lga_b = LGAFactory(state=state_b)
    assign_geo_scope(user, state_id=state_a.id)

    ids = set(scope_queryset(user, LGA.objects.all(), state_field="state_id").values_list("id", flat=True))
    assert lga_a.id in ids
    assert lga_b.id not in ids


def test_unscoped_user_sees_everything():
    user = _user("unscoped@test.local")
    StateFactory()
    StateFactory()
    qs = scope_queryset(user, State.objects.all(), state_field="id")
    assert qs.count() == State.objects.count()


def test_superuser_bypasses_scope():
    su = User.objects.create_superuser(email="su@test.local", password="Str0ngPass!99")
    state_a = StateFactory()
    StateFactory()
    assign_geo_scope(su, state_id=state_a.id)
    qs = scope_queryset(su, State.objects.all(), state_field="id")
    assert qs.count() == State.objects.count()
