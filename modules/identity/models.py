"""
Users, roles, permission bundles, geo-scoped assignments (W-SYS-001/002/004).

Role is an admin-editable bundle of permission codes (not Django's built-in
Group/Permission); the effective permission set drives identity.services.authorize().
All models inherit common.mixins.ModelMixin (UUIDv7 pk, created_at/updated_at/created_by).
"""

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.contrib.postgres.fields import ArrayField
from django.core.exceptions import ValidationError
from django.db import models

from common.mixins import ModelMixin
from common.validators import validate_ng_phone_number

from .enums import Language, Permission


def validate_permission_codes(codes: list[str]) -> None:
    """Every entry in a Role.permissions list must be a known catalogue code."""
    valid = set(Permission.values)
    unknown = [c for c in codes if c not in valid]
    if unknown:
        raise ValidationError(f"Unknown permission code(s): {', '.join(sorted(unknown))}")


class UserManager(BaseUserManager):
    """Email is the identifier; there is no username."""

    use_in_migrations = True

    def _create_user(self, email: str, password: str | None, **extra_fields):
        if not email:
            raise ValueError("Users must have an email address.")
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email: str, password: str | None = None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email: str, password: str | None = None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        return self._create_user(email, password, **extra_fields)


class Role(ModelMixin):
    """A named, admin-editable bundle of permission codes (W-SYS-002)."""

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    permissions = ArrayField(
        models.CharField(max_length=64),
        default=list,
        blank=True,
        validators=[validate_permission_codes],
        help_text="Permission codes from identity.enums.Permission.",
    )
    # System roles are seeded on install (SRD §1.4); services forbid deleting
    # or renaming them so every instance keeps a known baseline.
    is_system = models.BooleanField(default=False)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    def clean(self) -> None:
        validate_permission_codes(self.permissions or [])


class User(ModelMixin, AbstractBaseUser, PermissionsMixin):
    """
    Custom user: email login, no username (W-SYS-001).

    Inherits ModelMixin (UUIDv7 pk + audit columns), AbstractBaseUser
    (password/last_login + auth plumbing) and PermissionsMixin (is_superuser).
    Django's groups/user_permissions M2Ms come along unused — this platform's
    authorization is the Role bundles below, checked via services.authorize().
    """

    email = models.EmailField(unique=True, db_index=True)
    first_name = models.CharField(max_length=150, blank=True)
    last_name = models.CharField(max_length=150, blank=True)
    phone = models.CharField(max_length=11, blank=True, validators=[validate_ng_phone_number])
    language = models.CharField(max_length=8, choices=Language.choices, default=Language.EN)

    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)

    # Archived = "deleted" as far as the admin UI is concerned: the account is gone from
    # the user list and can never sign in. The row stays, and that is deliberate —
    # `audit.AuditEvent.actor` is SET_NULL with an `actor_email` snapshot so a removal
    # never erases the trail, and every module's `created_by` points here, so dropping
    # the row would strip authorship from every record the person ever created.
    # Reversible by an administrator; `is_active` alone could not express it, because
    # "temporarily switched off" and "gone" need different answers in the users list.
    archived_at = models.DateTimeField(null=True, blank=True)

    # Lockout state (W-SYS-001): 10 failed attempts → locked 30 min or until admin unlock.
    failed_login_attempts = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)

    roles = models.ManyToManyField(
        "identity.Role",
        through="identity.UserRole",
        # UserRole also has an inherited created_by FK to User, so name the join fields.
        through_fields=("user", "role"),
        related_name="users",
        blank=True,
    )

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    objects = UserManager()

    class Meta:
        ordering = ["email"]

    def __str__(self) -> str:
        return self.email

    def get_full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip() or self.email

    def get_short_name(self) -> str:
        return self.first_name or self.email


class UserRole(ModelMixin):
    """
    Explicit user↔role join. It is a ModelMixin (not the implicit M2M table)
    so each grant carries a UUIDv7 pk and created_at/created_by (W-BE-002) —
    role assignments are themselves auditable.
    """

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="user_roles")
    role = models.ForeignKey(Role, on_delete=models.CASCADE, related_name="role_users")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "role"], name="uniq_user_role"),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} → {self.role_id}"


class GeoScopeAssignment(ModelMixin):
    """
    Geo-scoped assignment (W-SYS-002): constrains a user's list queries and
    review queues to a slice of the geography, at state / LGA / ward / project
    granularity (whichever fields are set; unset = no constraint at that level).

    The geo/project references are stored as **soft UUIDs**, not FKs, on purpose:
    identity is the foundational layer that every module imports for authorize(),
    so it must not import refdata/projects models. identity.services.scope_queryset
    resolves these ids against a caller-supplied queryset.
    """

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="geo_scopes")
    state_id = models.UUIDField(null=True, blank=True)
    lga_id = models.UUIDField(null=True, blank=True)
    ward_id = models.UUIDField(null=True, blank=True)
    project_id = models.UUIDField(null=True, blank=True)  # resolved once projects land (Phase 4)

    def __str__(self) -> str:
        return f"geo-scope for {self.user_id}"


class ProjectAssignment(ModelMixin):
    """
    Which projects a user works on (W-SYS-024) — a **membership** edge, and the
    gate a mobile session must pass (W-SYS-025).

    Deliberately not `GeoScopeAssignment.project_id`, which already exists and
    looks like it would do. `scope_queryset` has three properties that are right
    for a geographic slice and wrong for membership: it ORs its dimensions
    together (so holding a state scope *and* a project scope returns the union,
    not the intersection); zero rows means instance-wide, i.e. fail **open**;
    and scopes touching none of the caller's dimensions leave the queryset
    unfiltered. A membership gate needs the opposite of all three, and the one
    thing it must get right is that "no rows" means "no access". Overloading the
    geo model would have silently inverted that meaning for every web query
    already relying on fail-open.

    `project_id` is a soft UUID for the same reason the geo ids are — identity is
    the foundational layer every module imports for authorize(), so it must not
    import `projects`. Resolution back to names goes through the callback
    `projects.apps` registers via `register_project_resolver`.
    """

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="project_assignments")
    project_id = models.UUIDField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "project_id"], name="uniq_user_project_assignment"),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} → project {self.project_id}"
