"""Notification routes under /api/v1/notifications/."""

from django.urls import path

from .endpoints import MarkAllReadView, MarkReadView, NotificationsView, PreferencesView, UnreadCountView, UnsubscribeView

urlpatterns = [
    path("", NotificationsView.as_view(), name="notifications"),
    path("unread-count", UnreadCountView.as_view(), name="notifications-unread-count"),
    path("read-all", MarkAllReadView.as_view(), name="notifications-read-all"),
    path("preferences", PreferencesView.as_view(), name="notifications-preferences"),
    path("unsubscribe", UnsubscribeView.as_view(), name="notifications-unsubscribe"),
    path("<uuid:notification_id>/read", MarkReadView.as_view(), name="notifications-read"),
]
