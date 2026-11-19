"""Auth routes under /api/v1/auth/ (SRD §5.3)."""

from django.urls import path

from .endpoints import (
    LoginView,
    LogoutView,
    MeView,
    PasswordResetConfirmView,
    PasswordResetRequestView,
    RefreshView,
)

urlpatterns = [
    path("token", LoginView.as_view(), name="auth-token"),
    path("refresh", RefreshView.as_view(), name="auth-refresh"),
    path("logout", LogoutView.as_view(), name="auth-logout"),
    path("password-reset", PasswordResetRequestView.as_view(), name="auth-password-reset"),
    path("password-reset/confirm", PasswordResetConfirmView.as_view(), name="auth-password-reset-confirm"),
    path("me", MeView.as_view(), name="auth-me"),
]
