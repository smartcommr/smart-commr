"""
Organization API endpoints — thin views only (no business logic).

Pattern: serializer validates → service does the work → APIResponse.from_service.
"""

from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from common.exceptions import APIResponse
from common.http import client_ip

from ...serializers import ProfileUpdateSerializer, ToRUpdateSerializer
from ...services import OrganizationService, ToRService


class OrganizationProfileView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["organization"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(OrganizationService.get_profile(request.user))

    @extend_schema(tags=["organization"], request=ProfileUpdateSerializer, responses={200: None})
    def patch(self, request):
        serializer = ProfileUpdateSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(OrganizationService.update_profile(request.user, serializer.validated_data, ip=client_ip(request)))


class OnboardingStatusView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["organization"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(OrganizationService.onboarding_status(request.user))


class ToRView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["tor"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(ToRService.get_active(request.user))

    @extend_schema(tags=["tor"], request=ToRUpdateSerializer, responses={200: None})
    def patch(self, request):
        serializer = ToRUpdateSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(ToRService.update(request.user, serializer.validated_data, ip=client_ip(request)))


class ToRVersionsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["tor"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(ToRService.list_versions(request.user))
