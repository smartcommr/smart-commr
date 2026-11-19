import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

app = Celery("config")

app.config_from_object("django.conf:settings", namespace="CELERY")

# Add module labels here as they grow Celery tasks
TASK_PACKAGES: list[str] = [
    "ai_gateway",
    "integration",
    "media_svc",
    "notifications",
    "reporting",
    "syncapi",
]
app.autodiscover_tasks(TASK_PACKAGES)
