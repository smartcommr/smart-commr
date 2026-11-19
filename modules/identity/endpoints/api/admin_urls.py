"""Identity administration routes under /api/v1/identity/ (SRD §5.3 pattern)."""

from django.urls import path

from .admin_endpoints import (
    AuditExplorerView,
    PermissionCatalogueView,
    RoleDetailView,
    RolesView,
    UserArchiveView,
    UserDetailView,
    UserProjectsView,
    UserUnlockView,
    UsersView,
)

urlpatterns = [
    path("users", UsersView.as_view(), name="identity-users"),
    path("users/<uuid:user_id>", UserDetailView.as_view(), name="identity-user-detail"),
    path("users/<uuid:user_id>/unlock", UserUnlockView.as_view(), name="identity-user-unlock"),
    path("users/<uuid:user_id>/archive", UserArchiveView.as_view(), name="identity-user-archive"),
    path("users/<uuid:user_id>/projects", UserProjectsView.as_view(), name="identity-user-projects"),
    path("roles", RolesView.as_view(), name="identity-roles"),
    path("roles/<uuid:role_id>", RoleDetailView.as_view(), name="identity-role-detail"),
    path("permissions", PermissionCatalogueView.as_view(), name="identity-permissions"),
    path("audit", AuditExplorerView.as_view(), name="identity-audit-explorer"),
]
