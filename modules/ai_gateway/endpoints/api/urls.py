"""AI Gateway routes under /api/v1/ai/ (SAD §5.5 — the optional tier's one seam)."""

from django.urls import path

from .endpoints import AICapabilitiesView

urlpatterns = [
    path("capabilities", AICapabilitiesView.as_view(), name="ai-capabilities"),
]
