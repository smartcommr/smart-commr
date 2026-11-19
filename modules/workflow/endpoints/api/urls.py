"""Review-workflow routes under /api/v1/review/ (SRD §5.3, W-SYS-040)."""

from django.urls import path

from .endpoints import ReviewQueueView, SubmissionDetailView, SubmissionReviewView

urlpatterns = [
    path("", ReviewQueueView.as_view(), name="review-queue"),
    path("<uuid:submission_id>", SubmissionDetailView.as_view(), name="submission-detail"),
    path("<uuid:submission_id>/action", SubmissionReviewView.as_view(), name="submission-review"),
]
