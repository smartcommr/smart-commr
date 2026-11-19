"""
Notification email (phase 57) — private to this module; the services call it.

Two sends:

* **Immediate** — one notification, one email, as soon as the fan-out commits.
* **Digest** — every unread, un-emailed digest-mode notification a person has,
  in one email, on a beat schedule. A notification the person already read in
  the bell is not emailed: they have seen it, and an email that repeats the bell
  is the kind people learn to ignore.

Deliverability is a property of the message as much as of the server
(docs/deployment.md §10): every email carries a plain-text and an HTML part, a
From on the instance's own domain, links on the instance's own host, and the
RFC 8058 one-click `List-Unsubscribe` pair Gmail and Yahoo require of bulk senders.
"""

import logging
import smtplib
from typing import Any, Optional

from django.conf import settings
from django.core import signing
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

logger = logging.getLogger(__name__)

_UNSUBSCRIBE_SALT = "notifications.unsubscribe"
#: An unsubscribe link outlives any one email; a year covers a forgotten inbox.
UNSUBSCRIBE_MAX_AGE = 365 * 24 * 60 * 60
ALL_KINDS = "all"


def unsubscribe_token(user_id: Any, kind: str) -> str:
    return signing.dumps({"u": str(user_id), "k": kind}, salt=_UNSUBSCRIBE_SALT, compress=True)


def read_unsubscribe_token(token: str) -> Optional[dict]:
    try:
        data = signing.loads(token or "", salt=_UNSUBSCRIBE_SALT, max_age=UNSUBSCRIBE_MAX_AGE)
    except signing.BadSignature:
        return None
    if not isinstance(data, dict) or not data.get("u") or not data.get("k"):
        return None
    return data


def absolute(path: str) -> str:
    base = settings.FRONTEND_URL.rstrip("/")
    if not path:
        return f"{base}/notifications"
    return path if path.startswith("http") else f"{base}{path if path.startswith('/') else '/' + path}"


def _api_base() -> str:
    """Where the one-click unsubscribe POST lands — Django serves `/api` on the same
    host as the SPA in production, so FRONTEND_URL is the API's host too."""
    return getattr(settings, "NOTIFICATIONS_API_BASE_URL", "") or settings.FRONTEND_URL.rstrip("/")


def _org_name(user) -> str:
    from organization.services import OrganizationService

    try:
        result = OrganizationService.get_profile(user)
        return (result.get("data") or {}).get("org_name") or "SMART CoMM-R"
    except Exception:  # noqa: BLE001 — branding must never block a send
        return "SMART CoMM-R"


def send(user, *, subject: str, template: str, context: dict, kind: str) -> bool:
    """Render `notifications/email/<template>.{txt,html}` and send it to `user`.

    Returns True when the SMTP server accepted the message. A recipient the server
    refuses outright (a dead address on the local domain, a syntax error) returns
    False and is logged — it is not retried, because retrying a refusal is how a
    small instance earns a bad reputation.
    """
    if not getattr(user, "email", ""):
        return False
    token = unsubscribe_token(user.pk, kind)
    unsubscribe_page = absolute(f"/unsubscribe?token={token}")
    one_click = f"{_api_base()}/api/v1/notifications/unsubscribe?token={token}"
    ctx = {
        "org_name": _org_name(user),
        "recipient_name": (user.get_full_name() or "").strip() or user.email,
        "settings_url": absolute("/settings/notifications"),
        "unsubscribe_url": unsubscribe_page,
        **context,
    }
    text = render_to_string(f"notifications/email/{template}.txt", ctx)
    html = render_to_string(f"notifications/email/{template}.html", ctx)
    message = EmailMultiAlternatives(
        subject=subject[:200],
        body=text,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[user.email],
        headers={
            "List-Unsubscribe": f"<{one_click}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
            # Tells auto-responders not to answer a machine (RFC 3834).
            "Auto-Submitted": "auto-generated",
        },
    )
    message.attach_alternative(html, "text/html")
    try:
        message.send(fail_silently=False)
    except smtplib.SMTPRecipientsRefused:
        logger.warning("notification email refused for recipient user=%s", user.pk)
        return False
    return True
