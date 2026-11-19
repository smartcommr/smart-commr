"""Notification endpoints — thin: validate, call the service, format (phase 56)."""

from drf_spectacular.utils import extend_schema
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.views import APIView

from common.exceptions import APIResponse

from ...serializers import PreferencesInputSerializer
from ...services import NotificationService


class NotificationsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["notifications"], responses={200: None})
    def get(self, request):
        filters = {k: v for k, v in request.query_params.items() if k in ("unread", "limit", "offset")}
        return APIResponse.from_service(NotificationService.list_notifications(request.user, filters))


class UnreadCountView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["notifications"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(NotificationService.unread_summary(request.user))


class MarkReadView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["notifications"], request=None, responses={200: None})
    def post(self, request, notification_id):
        return APIResponse.from_service(NotificationService.mark_read(request.user, notification_id))


class MarkAllReadView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["notifications"], request=None, responses={200: None})
    def post(self, request):
        return APIResponse.from_service(NotificationService.mark_all_read(request.user))


class PreferencesView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["notifications"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(NotificationService.get_preferences(request.user))

    @extend_schema(tags=["notifications"], request=PreferencesInputSerializer, responses={200: None})
    def put(self, request):
        serializer = PreferencesInputSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(NotificationService.set_preferences(request.user, serializer.validated_data["items"]))


class UnsubscribeView(APIView):
    """One-click unsubscribe (RFC 8058). No sign-in: the signed token is the proof.

    Only POST acts. Mail providers send the one-click POST themselves; a GET is what
    a corporate link scanner does to every URL in an inbox, so a GET that
    unsubscribed would unsubscribe people who never clicked anything. The emailed
    footer link therefore opens the SPA's confirmation page, which POSTs here.
    """

    permission_classes = [AllowAny]
    authentication_classes: list = []

    @extend_schema(tags=["notifications"], request=None, responses={200: None})
    def post(self, request):
        token = request.query_params.get("token") or (request.data or {}).get("token", "")
        return APIResponse.from_service(NotificationService.unsubscribe(token))
