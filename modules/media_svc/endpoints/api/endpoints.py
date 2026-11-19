"""
MediaSvc API endpoints — thin views only (no business logic).

Pattern: serializer validates → MediaService does the work → APIResponse.from_service.
"""

from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from common.exceptions import APIResponse

from ...serializers import UploadRequestSerializer
from ...services import MediaService


class MediaUploadsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["media"], request=UploadRequestSerializer, responses={201: None})
    def post(self, request):
        serializer = UploadRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(MediaService.request_upload(request.user, serializer.validated_data))


class MediaConfirmView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["media"], request=None, responses={200: None})
    def post(self, request, media_id):
        return APIResponse.from_service(MediaService.confirm_upload(request.user, media_id))


class MediaDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["media"], responses={200: None})
    def get(self, request, media_id):
        return APIResponse.from_service(MediaService.get(media_id))
