from django.urls import path

from .endpoints import SyncBatchView, SyncInboxView, SyncReferenceView, SyncSchemasView, SyncSettlementsView

urlpatterns = [
    path("batch", SyncBatchView.as_view(), name="sync-batch"),
    path("schemas", SyncSchemasView.as_view(), name="sync-schemas"),
    path("reference", SyncReferenceView.as_view(), name="sync-reference"),
    path("settlements", SyncSettlementsView.as_view(), name="sync-settlements"),
    path("inbox", SyncInboxView.as_view(), name="sync-inbox"),
]
