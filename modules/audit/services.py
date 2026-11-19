"""
Audit service layer — the module's public interface (W-BE-001).

AuditService.record() is the single entry point every module calls to append an
event (W-SYS-041). It stores a sha256 of the write payload, never the payload
itself (architecture §9.2). Recording is best-effort: a failure to write an
audit row must never break the action being audited, so record() swallows and
logs its own exceptions. Callers extract `ip` at the endpoint and pass it as a
plain kwarg — services never see request objects.
"""

import hashlib
import json
import logging
from typing import Any, Optional

from .enums import AuditVerb
from .models import AuditEvent

logger = logging.getLogger(__name__)


def hash_payload(payload: Optional[dict]) -> str:
    """Canonical-JSON sha256 of a write payload. Empty payload → empty string."""
    if not payload:
        return ""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class AuditService:
    @staticmethod
    def record(
        *,
        actor: Any = None,
        verb: str = "",
        entity_type: str = "",
        entity_id: Any = "",
        payload: Optional[dict] = None,
        ip: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> Optional[AuditEvent]:
        """
        Append one audit event. Returns the row (or None on failure — never raises).

        `actor` is a User instance or None (system/anonymous action). `verb` is an
        AuditVerb value. `payload` is the validated input dict; only its hash is stored.
        """
        try:
            return AuditEvent.objects.create(
                actor=actor if getattr(actor, "pk", None) else None,
                actor_email=getattr(actor, "email", "") or "",
                verb=verb,
                entity_type=entity_type or "",
                entity_id=str(entity_id) if entity_id else "",
                payload_hash=hash_payload(payload),
                ip=ip,
                metadata=metadata or {},
            )
        except Exception:  # noqa: BLE001 — auditing must not break the audited action
            logger.exception("Failed to record audit event verb=%s entity=%s", verb, entity_type)
            return None

    @staticmethod
    def exists(**filters: Any) -> bool:
        """Whether any audit event matches the given field filters (public query API)."""
        return AuditEvent.objects.filter(**filters).exists()

    @staticmethod
    def count(**filters: Any) -> int:
        """Number of audit events matching the given field filters."""
        return AuditEvent.objects.filter(**filters).count()

    @staticmethod
    def _serialize(event: AuditEvent) -> dict:
        return {
            "id": str(event.id),
            "actor": str(event.actor_id) if event.actor_id else None,
            "actor_email": event.actor_email,
            "verb": event.verb,
            "entity_type": event.entity_type,
            "entity_id": event.entity_id,
            "ip": event.ip,
            "metadata": event.metadata,
            "created_at": event.created_at.isoformat(),
        }

    @staticmethod
    def search(*, filters: Optional[dict] = None, limit: int = 50, offset: int = 0) -> dict:
        """
        Audit Explorer query API (W-SYS-041): newest-first, filtered, offset-paged.

        This is a pure read over the append-only log — it does NOT gate access
        (audit is the lowest layer and cannot import identity). Callers that expose
        it over HTTP MUST authorize first; `identity.services.search_audit` is the
        gated entry point (VIEW_AUDIT). Supported filters: actor (id), actor_email
        (icontains), verb, entity_type, entity_id, date_from/date_to (created_at range).
        """
        filters = filters or {}
        qs = AuditEvent.objects.select_related("actor").all()
        if filters.get("actor"):
            qs = qs.filter(actor_id=filters["actor"])
        if filters.get("actor_email"):
            qs = qs.filter(actor_email__icontains=filters["actor_email"])
        if filters.get("verb"):
            qs = qs.filter(verb=filters["verb"])
        if filters.get("entity_type"):
            qs = qs.filter(entity_type=filters["entity_type"])
        if filters.get("entity_id"):
            qs = qs.filter(entity_id=str(filters["entity_id"]))
        if filters.get("date_from"):
            qs = qs.filter(created_at__gte=filters["date_from"])
        if filters.get("date_to"):
            qs = qs.filter(created_at__lte=filters["date_to"])

        total = qs.count()
        limit = max(1, min(int(limit or 50), 200))
        offset = max(0, int(offset or 0))
        results = [AuditService._serialize(e) for e in qs[offset : offset + limit]]
        return {
            "success": True,
            "message": "Audit events retrieved.",
            "data": {"results": results, "count": total, "limit": limit, "offset": offset},
        }


__all__ = ["AuditService", "AuditVerb", "hash_payload"]
