"""
Integration service layer — the module's public interface (W-BE-001), and the
platform half of the DHIS2 seam (SAD §4.2, §5.4, §6.5–6.6).

Four services, one rule each:

  * `TokenService`      — mint/rotate/revoke machine credentials. The secret is
                          shown once and stored only as a SHA-256 digest.
  * `PublicReadService` — the read-only `/api/v1/public/*` surface. Every method
                          checks the token's **scope**, then re-runs the ordinary
                          permission gate on the token's **principal**, then reads
                          through a lower module's service that filters to approved
                          records. Three independent narrowings, none of which can
                          widen the others (P-QA-6: the middleware is just another
                          external consumer, with no privileged path).
  * `FormReplicationService` — the one narrow *write*: a form definition enters
                          `forms_engine`'s ordinary publication workflow. It cannot
                          carry reporting values because it only ever calls
                          `FormsEngineService`, which knows nothing about
                          submissions (the one-way invariant, I-ADR-002).
  * `WebhookService`    — outbound event notification with HMAC signing, a visible
                          delivery log, and Celery-backed exponential backoff.

`integration` is the topmost layer: it imports lower modules' services and nothing
imports it. Approval events reach it through `common.events`, an in-process bus the
approving module publishes to without knowing a subscriber exists.
"""

import hashlib
import hmac
import json
import logging
import secrets
import urllib.error
import urllib.request
from datetime import timedelta
from typing import Any, Optional

from django.db import transaction
from django.utils import timezone

from audit.services import AuditService, AuditVerb
from common.cursors import decode_cursor, encode_cursor
from identity.enums import Permission
from identity.services import authorize
from monitoring.enums import PeriodType

from .enums import DeliveryStatus, TokenScope, WebhookEvent
from .models import IntegrationToken, Webhook, WebhookDelivery

logger = logging.getLogger(__name__)

TOKEN_PREFIX = "commr"
#: Attempt schedule for a webhook delivery (seconds). Five attempts over ~20 minutes,
#: then the chain is marked failed and stays in the log for an operator to re-queue.
RETRY_BACKOFF_SECONDS = (30, 120, 300, 900)
MAX_DELIVERY_ATTEMPTS = len(RETRY_BACKOFF_SECONDS) + 1
DELIVERY_TIMEOUT_SECONDS = 15

#: What the *principal* must already hold for a scope to mean anything (W-SYS-002).
#: A scope narrows the principal's rights; it never grants one they lack, so an
#: `aggregates:read` token backed by a user without `view_dashboards` reads nothing.
#: A tuple means "any of" — mirroring the web surfaces these reads mirror (the
#: official pool is readable by a report author or an approver).
SCOPE_PERMISSIONS: dict[str, tuple] = {
    TokenScope.SUBMISSIONS_READ: (Permission.REVIEW_SUBMISSIONS,),
    TokenScope.FACTS_READ: (Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS),
    TokenScope.AGGREGATES_READ: (Permission.VIEW_DASHBOARDS,),
    TokenScope.FORMS_REPLICATE: (Permission.MANAGE_FORMS,),
}

_ENTITY_TOKEN = "integration.IntegrationToken"
_ENTITY_WEBHOOK = "integration.Webhook"
_ENTITY_DELIVERY = "integration.WebhookDelivery"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _hash_secret(secret: str) -> str:
    """SHA-256 of the presented secret.

    Deliberately *not* PBKDF2/argon2: the secret is 256 bits of `secrets` entropy,
    not a human password, so there is nothing to brute-force and a per-request KDF
    would tax every machine call for no gain. What matters — that a database dump
    cannot be replayed against the API — holds either way.
    """
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _require_manage(requester: Any) -> dict:
    return authorize(requester, Permission.MANAGE_INTEGRATIONS)


def _clean_scopes(scopes) -> tuple[list, Optional[str]]:
    """Normalize a requested scope list; returns (scopes, error_message)."""
    cleaned: list = []
    for scope in scopes or []:
        code = str(scope).strip()
        if code not in TokenScope.values:
            return [], f"Unknown scope '{code}'."
        if code not in cleaned:
            cleaned.append(code)
    if not cleaned:
        return [], "A token needs at least one scope."
    return cleaned, None


def require_scope(scopes, scope: str) -> Optional[dict]:
    """`None` when the caller carries `scope`, otherwise the denial to return.

    Session (JWT) callers reach these services with `scopes=None`, meaning "not
    scope-limited" — the web has no business on the machine surface, but a service
    must stay callable from a test or a management command without inventing a fake
    token. `[]` (a token carrying no scopes) is still a denial.
    """
    if scopes is None:
        return None
    if scope in scopes:
        return None
    return {"success": False, "message": f"This token does not carry the '{scope}' scope.", "error_code": "FORBIDDEN"}


def _gate(requester: Any, scopes, scope: str) -> Optional[dict]:
    """Scope check, then the principal's own permission gate. Returns a denial or None."""
    denial = require_scope(scopes, scope)
    if denial:
        return denial
    first: dict = {"success": False, "message": "You do not have permission to perform this action.", "error_code": "FORBIDDEN"}
    for i, permission in enumerate(SCOPE_PERMISSIONS[scope]):
        result = authorize(requester, permission)
        if result["success"]:
            return None
        if i == 0:
            first = result
    return first


