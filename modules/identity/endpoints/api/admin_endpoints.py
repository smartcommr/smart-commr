"""
Identity administration endpoints — users, roles, permission catalogue.

Thin views: they pass request.user as the requester; the service runs the
permission gate (manage_users / manage_roles) and returns the result dict.
"""

from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from common.exceptions import APIResponse
from common.http import client_ip
from common.search import list_filters

from ...serializers import (
    AuditQuerySerializer,
    ProjectAssignmentSerializer,
    RoleCreateSerializer,
    RoleUpdateSerializer,
    UserCreateSerializer,
    UserUpdateSerializer,
)
from ...services import RoleService, UserService, search_audit


class UsersView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: None}, tags=["users"])
    def get(self, request):
        return APIResponse.from_service(UserService.list_users(request.user, list_filters(request.query_params, ("search", "role", "status", "project"))))

    @extend_schema(request=UserCreateSerializer, responses={201: None}, tags=["users"])
    def post(self, request):
        serializer = UserCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(UserService.create_user(request.user, serializer.validated_data, ip=client_ip(request)))


class UserDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: None}, tags=["users"])
    def get(self, request, user_id):
        return APIResponse.from_service(UserService.get_user(request.user, user_id))

    @extend_schema(request=UserUpdateSerializer, responses={200: None}, tags=["users"])
    def patch(self, request, user_id):
        serializer = UserUpdateSerializer(data=request.data, partial=True)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(UserService.update_user(request.user, user_id, serializer.validated_data, ip=client_ip(request)))

    @extend_schema(responses={200: None}, tags=["users"])
    def delete(self, request, user_id):
        # Deactivate, not remove — this verb predates the archive route below and the
        # SPA's "Deactivate" action calls it. Deleting a user is `POST …/archive`, so
        # that a reversible switch-off and a removal can never be confused for each
        # other by whichever client is calling.
        return APIResponse.from_service(UserService.deactivate_user(request.user, user_id, ip=client_ip(request)))


class UserArchiveView(APIView):
    """Delete a user, as far as the platform is concerned (`UserService.archive_user`).

    A separate route rather than an overload of `DELETE`: that verb already means
    "deactivate" to every existing caller, and quietly promoting it to a removal would
    turn the SPA's reversible Deactivate button into an irreversible one.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(request=None, responses={200: None}, tags=["users"])
    def post(self, request, user_id):
        return APIResponse.from_service(UserService.archive_user(request.user, user_id, ip=client_ip(request)))


class UserUnlockView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=None, responses={200: None}, tags=["users"])
    def post(self, request, user_id):
        return APIResponse.from_service(UserService.unlock_user(request.user, user_id, ip=client_ip(request)))


class UserProjectsView(APIView):
    """A user's project assignments (W-SYS-024).

    `PUT` rather than `PATCH`: the body is the complete set, and an empty list is
    a meaningful instruction — stand this person down — not a no-op.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: None}, tags=["users"])
    def get(self, request, user_id):
        return APIResponse.from_service(UserService.list_project_assignments(request.user, user_id))

    @extend_schema(request=ProjectAssignmentSerializer, responses={200: None}, tags=["users"])
    def put(self, request, user_id):
        serializer = ProjectAssignmentSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(
            UserService.set_project_assignments(request.user, user_id, serializer.validated_data["project_ids"], ip=client_ip(request))
        )


class RolesView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: None}, tags=["roles"])
    def get(self, request):
        return APIResponse.from_service(RoleService.list_roles(request.user, list_filters(request.query_params, ("search",))))

    @extend_schema(request=RoleCreateSerializer, responses={201: None}, tags=["roles"])
    def post(self, request):
        serializer = RoleCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(RoleService.create_role(request.user, serializer.validated_data, ip=client_ip(request)))


class RoleDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: None}, tags=["roles"])
    def get(self, request, role_id):
        return APIResponse.from_service(RoleService.get_role(request.user, role_id))

    @extend_schema(request=RoleUpdateSerializer, responses={200: None}, tags=["roles"])
    def patch(self, request, role_id):
        serializer = RoleUpdateSerializer(data=request.data, partial=True)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(RoleService.update_role(request.user, role_id, serializer.validated_data, ip=client_ip(request)))

    @extend_schema(responses={200: None}, tags=["roles"])
    def delete(self, request, role_id):
        return APIResponse.from_service(RoleService.delete_role(request.user, role_id, ip=client_ip(request)))


class PermissionCatalogueView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: None}, tags=["roles"])
    def get(self, request):
        return APIResponse.from_service(RoleService.permission_catalogue(request.user))


class AuditExplorerView(APIView):
    """Audit Explorer (W-SYS-041): admin-only, filter by actor/entity/verb/date range."""

    permission_classes = [IsAuthenticated]

    @extend_schema(parameters=[AuditQuerySerializer], responses={200: None}, tags=["audit"])
    def get(self, request):
        serializer = AuditQuerySerializer(data=request.query_params)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        params = dict(serializer.validated_data)
        limit = params.pop("limit", 50)
        offset = params.pop("offset", 0)
        return APIResponse.from_service(search_audit(request.user, params, limit=limit, offset=offset))
