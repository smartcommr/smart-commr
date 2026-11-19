"""Organization routes under /api/v1/organization/ (SRD §5.3)."""

from django.urls import path

from .endpoints import OnboardingStatusView, OrganizationProfileView

urlpatterns = [
    path("profile", OrganizationProfileView.as_view(), name="organization-profile"),
    path("onboarding-status", OnboardingStatusView.as_view(), name="organization-onboarding-status"),
]
