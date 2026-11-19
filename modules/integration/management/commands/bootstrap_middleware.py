"""
Connect the bundled DHIS2 middleware container to this platform (phase 58).

    python manage.py bootstrap_middleware --url http://dhis2-middleware.commr.internal:8000/hooks/commr

Idempotent: a re-run updates the webhook it made instead of adding another, and only
issues a token when the middleware has no active one (`--rotate-token` to replace
it). The signing secret comes from DHIS2_MIDDLEWARE_WEBHOOK_SECRET when set — the
same value goes in envs/.env.middleware — otherwise one is generated and printed.
Runbook: docs/deployment.md §11; payload: docs/dhis2-indicator-push.md.
"""

import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from integration.services import MiddlewareBootstrapService


class Command(BaseCommand):
    help = "Register the bundled DHIS2 middleware's webhook and issue its read token (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument("--url", default=os.getenv("DHIS2_MIDDLEWARE_WEBHOOK_URL", ""), help="Where the middleware receives webhooks (default: $DHIS2_MIDDLEWARE_WEBHOOK_URL).")
        parser.add_argument("--as", dest="email", default="", help="Run as this user (default: the first active superuser).")
        parser.add_argument("--rotate-token", action="store_true", help="Replace the middleware's existing token.")

    def handle(self, *args, url="", email="", rotate_token=False, **options):
        users = get_user_model().objects.filter(is_active=True)
        actor = users.filter(email=email).first() if email else users.filter(is_superuser=True).order_by("created_at").first()
        if actor is None:
            raise CommandError(f"No active user {email!r}." if email else "No active superuser; pass --as <email>.")

        result = MiddlewareBootstrapService.bootstrap(actor, url=url, secret=os.getenv("DHIS2_MIDDLEWARE_WEBHOOK_SECRET", ""), rotate_token=rotate_token)
        if not result["success"]:
            raise CommandError(result["message"])
        data = result["data"]
        self.stdout.write(f"Webhook {data['webhook']} {'created' if data['webhook_created'] else 'updated'} → {url}")
        if data["secret"]:
            self.stdout.write(f"Signing secret (shown once — put it in envs/.env.middleware as COMMR_WEBHOOK_SECRET):\n  {data['secret']}")
        if data["token"]:
            self.stdout.write(f"API token (shown once — put it in envs/.env.middleware as COMMR_API_TOKEN):\n  {data['token']}")
        else:
            self.stdout.write("The middleware already has an active token; pass --rotate-token to replace it.")
