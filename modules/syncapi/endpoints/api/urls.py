from django.urls import path

from .endpoints import SyncBatchView, SyncInboxView, SyncReferenceView, SyncSchemasView

urlpatterns = [
    path("batch", SyncBatchView.as_view(), name="sync-batch"),
    path("schemas", SyncSchemasView.as_view(), name="sync-schemas"),
    path("reference", SyncReferenceView.as_view(), name="sync-reference"),
    path("inbox", SyncInboxView.as_view(), name="sync-inbox"),
]
