"""Media routes under /api/v1/media/ (SRD §5.3)."""

from django.urls import path

from .endpoints import MediaConfirmView, MediaDetailView, MediaUploadsView

urlpatterns = [
    path("uploads", MediaUploadsView.as_view(), name="media-uploads"),
    path("uploads/<uuid:media_id>/confirm", MediaConfirmView.as_view(), name="media-confirm"),
    path("<uuid:media_id>", MediaDetailView.as_view(), name="media-detail"),
]
