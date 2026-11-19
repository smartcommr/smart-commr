"""`manage.py send_test_email you@example.org` — prove the mail path end to end.

Sends through exactly what notifications use (DEFAULT_FROM_EMAIL, the configured
backend, the same headers), so a message that lands in the inbox with SPF, DKIM
and DMARC passing is the evidence the deliverability guide asks for
(docs/deployment.md §10).
"""

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone


class Command(BaseCommand):
    help = "Send one test email through the configured mail path."

    def add_arguments(self, parser):
        parser.add_argument("recipient", help="Where to send it (use a mail-tester.com address to get a score).")

    def handle(self, *args, **opts):
        to = opts["recipient"]
        stamp = timezone.now().isoformat(timespec="seconds")
        body = (
            "This is a test message from SMART CoMM-R.\n\n"
            f"Sent at {stamp} from {settings.DEFAULT_FROM_EMAIL} via {settings.EMAIL_BACKEND} ({settings.EMAIL_HOST or 'no host'}:{settings.EMAIL_PORT}).\n\n"
            "If it reached your inbox, open the original message and check that SPF, DKIM and DMARC all say PASS.\n"
        )
        message = EmailMultiAlternatives(
            subject="SMART CoMM-R mail test",
            body=body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[to],
            headers={"Auto-Submitted": "auto-generated"},
        )
        message.attach_alternative(f"<p>{body.replace(chr(10) + chr(10), '</p><p>')}</p>", "text/html")
        try:
            message.send(fail_silently=False)
        except Exception as exc:  # noqa: BLE001 — the operator needs the reason, verbatim
            raise CommandError(f"Sending failed: {exc!r}") from exc
        self.stdout.write(self.style.SUCCESS(f"Sent to {to} from {settings.DEFAULT_FROM_EMAIL} via {settings.EMAIL_HOST or settings.EMAIL_BACKEND}."))
