from django.apps import AppConfig
from django.core.checks import register


class MediaSvcConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "media_svc"
    verbose_name = "Media Svc"

    def ready(self):
        # A media host the browser cannot reach breaks every upload and every stored
        # photograph while leaving no trace in the log (see checks.py).
        from .checks import check_media_public_endpoint

        register(check_media_public_endpoint, "deployment")
