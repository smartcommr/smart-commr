from django.apps import AppConfig


class MobilizationConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "mobilization"
    verbose_name = "Mobilization"

    def ready(self):
        # Register the review→materialize hooks for the mobile-captured tools
        # (approved MOB-02/MOB-05 submissions become typed rows). Imported lazily
        # to avoid an app-loading import cycle.
        from .services import register_geo_reference_checkers, register_mobilization_display_resolvers, register_mobilization_materializers

        register_mobilization_materializers()
        # Teach forms_engine how to name a stakeholder or a DIP day a submission
        # references — it is the lower layer and cannot import this one.
        register_mobilization_display_resolvers()
        # Screenings and DIP headers pin geo rows, so refdata must not delete them.
        register_geo_reference_checkers()
