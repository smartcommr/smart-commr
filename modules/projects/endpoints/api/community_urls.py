"""Community detail routes under /api/v1/communities/ (SRD §5.3)."""

from django.urls import path

from .endpoints import CommunityDetailView

urlpatterns = [
    path("<uuid:community_id>", CommunityDetailView.as_view(), name="community-detail"),
]
