from django.apps import AppConfig


class ProjectsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "projects"
    verbose_name = "Projects"

    def ready(self):
        # Teach refdata that communities reference geo, so a referenced
        # state/LGA/ward/settlement is deactivated rather than hard-deleted.
        from .services import register_geo_reference_checkers, register_identity_project_resolver

        register_geo_reference_checkers()
        # Teach identity how to name the projects its assignments point at
        # (W-SYS-024). identity sits below projects and cannot import it, so the
        # knowledge has to travel this way round.
        register_identity_project_resolver()
