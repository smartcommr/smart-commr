from django.apps import AppConfig


class OrganizationConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "organization"
    verbose_name = "Organization"

    def ready(self):
        # A ToR's location pins a state and an LGA, so refdata must not delete them.
        from .services import register_geo_reference_checkers

        register_geo_reference_checkers()
