"""factory-boy factories for identity tests."""

import factory
from factory.django import DjangoModelFactory

import uuid

from identity.models import ProjectAssignment, Role, User, UserRole

DEFAULT_PASSWORD = "Str0ngPass!99"


class UserFactory(DjangoModelFactory):
    class Meta:
        model = User
        skip_postgeneration_save = True

    email = factory.Sequence(lambda n: f"user{n}@test.local")
    first_name = "Test"
    is_active = True

    @factory.post_generation
    def password(self, create, extracted, **kwargs):
        self.set_password(extracted or DEFAULT_PASSWORD)
        if create:
            self.save()


class RoleFactory(DjangoModelFactory):
    class Meta:
        model = Role

    name = factory.Sequence(lambda n: f"Role {n}")
    permissions = factory.List([])


def user_with_permissions(*codes, **kwargs) -> User:
    """A user carrying a fresh role that bundles the given permission codes."""
    user = UserFactory(**kwargs)
    role = RoleFactory(permissions=list(codes))
    UserRole.objects.create(user=user, role=role)
    return user


def assign_to_project(user: User, project_id=None) -> uuid.UUID:
    """Give a user a project assignment, so a handset session is possible (W-SYS-025).

    The id is a soft reference and identity never dereferences it, so a bare
    uuid4 is a perfectly good project as far as this layer is concerned — tests
    that need a *real* project pass one in.
    """
    project_id = project_id or uuid.uuid4()
    ProjectAssignment.objects.get_or_create(user=user, project_id=project_id)
    return project_id


def make_super_admin(**kwargs) -> User:
    """A holder of the seeded "Instance Super Admin" system role (phase 53) — not a
    Django superuser, so the role alone is what exempts them."""
    from identity.enums import SUPER_ADMIN_ROLE_NAME

    user = UserFactory(**kwargs)
    role, _ = Role.objects.get_or_create(name=SUPER_ADMIN_ROLE_NAME, defaults={"is_system": True})
    UserRole.objects.create(user=user, role=role)
    return user


def mobile_user(**kwargs) -> User:
    """A user who can actually sign in on a handset — i.e. one with an assignment."""
    user = UserFactory(**kwargs)
    assign_to_project(user)
    return user
