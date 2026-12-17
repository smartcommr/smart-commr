"""
Projects API endpoints — thin views only (no business logic).

Pattern: serializer validates → service does the work → APIResponse.from_service.
A duplicate community (same state, LGA, ward and name in the project) is refused (phase 52).
"""

from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from common.exceptions import APIResponse
from common.http import client_ip, import_rows_from_request, stream_file
from common.search import list_filters

from ...serializers import CommunityInputSerializer, CommunityUpdateSerializer, ProjectInputSerializer, ProjectUpdateSerializer
from ...services import CommunityImportService, CommunityService, ProjectService


class ProjectsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["projects"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(ProjectService.list_projects(request.user, list_filters(request.query_params, ("search", "status", "state"))))

    @extend_schema(tags=["projects"], request=ProjectInputSerializer, responses={201: None})
    def post(self, request):
        s = ProjectInputSerializer(data=request.data)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(ProjectService.create_project(request.user, s.validated_data, ip=client_ip(request)))


class ProjectDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["projects"], responses={200: None})
    def get(self, request, project_id):
        return APIResponse.from_service(ProjectService.get_project(request.user, project_id))

    @extend_schema(tags=["projects"], request=ProjectUpdateSerializer, responses={200: None})
    def patch(self, request, project_id):
        s = ProjectUpdateSerializer(data=request.data, partial=True)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(ProjectService.update_project(request.user, project_id, s.validated_data, ip=client_ip(request)))

    @extend_schema(tags=["projects"], responses={200: None})
    def delete(self, request, project_id):
        return APIResponse.from_service(ProjectService.delete_project(request.user, project_id, ip=client_ip(request)))


class ProjectCommunitiesView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["communities"], responses={200: None})
    def get(self, request, project_id):
        # `after` / `limit` are the handset's keyset paging (contract §7.19).
        filters = list_filters(request.query_params, ("search", "state", "lga", "ward", "after", "limit"))
        return APIResponse.from_service(CommunityService.list_communities(request.user, project_id=project_id, filters=filters))

    @extend_schema(tags=["communities"], request=CommunityInputSerializer, responses={201: None})
    def post(self, request, project_id):
        s = CommunityInputSerializer(data=request.data)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(CommunityService.create_community(request.user, project_id, s.validated_data, ip=client_ip(request)))


class CommunityDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["communities"], responses={200: None})
    def get(self, request, community_id):
        return APIResponse.from_service(CommunityService.get_community(request.user, community_id))

    @extend_schema(tags=["communities"], request=CommunityUpdateSerializer, responses={200: None})
    def patch(self, request, community_id):
        s = CommunityUpdateSerializer(data=request.data, partial=True)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(CommunityService.update_community(request.user, community_id, s.validated_data, ip=client_ip(request)))

    @extend_schema(tags=["communities"], responses={200: None})
    def delete(self, request, community_id):
        return APIResponse.from_service(CommunityService.delete_community(request.user, community_id, ip=client_ip(request)))


class CommunityImportView(APIView):
    """Phase 52 — communities from a filled-in template. Dry run by default;
    `?commit=1` writes, all-or-nothing."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["communities"], request=None, responses={200: None})
    def post(self, request, project_id):
        rows, commit, source, error = import_rows_from_request(request)
        if error:
            return error
        return APIResponse.from_service(CommunityImportService.import_rows(request.user, project_id, rows, commit, ip=client_ip(request), source=source))


class CommunityImportTemplateView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["communities"], responses={200: None})
    def get(self, request, project_id):
        return stream_file(CommunityImportService.build_template(request.user, project_id))
