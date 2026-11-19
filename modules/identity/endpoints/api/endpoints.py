"""
Identity auth endpoints — thin views only (no business logic).

Pattern: serializer validates → AuthService does the work → APIResponse.from_service.
The rotating refresh token is delivered in an httpOnly cookie scoped to
/api/v1/auth (W-SYS-001); the access token is returned in the body for the SPA
to hold in memory. Auth endpoints disable authentication so an expired access
token never turns a login/refresh/logout into a 401.
"""

from django.conf import settings
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from common.exceptions import APIResponse
from common.http import client_ip

from ...serializers import (
    LoginSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
)
from ...services import AuthService


def _set_refresh_cookie(response, token: str) -> None:
    response.set_cookie(
        settings.JWT_REFRESH_COOKIE_NAME,
        token,
        max_age=int(settings.SIMPLE_JWT["REFRESH_TOKEN_LIFETIME"].total_seconds()),
        httponly=True,
        secure=settings.JWT_COOKIE_SECURE,
        samesite=settings.JWT_COOKIE_SAMESITE,
        path=settings.JWT_REFRESH_COOKIE_PATH,
    )


def _clear_refresh_cookie(response) -> None:
    response.delete_cookie(settings.JWT_REFRESH_COOKIE_NAME, path=settings.JWT_REFRESH_COOKIE_PATH)


class LoginView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]
    # Per-IP request throttle in front of the per-account lockout (W-SYS-001 / W-NFR-003).
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    @extend_schema(request=LoginSerializer, responses={200: None}, tags=["auth"])
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        result = AuthService.login(ip=client_ip(request), **serializer.validated_data)
        if result.get("success"):
            token = result["data"].pop("refresh", None)
            response = APIResponse.from_service(result)
            if token:
                _set_refresh_cookie(response, token)
            return response
        return APIResponse.from_service(result)


class RefreshView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]

    @extend_schema(request=None, responses={200: None}, tags=["auth"])
    def post(self, request):
        raw = request.COOKIES.get(settings.JWT_REFRESH_COOKIE_NAME)
        result = AuthService.refresh(raw, ip=client_ip(request))
        if result.get("success"):
            token = result["data"].pop("refresh", None)
            response = APIResponse.from_service(result)
            if token:
                _set_refresh_cookie(response, token)
            return response
        return APIResponse.from_service(result)


class LogoutView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]

    @extend_schema(request=None, responses={200: None}, tags=["auth"])
    def post(self, request):
        raw = request.COOKIES.get(settings.JWT_REFRESH_COOKIE_NAME)
        result = AuthService.logout(raw, ip=client_ip(request))
        response = APIResponse.from_service(result)
        _clear_refresh_cookie(response)
        return response


class PasswordResetRequestView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_reset"

    @extend_schema(request=PasswordResetRequestSerializer, responses={200: None}, tags=["auth"])
    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        result = AuthService.request_password_reset(serializer.validated_data["email"], ip=client_ip(request))
        return APIResponse.from_service(result)


class PasswordResetConfirmView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_reset"

    @extend_schema(request=PasswordResetConfirmSerializer, responses={200: None}, tags=["auth"])
    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        result = AuthService.confirm_password_reset(ip=client_ip(request), **serializer.validated_data)
        return APIResponse.from_service(result)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: None}, tags=["auth"])
    def get(self, request):
        return APIResponse.from_service(AuthService.me(request.user))
