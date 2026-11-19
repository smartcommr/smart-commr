"""Integration administration routes under /api/v1/integration/ (SRD §5.3 pattern)."""

from django.urls import path

from .endpoints import (
    CatalogueView,
    DeliveriesView,
    DeliveryRetryView,
    IndicatorPushNowView,
    IndicatorPushOverviewView,
    TokenDetailView,
    TokenRotateView,
    TokensView,
    WebhookDetailView,
    WebhookRotateSecretView,
    WebhookSendIndicatorsView,
    WebhooksView,
)

urlpatterns = [
    path("catalogue", CatalogueView.as_view(), name="integration-catalogue"),
    path("tokens", TokensView.as_view(), name="integration-tokens"),
    path("tokens/<uuid:token_id>", TokenDetailView.as_view(), name="integration-token-detail"),
    path("tokens/<uuid:token_id>/rotate", TokenRotateView.as_view(), name="integration-token-rotate"),
    path("webhooks", WebhooksView.as_view(), name="integration-webhooks"),
    path("webhooks/<uuid:webhook_id>", WebhookDetailView.as_view(), name="integration-webhook-detail"),
    path("webhooks/<uuid:webhook_id>/rotate-secret", WebhookRotateSecretView.as_view(), name="integration-webhook-rotate-secret"),
    path("webhooks/<uuid:webhook_id>/send-indicators", WebhookSendIndicatorsView.as_view(), name="integration-webhook-send-indicators"),
    path("indicators", IndicatorPushOverviewView.as_view(), name="integration-indicators"),
    path("indicators/push", IndicatorPushNowView.as_view(), name="integration-indicators-push"),
    path("deliveries", DeliveriesView.as_view(), name="integration-deliveries"),
    path("deliveries/<uuid:delivery_id>/retry", DeliveryRetryView.as_view(), name="integration-delivery-retry"),
]
