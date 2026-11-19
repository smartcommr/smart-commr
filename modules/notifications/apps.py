"""
Notifications app — in-app (and, from phase 57, email) notices for reviewers and
Report Studio users (phase 56).

Like `integration`, it sits at the top of the module graph and nothing imports it:
`workflow` and `reporting` publish a name and a dict through `common.events`, and
`ready()` subscribes here. They never learn who is told.
"""

from django.apps import AppConfig


class NotificationsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "notifications"
    verbose_name = "Notifications"

    def ready(self):
        from . import events

        events.register()
