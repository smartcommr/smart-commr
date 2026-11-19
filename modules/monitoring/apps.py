from django.apps import AppConfig


class MonitoringConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "monitoring"
    verbose_name = "Monitoring"

    def ready(self):
        # Register the MON-01 mobile row-delta handler with the generic workflow
        # hook (living-tracker updates ride the sync batch and auto-apply rather
        # than queueing for review — W-MON-001). Imported lazily to avoid an
        # app-loading import cycle.
        from .services import register_monitoring_handlers

        register_monitoring_handlers()
