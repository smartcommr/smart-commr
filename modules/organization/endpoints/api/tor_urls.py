"""ToR routes under /api/v1/ (SRD §5.3: GET/PATCH /api/v1/tor)."""

from django.urls import path

from .endpoints import ToRVersionsView, ToRView

urlpatterns = [
    path("tor", ToRView.as_view(), name="tor"),
    path("tor/versions", ToRVersionsView.as_view(), name="tor-versions"),
]
