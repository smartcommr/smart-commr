"""
FormsEngine API endpoints — thin views only (no business logic).

Pattern: serializer validates → FormsEngineService does the work → APIResponse.from_service.
"""

from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from common.exceptions import APIResponse

from ...services import FormsEngineService


class FormSchemasView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["forms"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(FormsEngineService.list_schemas(request.user))


class FormSchemaDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["forms"], responses={200: None})
    def get(self, request, code, version=None):
        return APIResponse.from_service(FormsEngineService.get_schema(request.user, code, version))
