"""
Opaque per-stream cursors for the mobile sync pull streams (architecture §7.1).

A cursor is an URL-safe base64 token wrapping `updated_at|id`. Two consumption
styles share the same token format:

  * Composite (schemas, inbox) — single-model streams paginate on the full
    `(updated_at, id)` key via `delta_q`, so the stream quiesces exactly (a row
    delivered this page is strictly excluded next page).
  * Timestamp (reference) — the multi-model reference stream advances on an
    `updated_at` high-water mark only; `id` is unused there.

`ModelMixin` guarantees every row carries `updated_at` (auto_now) and a UUIDv7
`id`, so these helpers are model-agnostic and never import a module's models.
"""

import base64
from typing import Optional, Tuple

from django.db.models import Q
from django.utils.dateparse import parse_datetime


def encode_cursor(updated_at, obj_id="") -> Optional[str]:
    """Pack (updated_at, id) into an opaque token; None when there is nothing to mark.

    `updated_at` may be a datetime or an already-ISO-formatted string.
    """
    if updated_at is None:
        return None
    ts = updated_at.isoformat() if hasattr(updated_at, "isoformat") else str(updated_at)
    raw = f"{ts}|{obj_id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def decode_cursor(token: Optional[str]) -> Tuple[Optional[object], str]:
    """Unpack a cursor token into (datetime|None, id_str). Malformed/empty → (None, '')."""
    if not token:
        return None, ""
    try:
        raw = base64.urlsafe_b64decode(token.encode()).decode()
        ts_str, _, id_str = raw.partition("|")
        return parse_datetime(ts_str), id_str
    except (ValueError, TypeError):
        return None, ""


def delta_q(since_ts, since_id: str) -> Q:
    """ORM filter for rows strictly after the composite (updated_at, id) cursor."""
    if since_ts is None:
        return Q()
    return Q(updated_at__gt=since_ts) | Q(updated_at=since_ts, id__gt=since_id)
