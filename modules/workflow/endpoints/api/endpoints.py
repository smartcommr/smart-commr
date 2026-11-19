"""
Workflow API endpoints — thin views only (no business logic).

Pattern: serializer validates → WorkflowService does the work → APIResponse.from_service.
"""

from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from common.exceptions import APIResponse
from common.http import client_ip

from ...serializers import ReviewActionSerializer
from ...services import WorkflowService


class ReviewQueueView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["review"], responses={200: None})
    def get(self, request):
        filters = {k: v for k, v in request.query_params.items()}
        return APIResponse.from_service(WorkflowService.list_queue(request.user, filters))


class SubmissionDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["review"], responses={200: None})
    def get(self, request, submission_id):
        return APIResponse.from_service(WorkflowService.get_submission(request.user, submission_id))


class SubmissionReviewView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["review"], request=ReviewActionSerializer, responses={200: None})
    def post(self, request, submission_id):
        serializer = ReviewActionSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        data = serializer.validated_data
        return APIResponse.from_service(
            WorkflowService.review(request.user, submission_id, data["action"], reason_code=data["reason_code"], reason=data["reason"], ip=client_ip(request))
        )