def _page(items: list, cursor: Optional[str]) -> dict:
    """The standard cursored page envelope for the public surface.

    `next_cursor` is minted from the last item's `(updated_at, id)` — the same total
    order the sync streams use — so a consumer that stores it and resumes gets
    neither gaps nor duplicates (phase 24 acceptance). An empty page returns the
    cursor it was given, so a quiet stream never rewinds.
    """
    next_cursor = cursor
    if items:
        last = items[-1]
        next_cursor = encode_cursor(last.get("updated_at"), last.get("id", ""))
    return {"items": items, "count": len(items), "next_cursor": next_cursor}


# --------------------------------------------------------------------------- #
# Tokens
# --------------------------------------------------------------------------- #
class TokenService:
    """Scoped machine credentials (SAD §4.2). Admin surface — `manage_integrations`."""

    @staticmethod
    def _serialize(token: IntegrationToken) -> dict:
        return {
            "id": str(token.id),
            "name": token.name,
            "description": token.description,
            "prefix": token.prefix,
            "principal": str(token.principal_id),
            "principal_email": token.principal.email,
            "scopes": token.scopes or [],
            "scope_labels": token.scope_labels,
            "active": token.active,
            "last_used_at": token.last_used_at.isoformat() if token.last_used_at else None,
            "revoked_at": token.revoked_at.isoformat() if token.revoked_at else None,
            "rotated_from": str(token.rotated_from_id) if token.rotated_from_id else None,
            "created_at": token.created_at.isoformat(),
        }

    @staticmethod
    def list_tokens(requester: Any, filters: Optional[dict] = None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        from common.search import matches

        tokens = [TokenService._serialize(t) for t in IntegrationToken.objects.select_related("principal").all()]
        search = (filters or {}).get("search")
        if search:
            tokens = [t for t in tokens if matches(search, *(v for v in t.values() if isinstance(v, str)))]
        return {"success": True, "message": "Integration tokens.", "data": tokens}

    @staticmethod
    def issue(requester: Any, data: dict, ip=None) -> dict:
        """Mint a token for a principal. The plaintext secret is in this response and
        nowhere else — no endpoint can read it back."""
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        scopes, error = _clean_scopes(data.get("scopes"))
        if error:
            return {"success": False, "message": error, "error_code": "VALIDATION_ERROR"}

        principal = TokenService._resolve_principal(requester, data.get("principal"))
        if principal is None:
            return {"success": False, "message": "Principal user not found or inactive.", "error_code": "NOT_FOUND"}
        # A token can never exceed its principal, so refuse at issue time rather than
        # minting a credential that silently 403s on every call.
        missing = [s for s in scopes if not any(authorize(principal, p)["success"] for p in SCOPE_PERMISSIONS[s])]
        if missing:
            return {
                "success": False,
                "message": f"{principal.email} does not hold the permissions behind {', '.join(missing)}. Grant the role first, or issue a narrower token.",
                "error_code": "VALIDATION_ERROR",
            }

        return TokenService._mint(
            requester,
            principal=principal,
            name=(data.get("name") or "").strip() or "Integration token",
            description=(data.get("description") or "").strip(),
            scopes=scopes,
            ip=ip,
        )

    @staticmethod
    def _resolve_principal(requester: Any, principal_id):
        """The user the token speaks for; defaults to the issuing admin."""
        from django.contrib.auth import get_user_model

        if not principal_id:
            return requester if getattr(requester, "pk", None) else None
        return get_user_model().objects.filter(id=principal_id, is_active=True).first()

    @staticmethod
    def _mint(requester: Any, *, principal, name: str, description: str, scopes: list, ip=None, rotated_from=None) -> dict:
        prefix = secrets.token_hex(6)
        secret = secrets.token_urlsafe(32)
        plaintext = f"{TOKEN_PREFIX}_{prefix}_{secret}"
        token = IntegrationToken.objects.create(
            name=name,
            description=description,
            principal=principal,
            prefix=prefix,
            token_hash=_hash_secret(secret),
            scopes=scopes,
            rotated_from=rotated_from,
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        AuditService.record(
            actor=requester,
            verb=AuditVerb.CREATE,
            entity_type=_ENTITY_TOKEN,
            entity_id=token.id,
            metadata={"name": name, "scopes": scopes, "principal": str(principal.pk), "rotated_from": str(rotated_from.id) if rotated_from else None},
            ip=ip,
        )
        data = TokenService._serialize(token)
        # Shown once. Say so in the payload as well as in the UI — the operator who
        # scripts against this API never sees the UI.
        data["token"] = plaintext
        data["token_notice"] = "Copy this token now — it is stored hashed and cannot be shown again."
        return {"success": True, "message": "Integration token issued.", "http_status": 201, "data": data}

    @staticmethod
    def rotate(requester: Any, token_id, ip=None) -> dict:
        """Issue a replacement with the same principal + scopes and revoke the old
        one, keeping the chain (`rotated_from`) so the audit trail survives."""
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        old = IntegrationToken.objects.select_related("principal").filter(id=token_id).first()
        if not old:
            return {"success": False, "message": "Integration token not found.", "error_code": "NOT_FOUND"}
        if not old.principal.is_active:
            return {"success": False, "message": "The token's principal is inactive; re-issue against an active user.", "error_code": "VALIDATION_ERROR"}
        with transaction.atomic():
            result = TokenService._mint(requester, principal=old.principal, name=old.name, description=old.description, scopes=old.scopes or [], ip=ip, rotated_from=old)
            TokenService._deactivate(requester, old, reason="rotated", ip=ip)
        result["message"] = "Integration token rotated. The previous secret no longer works."
        return result

    @staticmethod
    def revoke(requester: Any, token_id, ip=None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        token = IntegrationToken.objects.select_related("principal").filter(id=token_id).first()
        if not token:
            return {"success": False, "message": "Integration token not found.", "error_code": "NOT_FOUND"}
        TokenService._deactivate(requester, token, reason="revoked", ip=ip)
        return {"success": True, "message": "Integration token revoked.", "data": TokenService._serialize(token)}

    @staticmethod
    def _deactivate(requester: Any, token: IntegrationToken, *, reason: str, ip=None) -> None:
        token.active = False
        token.revoked_at = timezone.now()
        token.save(update_fields=["active", "revoked_at", "updated_at"])
        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type=_ENTITY_TOKEN, entity_id=token.id, metadata={"action": reason, "name": token.name}, ip=ip)

    # -- authentication seam ------------------------------------------------ #
    @staticmethod
    def resolve(presented: str, *, path: str = "", method: str = "", ip=None) -> Optional[IntegrationToken]:
        """Look a presented secret up and stamp its use, or return None.

        Called by the DRF authentication class — the one place the raw credential
        exists. Every successful resolution writes an audit event (phase 24: "token
        use audited"), a deliberate exception to the "reads are not audited" rule:
        machine traffic is low-volume, unattended, and this log is the only record of
        what a partner system pulled and when.
        """
        raw = (presented or "").strip()
        # maxsplit=2: the prefix is hex, but a url-safe secret legitimately contains
        # `_`, so only the first two separators are structural.
        parts = raw.split("_", 2)
        if len(parts) != 3 or parts[0] != TOKEN_PREFIX:
            return None
        _, prefix, secret = parts
        token = IntegrationToken.objects.select_related("principal").filter(prefix=prefix, active=True).first()
        if not token or not hmac.compare_digest(token.token_hash, _hash_secret(secret)):
            return None
        # Offboarding a person disables every machine that spoke for them.
        if not token.principal.is_active:
            return None
        now = timezone.now()
        IntegrationToken.objects.filter(pk=token.pk).update(last_used_at=now)
        token.last_used_at = now
        AuditService.record(
            actor=token.principal,
            verb=AuditVerb.VIEW,
            entity_type=_ENTITY_TOKEN,
            entity_id=token.id,
            metadata={"prefix": token.prefix, "name": token.name, "scopes": token.scopes or [], "path": path, "method": method},
            ip=ip,
        )
        return token


# --------------------------------------------------------------------------- #
# Public read surface — /api/v1/public/*
# --------------------------------------------------------------------------- #
class PublicReadService:
    """The Fetch Connector's diet (SAD §6.6).

    Nothing here filters by review state itself. Each method delegates to the module
    that owns the records, through a service method whose *name* promises approved
    data and whose implementation writes that filter next to the state machine it
    belongs to. Unapproved data is therefore absent by construction rather than by a
    filter somebody has to remember to repeat here (§7.5).
    """

    @staticmethod
    def submissions(requester: Any, scopes, filters: Optional[dict] = None) -> dict:
        denial = _gate(requester, scopes, TokenScope.SUBMISSIONS_READ)
        if denial:
            return denial
        from workflow.services import WorkflowService

        filters = filters or {}
        cursor = filters.get("cursor")
        since_ts, since_id = decode_cursor(cursor)
        result = WorkflowService.approved_delta(
            requester,
            since_ts=since_ts,
            since_id=since_id,
            limit=int(filters.get("limit") or 200),
            tool_code=str(filters.get("tool_code") or ""),
            project=filters.get("project"),
        )
        if not result["success"]:
            return result
        return {"success": True, "message": "Approved submissions.", "data": _page(result["data"], cursor)}

    @staticmethod
    def report_facts(requester: Any, scopes, filters: Optional[dict] = None) -> dict:
        denial = _gate(requester, scopes, TokenScope.FACTS_READ)
        if denial:
            return denial
        from reporting.services import ReportService

        filters = filters or {}
        cursor = filters.get("cursor")
        since_ts, since_id = decode_cursor(cursor)
        result = ReportService.approved_facts_delta(
            requester,
            since_ts=since_ts,
            since_id=since_id,
            limit=int(filters.get("limit") or 100),
            template=str(filters.get("template") or ""),
            project=filters.get("project"),
        )
        if not result["success"]:
            return result
        return {"success": True, "message": "Approved report facts.", "data": _page(result["data"], cursor)}

    @staticmethod
    def campaign_aggregates(requester: Any, scopes, filters: Optional[dict] = None) -> dict:
        """Approved tally aggregates, period-normalized and org-unit-coded.

        Not cursored, on purpose: an aggregate is a *recomputation* over a window,
        not an append-only stream — a late-approved tally changes a period total a
        cursor would already have walked past. The consumer refetches the window it
        cares about, which is also how a DHIS2 `dataValueSets` import behaves (upsert
        by element + period + org unit).
        """
        denial = _gate(requester, scopes, TokenScope.AGGREGATES_READ)
        if denial:
            return denial
        from monitoring.services import CampaignAggregateService

        filters = filters or {}
        result = CampaignAggregateService.approved_aggregates(
            requester,
            project_id=filters.get("project"),
            period_type=str(filters.get("period_type") or PeriodType.DAILY),
            date_from=filters.get("date_from"),
            date_to=filters.get("date_to"),
        )
        if not result["success"]:
            return result
        return {"success": True, "message": "Approved campaign aggregates.", "data": {"items": result["data"], "count": len(result["data"])}}

    @staticmethod
    def indicator_aggregates(requester: Any, scopes, filters: Optional[dict] = None) -> dict:
        """The CoMM-R indicator snapshot for a monthly range — the same document the
        daily `indicators.snapshot` webhook carries, cut to the principal's scope.

        Not cursored, for the reason `campaign_aggregates` gives: a late approval
        changes a past month, so the consumer refetches the months it cares about.
        """
        denial = _gate(requester, scopes, TokenScope.AGGREGATES_READ)
        if denial:
            return denial
        from reporting.services import IndicatorService

        filters = dict(filters or {})
        period_from, period_to = filters.pop("period_from", None), filters.pop("period_to", None)
        return IndicatorService.approved_snapshot(requester, period_from=period_from, period_to=period_to, filters=filters)

    @staticmethod
    def indicator_metadata(requester: Any, scopes) -> dict:
        """The middleware's setup and reference read (phase 60): what every indicator
        is, every category code it can carry, the org-unit codes and the projects —
        so the DHIS2 mapping can be built before the first value arrives. Same scope
        as the snapshot it describes."""
        denial = _gate(requester, scopes, TokenScope.AGGREGATES_READ)
        if denial:
            return denial
        from reporting.services import IndicatorService

        return IndicatorService.metadata(requester)


# --------------------------------------------------------------------------- #
# Form-definition replication (SAD §5.4 — the one-way invariant's single exception)
# --------------------------------------------------------------------------- #
class FormReplicationService:
    """Receive a form definition from the middleware and publish it as a new version.

    Two properties make this safe to expose, and both are structural rather than
    procedural:

      * it calls `FormsEngineService.create_draft` + `publish` and nothing else, so
        the versioning rules (immutable published schemas, the render-contract gate)
        live in exactly one place — this path cannot shortcut around them;
      * `FormsEngineService` has no reach into submissions, facts, tallies or
        payments, so the replication path is *incapable* of carrying reporting values
        back into the platform (I-ADR-002). Making it bidirectional would take a new
        service call and a new ADR — the intended friction.
    """

    @staticmethod
    def receive(requester: Any, scopes, data: dict, ip=None) -> dict:
        denial = _gate(requester, scopes, TokenScope.FORMS_REPLICATE)
        if denial:
            return denial
        from forms_engine.services import FormsEngineService

        code = (data.get("code") or "").strip()
        document = data.get("document")
        if not code:
            return {"success": False, "message": "A form definition needs a `code`.", "error_code": "VALIDATION_ERROR"}
        if not isinstance(document, dict) or not document:
            return {"success": False, "message": "A form definition needs a JSON-Schema `document` object.", "error_code": "VALIDATION_ERROR"}

        with transaction.atomic():
            draft = FormsEngineService.create_draft(requester, code=code, document=document, title=(data.get("title") or "").strip(), ip=ip)
            if not draft["success"]:
                return draft
            published = FormsEngineService.publish(requester, draft["data"]["id"], ip=ip)
            if not published["success"]:
                # Otherwise the rejected draft lingers as an unpublishable version
                # number and the next replication of the same code skips a version.
                transaction.set_rollback(True)
                return {
                    "success": False,
                    "message": f"Replicated definition rejected: {published['message']}",
                    "error_code": published.get("error_code", "VALIDATION_ERROR"),
                    "data": published.get("data"),
                }
        AuditService.record(
            actor=requester,
            verb=AuditVerb.CREATE,
            entity_type="forms_engine.FormSchema",
            entity_id=published["data"]["id"],
            metadata={"source": "integration.replication", "code": code, "version": published["data"]["version"]},
            ip=ip,
        )
        return {
            "success": True,
            "message": f"Form definition {code} published as version {published['data']['version']}.",
            "http_status": 201,
            "data": {"id": published["data"]["id"], "code": code, "version": published["data"]["version"], "published_at": published["data"]["published_at"]},
        }


# --------------------------------------------------------------------------- #
# Outbound webhooks
# --------------------------------------------------------------------------- #
class WebhookService:
    """Registered endpoints, HMAC-signed deliveries, and a visible delivery log."""

    @staticmethod
    def _serialize(webhook: Webhook) -> dict:
        # The signing secret is never echoed; a consumer that lost it rotates.
        return {
            "id": str(webhook.id),
            "name": webhook.name,
            "url": webhook.url,
            "events": webhook.events or [],
            "event_labels": webhook.event_labels,
            "active": webhook.active,
            "last_delivery_at": webhook.last_delivery_at.isoformat() if webhook.last_delivery_at else None,
            "last_delivery_status": webhook.last_delivery_status,
            "created_at": webhook.created_at.isoformat(),
        }

    @staticmethod
    def _serialize_delivery(delivery: WebhookDelivery) -> dict:
        return {
            "id": str(delivery.id),
            "webhook": str(delivery.webhook_id),
            "webhook_name": delivery.webhook.name,
            "event": delivery.event,
            "entity_id": delivery.entity_id,
            "status": delivery.status,
            "attempts": delivery.attempts,
            "response_status": delivery.response_status,
            "response_body": delivery.response_body,
            "payload_hash": delivery.payload_hash,
            "last_attempt_at": delivery.last_attempt_at.isoformat() if delivery.last_attempt_at else None,
            "next_attempt_at": delivery.next_attempt_at.isoformat() if delivery.next_attempt_at else None,
            "delivered_at": delivery.delivered_at.isoformat() if delivery.delivered_at else None,
            "created_at": delivery.created_at.isoformat(),
        }

    @staticmethod
    def catalogue(requester: Any) -> dict:
        """The event registry + scope catalogue the settings UI renders from."""
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        return {
            "success": True,
            "message": "Integration catalogue.",
            "data": {
                "events": [{"code": code, "label": label} for code, label in WebhookEvent.choices],
                "scopes": [{"code": code, "label": label} for code, label in TokenScope.choices],
            },
        }

    @staticmethod
    def list_webhooks(requester: Any, filters: Optional[dict] = None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        from common.search import search_q

        qs = Webhook.objects.all()
        if (filters or {}).get("search"):
            qs = qs.filter(search_q(filters["search"], ["name", "url"]))
        return {"success": True, "message": "Webhooks.", "data": [WebhookService._serialize(w) for w in qs]}

    @staticmethod
    def create(requester: Any, data: dict, ip=None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        subscriptions, error = WebhookService._clean_events(data.get("events"))
        if error:
            return {"success": False, "message": error, "error_code": "VALIDATION_ERROR"}
        url = (data.get("url") or "").strip()
        if not url:
            return {"success": False, "message": "A webhook needs a URL.", "error_code": "VALIDATION_ERROR"}
        # A caller-chosen secret is a service-only affordance (the serializer has no
        # such field): `MiddlewareBootstrapService` pre-shares one with the bundled
        # middleware container through the environment.
        secret = data.get("secret") or secrets.token_urlsafe(32)
        if not 32 <= len(secret) <= 64:
            return {"success": False, "message": "A signing secret must be 32–64 characters.", "error_code": "VALIDATION_ERROR"}
        webhook = Webhook.objects.create(
            name=(data.get("name") or "").strip() or url,
            url=url,
            secret=secret,
            events=subscriptions,
            active=bool(data.get("active", True)),
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        AuditService.record(actor=requester, verb=AuditVerb.CREATE, entity_type=_ENTITY_WEBHOOK, entity_id=webhook.id, metadata={"url": url, "events": subscriptions}, ip=ip)
        return {"success": True, "message": "Webhook registered.", "http_status": 201, "data": WebhookService._with_secret(webhook, secret)}

    @staticmethod
    def _with_secret(webhook: Webhook, secret: str) -> dict:
        payload = WebhookService._serialize(webhook)
        payload["secret"] = secret
        payload["secret_notice"] = "Copy this signing secret now — it is not shown again."
        return payload

    @staticmethod
    def update(requester: Any, webhook_id, data: dict, ip=None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        webhook = Webhook.objects.filter(id=webhook_id).first()
        if not webhook:
            return {"success": False, "message": "Webhook not found.", "error_code": "NOT_FOUND"}
        fields: list = []
        if "events" in data:
            subscriptions, error = WebhookService._clean_events(data.get("events"))
            if error:
                return {"success": False, "message": error, "error_code": "VALIDATION_ERROR"}
            webhook.events = subscriptions
            fields.append("events")
        for field in ("name", "url"):
            if data.get(field):
                setattr(webhook, field, str(data[field]).strip())
                fields.append(field)
        if "active" in data:
            webhook.active = bool(data["active"])
            fields.append("active")
        if fields:
            webhook.save(update_fields=[*fields, "updated_at"])
            AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type=_ENTITY_WEBHOOK, entity_id=webhook.id, metadata={"fields": fields}, ip=ip)
        return {"success": True, "message": "Webhook updated.", "data": WebhookService._serialize(webhook)}

    @staticmethod
    def rotate_secret(requester: Any, webhook_id, ip=None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        webhook = Webhook.objects.filter(id=webhook_id).first()
        if not webhook:
            return {"success": False, "message": "Webhook not found.", "error_code": "NOT_FOUND"}
        secret = secrets.token_urlsafe(32)
        webhook.secret = secret
        webhook.save(update_fields=["secret", "updated_at"])
        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type=_ENTITY_WEBHOOK, entity_id=webhook.id, metadata={"action": "rotate_secret"}, ip=ip)
        return {"success": True, "message": "Signing secret rotated. Deliveries are signed with the new secret from now on.", "data": WebhookService._with_secret(webhook, secret)}

    @staticmethod
    def delete(requester: Any, webhook_id, ip=None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        webhook = Webhook.objects.filter(id=webhook_id).first()
        if not webhook:
            return {"success": False, "message": "Webhook not found.", "error_code": "NOT_FOUND"}
        AuditService.record(actor=requester, verb=AuditVerb.DELETE, entity_type=_ENTITY_WEBHOOK, entity_id=webhook.id, metadata={"url": webhook.url}, ip=ip)
        webhook.delete()
        return {"success": True, "message": "Webhook deleted.", "data": None}

    @staticmethod
    def list_deliveries(requester: Any, filters: Optional[dict] = None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        filters = filters or {}
        qs = WebhookDelivery.objects.select_related("webhook")
        if filters.get("webhook"):
            qs = qs.filter(webhook_id=filters["webhook"])
        if filters.get("status"):
            qs = qs.filter(status=filters["status"])
        if filters.get("event"):
            qs = qs.filter(event=filters["event"])
        limit = max(1, min(int(filters.get("limit") or 100), 500))
        return {"success": True, "message": "Webhook deliveries.", "data": [WebhookService._serialize_delivery(d) for d in qs[:limit]]}

    @staticmethod
    def _clean_events(subscriptions) -> tuple[list, Optional[str]]:
        cleaned: list = []
        for event in subscriptions or []:
            code = str(event).strip()
            if code not in WebhookEvent.values:
                return [], f"Unknown event '{code}'."
            if code not in cleaned:
                cleaned.append(code)
        if not cleaned:
            return [], "A webhook needs at least one event subscription."
        return cleaned, None

    # -- signing + dispatch ------------------------------------------------- #
    @staticmethod
    def sign(secret: str, body: bytes, timestamp: str) -> str:
        """`HMAC-SHA256(secret, "<timestamp>.<body>")`, hex.

        The timestamp is inside the signed material so a captured delivery cannot be
        replayed at the consumer with a fresh header; consumers should reject
        deliveries whose `X-CoMMR-Timestamp` is far from their own clock.
        """
        return hmac.new(secret.encode("utf-8"), timestamp.encode("utf-8") + b"." + body, hashlib.sha256).hexdigest()

    @staticmethod
    def dispatch(event: str, payload: dict, webhook_ids=None) -> list:
        """Queue one delivery per active webhook subscribed to `event`.

        Called from the `common.events` subscriber, i.e. inside the approving
        service's transaction. Nothing here does I/O: rows are written and the HTTP
        call handed to Celery `on_commit`, so a slow or dead endpoint cannot delay —
        let alone roll back — an approval. `webhook_ids` narrows the fan-out (an
        operator's "send now" to one endpoint).
        """
        qs = Webhook.objects.filter(active=True, events__contains=[event])
        if webhook_ids is not None:
            qs = qs.filter(id__in=list(webhook_ids))
        webhooks = list(qs)
        if not webhooks:
            return []
        body = {"event": event, "occurred_at": timezone.now().isoformat(), "data": payload}
        raw = json.dumps(body, sort_keys=True, default=str).encode("utf-8")
        deliveries = [
            WebhookDelivery.objects.create(
                webhook=webhook,
                event=event,
                entity_id=str(payload.get("submission") or payload.get("report") or payload.get("tally") or payload.get("snapshot_id") or "")[:64],
                payload=body,
                payload_hash=hashlib.sha256(raw).hexdigest(),
                next_attempt_at=timezone.now(),
            )
            for webhook in webhooks
        ]
        WebhookService._enqueue([d.id for d in deliveries])
        return [str(d.id) for d in deliveries]

    @staticmethod
    def _enqueue(delivery_ids: list, countdown: int = 0) -> None:
        """Hand delivery to the worker once the current transaction commits.

        Eager Celery (tests) runs it inline — still after commit, so the task always
        finds the rows it was told about.
        """
        from .tasks import deliver_webhook

        def _send():
            for delivery_id in delivery_ids:
                deliver_webhook.apply_async(args=[str(delivery_id)], countdown=countdown)

        transaction.on_commit(_send)

    @staticmethod
    def deliver(delivery_id) -> dict:
        """POST one delivery, recording the attempt; reschedule with backoff on failure."""
        delivery = WebhookDelivery.objects.select_related("webhook").filter(id=delivery_id).first()
        if not delivery:
            return {"success": False, "message": "Delivery not found.", "error_code": "NOT_FOUND"}
        if delivery.status == DeliveryStatus.DELIVERED:
            return {"success": True, "message": "Already delivered.", "data": WebhookService._serialize_delivery(delivery)}

        webhook = delivery.webhook
        now = timezone.now()
        timestamp = str(int(now.timestamp()))
        raw = json.dumps(delivery.payload, sort_keys=True, default=str).encode("utf-8")
        request = urllib.request.Request(
            webhook.url,
            data=raw,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "smart-commr-webhook/1",
                "X-CoMMR-Event": delivery.event,
                "X-CoMMR-Delivery": str(delivery.id),
                "X-CoMMR-Timestamp": timestamp,
                "X-CoMMR-Signature": f"sha256={WebhookService.sign(webhook.secret, raw, timestamp)}",
            },
            method="POST",
        )

        delivery.attempts += 1
        delivery.last_attempt_at = now
        status_code, body, error = None, "", ""
        try:
            with urllib.request.urlopen(request, timeout=DELIVERY_TIMEOUT_SECONDS) as response:  # noqa: S310 — operator-registered URL
                status_code = response.status
                body = response.read(500).decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            status_code = exc.code
            body = exc.read(500).decode("utf-8", "replace") if hasattr(exc, "read") else ""
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            error = str(exc)[:500]

        succeeded = status_code is not None and 200 <= status_code < 300
        delivery.response_status = status_code
        delivery.response_body = (body or error)[:500]
        if succeeded:
            delivery.status = DeliveryStatus.DELIVERED
            delivery.delivered_at = now
            delivery.next_attempt_at = None
        elif delivery.attempts >= MAX_DELIVERY_ATTEMPTS:
            delivery.status = DeliveryStatus.FAILED
            delivery.next_attempt_at = None
            logger.warning("webhook delivery %s failed permanently after %s attempts (%s)", delivery.id, delivery.attempts, delivery.response_body)
        else:
            delivery.next_attempt_at = now + timedelta(seconds=RETRY_BACKOFF_SECONDS[delivery.attempts - 1])
        delivery.save(update_fields=["attempts", "last_attempt_at", "response_status", "response_body", "status", "delivered_at", "next_attempt_at", "updated_at"])
        Webhook.objects.filter(pk=webhook.pk).update(last_delivery_at=now, last_delivery_status=delivery.status)
        AuditService.record(
            verb=AuditVerb.UPDATE,
            entity_type=_ENTITY_DELIVERY,
            entity_id=delivery.id,
            metadata={"event": delivery.event, "status": delivery.status, "attempts": delivery.attempts, "response_status": status_code, "url": webhook.url},
        )
        if delivery.status == DeliveryStatus.PENDING:
            WebhookService._enqueue([delivery.id], countdown=RETRY_BACKOFF_SECONDS[delivery.attempts - 1])
        return {"success": succeeded, "message": "Webhook delivered." if succeeded else "Webhook delivery failed.", "data": WebhookService._serialize_delivery(delivery)}

    @staticmethod
    def retry(requester: Any, delivery_id, ip=None) -> dict:
        """Operator-triggered re-send of a failed delivery — the platform-side
        equivalent of the middleware dashboard's reconciliation re-queue."""
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        delivery = WebhookDelivery.objects.select_related("webhook").filter(id=delivery_id).first()
        if not delivery:
            return {"success": False, "message": "Delivery not found.", "error_code": "NOT_FOUND"}
        if delivery.status == DeliveryStatus.DELIVERED:
            return {"success": False, "message": "That delivery already succeeded.", "error_code": "VALIDATION_ERROR"}
        delivery.status = DeliveryStatus.PENDING
        delivery.attempts = 0
        delivery.next_attempt_at = timezone.now()
        delivery.save(update_fields=["status", "attempts", "next_attempt_at", "updated_at"])
        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type=_ENTITY_DELIVERY, entity_id=delivery.id, metadata={"action": "retry"}, ip=ip)
        WebhookService._enqueue([delivery.id])
        return {"success": True, "message": "Delivery re-queued.", "data": WebhookService._serialize_delivery(delivery)}


# --------------------------------------------------------------------------- #
# CoMM-R indicator push (phase 58)
# --------------------------------------------------------------------------- #
_ENTITY_SNAPSHOT = "integration.IndicatorSnapshot"
#: Where the payload format and the middleware hand-off are documented (repo path).
INDICATOR_PUSH_DOC = "docs/dhis2-indicator-push.md"


class IndicatorPushService:
    """Deliver the CoMM-R indicator snapshot to the DHIS2 middleware.

    No new transport: the snapshot rides the webhook machinery as the
    `indicators.snapshot` event — HMAC-signed, logged per delivery, retried with
    backoff, re-queueable from the Deliveries tab. What is new is only *when* it is
    sent: daily from Celery beat (`push_indicator_snapshot`, at `INDICATOR_PUSH_HOUR`),
    or when an operator presses "Push indicators now".

    Each push re-sends the current and the previous month. A late approval still
    lands in the month its work happened, and DHIS2's `dataValueSets` import is an
    upsert, so re-sending is harmless. The snapshot is computed once per push however
    many endpoints subscribe, and not at all when none do.
    """

    EVENT = WebhookEvent.INDICATORS_SNAPSHOT

    @staticmethod
    def _subscribers(webhook_ids=None):
        qs = Webhook.objects.filter(active=True, events__contains=[IndicatorPushService.EVENT])
        if webhook_ids is not None:
            qs = qs.filter(id__in=list(webhook_ids))
        return qs

    @staticmethod
    def _push(*, actor=None, trigger: str, webhook_ids=None, ip=None) -> dict:
        from reporting.services import IndicatorService

        if not IndicatorPushService._subscribers(webhook_ids).exists():
            return {"success": True, "message": "No active webhook subscribes to indicators.snapshot — nothing sent.", "data": {"snapshot_id": None, "count": 0, "deliveries": []}}
        snapshot = IndicatorService.snapshot(IndicatorService.recent_periods())
        with transaction.atomic():
            deliveries = WebhookService.dispatch(IndicatorPushService.EVENT, snapshot, webhook_ids=webhook_ids)
        AuditService.record(
            actor=actor,
            verb=AuditVerb.EXPORT,
            entity_type=_ENTITY_SNAPSHOT,
            entity_id=snapshot["snapshot_id"],
            metadata={"trigger": trigger, "periods": snapshot["periods"], "values": snapshot["count"], "deliveries": deliveries, "catalogue_version": snapshot["catalogue_version"]},
            ip=ip,
        )
        logger.info("indicator snapshot %s (%s values, %s) queued to %s webhook(s)", snapshot["snapshot_id"], snapshot["count"], trigger, len(deliveries))
        return {
            "success": True,
            "message": f"Indicator snapshot queued to {len(deliveries)} webhook(s).",
            "data": {"snapshot_id": snapshot["snapshot_id"], "periods": snapshot["periods"], "count": snapshot["count"], "deliveries": deliveries},
        }

    @staticmethod
    def run_scheduled() -> dict:
        """The daily beat job — a system push over every community."""
        return IndicatorPushService._push(trigger="schedule")

    @staticmethod
    def push_now(requester: Any, ip=None) -> dict:
        """An operator's on-demand push to every subscribed webhook."""
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        return IndicatorPushService._push(actor=requester, trigger="manual", ip=ip)

    @staticmethod
    def send_now(requester: Any, webhook_id, ip=None) -> dict:
        """Push to one webhook — for testing a middleware's mapping end to end."""
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        webhook = Webhook.objects.filter(id=webhook_id).first()
        if not webhook:
            return {"success": False, "message": "Webhook not found.", "error_code": "NOT_FOUND"}
        if not webhook.active or IndicatorPushService.EVENT not in (webhook.events or []):
            return {"success": False, "message": "This webhook is inactive or does not subscribe to indicators.snapshot.", "error_code": "VALIDATION_ERROR"}
        return IndicatorPushService._push(actor=requester, trigger="manual", webhook_ids=[webhook.id], ip=ip)

    @staticmethod
    def next_run(now=None):
        """When beat next fires the daily push, in the server's time zone."""
        from django.conf import settings

        now = timezone.localtime(now or timezone.now())
        run = now.replace(hour=settings.INDICATOR_PUSH_HOUR, minute=0, second=0, microsecond=0)
        return run if run > now else run + timedelta(days=1)

    @staticmethod
    def overview(requester: Any) -> dict:
        """What the Indicators tab renders: the catalogue, the subscribers, the last
        push and the next one."""
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        from reporting.services import IndicatorService

        last = WebhookDelivery.objects.select_related("webhook").filter(event=IndicatorPushService.EVENT).first()
        return {
            "success": True,
            "message": "CoMM-R indicator push.",
            "data": {
                "event": IndicatorPushService.EVENT,
                "subscribers": [{"id": str(w.id), "name": w.name, "url": w.url} for w in IndicatorPushService._subscribers()],
                "periods": IndicatorService.recent_periods(),
                "next_run_at": IndicatorPushService.next_run().isoformat(),
                "last_delivery": WebhookService._serialize_delivery(last) if last else None,
                "catalogue": IndicatorService.catalogue(),
                "documentation": INDICATOR_PUSH_DOC,
            },
        }


# --------------------------------------------------------------------------- #
# Bundled middleware wiring (phase 58)
# --------------------------------------------------------------------------- #
MIDDLEWARE_NAME = "DHIS2 middleware"
#: What the bundled middleware is subscribed to and may read.
MIDDLEWARE_EVENTS = [WebhookEvent.INDICATORS_SNAPSHOT, WebhookEvent.SUBMISSION_APPROVED]
MIDDLEWARE_SCOPES = [TokenScope.AGGREGATES_READ, TokenScope.SUBMISSIONS_READ]


class MiddlewareBootstrapService:
    """Connect the bundled DHIS2 middleware container, idempotently.

    Deploy-time convenience over the ordinary admin services — nothing here that the
    Integrations page cannot also do by hand: a webhook (found by URL, so a re-run
    updates rather than duplicates) subscribed to `MIDDLEWARE_EVENTS`, and — only
    when there is no active one yet, or on request — a token with `MIDDLEWARE_SCOPES`.
    A `secret` pre-shared through the environment is set on the webhook, so the
    middleware can verify signatures without a copy-paste step.
    """

    @staticmethod
    def bootstrap(requester: Any, *, url: str, secret: str = "", rotate_token: bool = False) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        url = (url or "").strip()
        if not url:
            return {"success": False, "message": "The middleware webhook URL is required.", "error_code": "VALIDATION_ERROR"}
        if secret and not 32 <= len(secret) <= 64:
            return {"success": False, "message": "A signing secret must be 32–64 characters.", "error_code": "VALIDATION_ERROR"}

        out: dict = {"webhook": None, "webhook_created": False, "secret": None, "token": None}
        with transaction.atomic():
            webhook = Webhook.objects.filter(url=url).first()
            if webhook is None:
                created = WebhookService.create(requester, {"name": MIDDLEWARE_NAME, "url": url, "events": MIDDLEWARE_EVENTS, "secret": secret or None})
                if not created["success"]:
                    return created
                out.update(webhook=created["data"]["id"], webhook_created=True, secret=None if secret else created["data"]["secret"])
            else:
                events = list(dict.fromkeys([*(webhook.events or []), *MIDDLEWARE_EVENTS]))
                updated = WebhookService.update(requester, webhook.id, {"events": events, "active": True})
                if not updated["success"]:
                    return updated
                if secret and webhook.secret != secret:
                    Webhook.objects.filter(pk=webhook.pk).update(secret=secret, updated_at=timezone.now())
                    AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type=_ENTITY_WEBHOOK, entity_id=webhook.id, metadata={"action": "bootstrap_secret"})
                out["webhook"] = str(webhook.id)

            existing = IntegrationToken.objects.filter(name=MIDDLEWARE_NAME, active=True).first()
            if existing and rotate_token:
                rotated = TokenService.rotate(requester, existing.id)
                if not rotated["success"]:
                    return rotated
                out["token"] = rotated["data"]["token"]
            elif not existing:
                issued = TokenService.issue(requester, {"name": MIDDLEWARE_NAME, "description": "Bundled DHIS2 middleware (bootstrap_middleware)", "scopes": MIDDLEWARE_SCOPES})
                if not issued["success"]:
                    return issued
                out["token"] = issued["data"]["token"]
        return {"success": True, "message": "Middleware connected.", "data": out}
