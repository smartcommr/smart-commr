"""
Syncapi API endpoints — thin views only (no business logic).

Pattern: serializer validates → SyncapiService does the work → APIResponse.from_service.
The bound device is read from the `device_id` JWT claim (architecture §9.1) off the
validated access token, never trusted from the request body alone.
"""

from django.conf import settings
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from common.exceptions import APIResponse
from common.http import client_ip

from ...serializers import (
    SyncBatchResponseSerializer,
    SyncBatchSerializer,
    SyncInboxStreamSerializer,
    SyncReferenceStreamSerializer,
    SyncSchemaStreamSerializer,
    SyncSettlementStreamSerializer,
)
from ...services import SyncapiService


def _device_claim(request):
    """The device_id bound into the JWT at login (None for non-mobile sessions)."""
    auth = getattr(request, "auth", None)
    if auth is None:
        return None
    try:
        return auth.get(settings.JWT_DEVICE_CLAIM)
    except AttributeError:
        return None


class SyncBatchView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["sync"], request=SyncBatchSerializer, responses={200: SyncBatchResponseSerializer})
    def post(self, request):
        serializer = SyncBatchSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        data = serializer.validated_data
        return APIResponse.from_service(
            SyncapiService.push_batch(
                request.user,
                data["device_id"],
                data["batch_no"],
                data["records"],
                token_device_id=_device_claim(request),
                ip=client_ip(request),
            )
        )


class SyncSchemasView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["sync"], responses={200: SyncSchemaStreamSerializer})
    def get(self, request):
        return APIResponse.from_service(SyncapiService.pull_schemas(request.user, request.query_params.get("cursor")))


class SyncReferenceView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["sync"], responses={200: SyncReferenceStreamSerializer})
    def get(self, request):
        return APIResponse.from_service(
            SyncapiService.pull_reference(
                request.user,
                request.query_params.get("cursor"),
                settlements_paged=request.query_params.get("settlements") == "paged",
            )
        )


class SyncSettlementsView(APIView):
    """`GET /sync/settlements` — settlements, paged (contract §7.19)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["sync"], responses={200: SyncSettlementStreamSerializer})
    def get(self, request):
        return APIResponse.from_service(SyncapiService.pull_settlements(request.user, request.query_params.get("cursor"), request.query_params.get("limit")))


class SyncInboxView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["sync"], responses={200: SyncInboxStreamSerializer})
    def get(self, request):
        return APIResponse.from_service(
            SyncapiService.pull_inbox(request.user, token_device_id=_device_claim(request), cursor=request.query_params.get("cursor"))
        )
