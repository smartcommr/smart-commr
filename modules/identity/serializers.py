"""Input + output serializers for identity.

Input serializers validate request bodies in the endpoint (serializer.is_valid);
their validated dict is handed to a service. Output serializers build the
response `data`; UserSerializer mixes in PIISerializerMixin so phone is stripped
for sessions without `view_pii` (W-SYS-004).
"""

from audit.services import AuditVerb
from rest_framework import serializers

from common.serializers import PII, PIISerializerMixin

from .enums import Language, Permission
from .models import Role, User


def _validate_permission_codes(codes: list[str]) -> list[str]:
    valid = set(Permission.values)
    unknown = [c for c in codes if c not in valid]
    if unknown:
        raise serializers.ValidationError(f"Unknown permission code(s): {', '.join(sorted(unknown))}")
    return codes


# --------------------------------------------------------------------------- #
# Auth input
# --------------------------------------------------------------------------- #
class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    # Optional device binding for mobile sessions (architecture §9.1): when present,
    # it is embedded as a JWT claim so the sync API can bind the device (Phase 6).
    device_id = serializers.CharField(required=False, allow_blank=True, max_length=128)


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(write_only=True, style={"input_type": "password"})


# --------------------------------------------------------------------------- #
# User CRUD input
# --------------------------------------------------------------------------- #
class UserCreateSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    first_name = serializers.CharField(required=False, allow_blank=True, default="")
    last_name = serializers.CharField(required=False, allow_blank=True, default="")
    phone = serializers.CharField(required=False, allow_blank=True, default="")
    language = serializers.ChoiceField(choices=Language.choices, default=Language.EN)
    is_active = serializers.BooleanField(default=True)
    role_ids = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)
    project_ids = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)


class UserUpdateSerializer(serializers.Serializer):
    first_name = serializers.CharField(required=False, allow_blank=True)
    last_name = serializers.CharField(required=False, allow_blank=True)
    phone = serializers.CharField(required=False, allow_blank=True)
    language = serializers.ChoiceField(choices=Language.choices, required=False)
    is_active = serializers.BooleanField(required=False)
    role_ids = serializers.ListField(child=serializers.UUIDField(), required=False)
    project_ids = serializers.ListField(child=serializers.UUIDField(), required=False)


class ProjectAssignmentSerializer(serializers.Serializer):
    """Replace a user's project assignments (W-SYS-024).

    An empty list is valid and is how an administrator stands somebody down, so
    `allow_empty` stays true — unlike a project's states, where empty would mean
    a programme covering nowhere.
    """

    project_ids = serializers.ListField(child=serializers.UUIDField(), allow_empty=True)


# --------------------------------------------------------------------------- #
# Role CRUD input
# --------------------------------------------------------------------------- #
class RoleCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    permissions = serializers.ListField(child=serializers.CharField(), required=False, default=list)

    def validate_permissions(self, value):
        return _validate_permission_codes(value)


class RoleUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    permissions = serializers.ListField(child=serializers.CharField(), required=False)

    def validate_permissions(self, value):
        return _validate_permission_codes(value)


# --------------------------------------------------------------------------- #
# Audit Explorer query (W-SYS-041)
# --------------------------------------------------------------------------- #
class AuditQuerySerializer(serializers.Serializer):
    actor = serializers.UUIDField(required=False)
    actor_email = serializers.CharField(required=False, allow_blank=True)
    verb = serializers.ChoiceField(choices=AuditVerb.choices, required=False)
    entity_type = serializers.CharField(required=False, allow_blank=True)
    entity_id = serializers.CharField(required=False, allow_blank=True)
    date_from = serializers.DateTimeField(required=False)
    date_to = serializers.DateTimeField(required=False)
    limit = serializers.IntegerField(required=False, min_value=1, max_value=200, default=50)
    offset = serializers.IntegerField(required=False, min_value=0, default=0)


# --------------------------------------------------------------------------- #
# Output
# --------------------------------------------------------------------------- #
class RoleRefSerializer(serializers.ModelSerializer):
    class Meta:
        model = Role
        fields = ["id", "name"]


class UserSerializer(PIISerializerMixin, serializers.ModelSerializer):
    roles = RoleRefSerializer(many=True, read_only=True)
    is_locked = serializers.SerializerMethodField()
    full_name = serializers.CharField(source="get_full_name", read_only=True)
    phone = PII(serializers.CharField(read_only=True))
    projects = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "first_name",
            "last_name",
            "full_name",
            "phone",
            "language",
            "is_active",
            "is_superuser",
            "is_locked",
            "locked_until",
            "roles",
            "projects",
            "created_at",
        ]

    def get_projects(self, obj) -> list:
        """Assigned projects (W-SYS-024) — the Users list shows who can sign in on a handset."""
        from .services import assigned_projects

        return assigned_projects(obj)

    def get_is_locked(self, obj) -> bool:
        from django.utils import timezone

        return bool(obj.locked_until and obj.locked_until > timezone.now())


class RoleSerializer(serializers.ModelSerializer):
    user_count = serializers.IntegerField(source="users.count", read_only=True)

    class Meta:
        model = Role
        fields = ["id", "name", "description", "permissions", "is_system", "user_count", "created_at"]


class PermissionCatalogueSerializer(serializers.Serializer):
    """One catalogue entry for the role editor (W-UI-006)."""

    code = serializers.CharField()
    label = serializers.CharField()
