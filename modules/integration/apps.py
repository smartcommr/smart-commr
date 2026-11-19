"""
Integration app — the platform side of the DHIS2 seam (SAD §4.2, §5.4, §6.5–6.6).

`ready()` is where the layering pays off: this module subscribes to the approval
events that `workflow`, `reporting` and `monitoring` publish through
`common.events`, so those modules keep no knowledge of webhooks and the import
graph stays one-directional (integration is the topmost layer).
"""

from django.apps import AppConfig


class IntegrationConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "integration"
    verbose_name = "Integration"

    def ready(self):
        from . import events

        events.register()
