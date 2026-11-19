from django.contrib import admin

from .models import IntegrationToken, Webhook, WebhookDelivery


@admin.register(IntegrationToken)
class IntegrationTokenAdmin(admin.ModelAdmin):
    list_display = ["name", "prefix", "principal", "active", "last_used_at", "created_at"]
    list_filter = ["active"]
    search_fields = ["name", "prefix"]
    # The digest is never editable here: rotation is a service operation that mints a
    # new secret and revokes the old one, keeping the audit chain intact.
    readonly_fields = ["prefix", "token_hash", "last_used_at", "revoked_at", "created_at", "updated_at"]


@admin.register(Webhook)
class WebhookAdmin(admin.ModelAdmin):
    list_display = ["name", "url", "active", "last_delivery_status", "last_delivery_at"]
    list_filter = ["active", "last_delivery_status"]
    readonly_fields = ["last_delivery_at", "last_delivery_status", "created_at", "updated_at"]


@admin.register(WebhookDelivery)
class WebhookDeliveryAdmin(admin.ModelAdmin):
    list_display = ["event", "webhook", "status", "attempts", "response_status", "created_at"]
    list_filter = ["status", "event"]
    readonly_fields = [f.name for f in WebhookDelivery._meta.fields]
