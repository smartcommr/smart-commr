"""
FormsEngine service layer — the module's public interface (W-BE-001).

Owns the versioned schema registry (P-ADR-004) and server-side payload
validation. `validate` is the public API other modules (workflow, syncapi) call
to check a submission payload against the exact schema version it was captured
against. Publication is gated by `manage_forms` (form publication is a
Programme Manager capability, SRD §1.4).
"""

import logging
from typing import Optional

from django.utils import timezone

from audit.services import AuditService, AuditVerb
from identity.enums import Permission
from identity.services import authorize

from .models import FormSchema

logger = logging.getLogger(__name__)


def _serialize(schema: FormSchema) -> dict:
    return {
        "id": str(schema.id),
        "code": schema.code,
        "version": schema.version,
        "title": schema.title,
        "category": schema.category,
        "document": schema.document,
        "published": schema.is_published,
        "published_at": schema.published_at.isoformat() if schema.published_at else None,
    }


def _property_description(document: dict, absolute_path) -> str:
    """The `description` of the property a validation error landed on, if it has one.

    Walks the document alongside the error's path so nested and repeatable-group
    fields resolve too; array indices step through `items`. Returns "" when the
    property says nothing about itself, which is the common case.
    """
    node = document
    for part in absolute_path:
        if isinstance(part, int):
            node = (node or {}).get("items") or {}
        else:
            node = ((node or {}).get("properties") or {}).get(part) or {}
        if not node:
            return ""
    description = node.get("description") if isinstance(node, dict) else None
    return description if isinstance(description, str) else ""


#: The batch snapshot moved down to `refdata.services.option_snapshot` in phase 31.
#:
#: It lived here, with no caller, from the day it was written: the batch that needed it
#: is in `syncapi`, and the tracker rows and plan grids that also validate against a
#: vocabulary cannot import forms_engine. `option_item_codes` consults it directly now,
#: so this module gets the batching by doing nothing.


def _bound_option_errors(document: dict, payload: dict) -> list:
    """Check every option-list-bound value against the live option list (W-SYS-013).

    Replaces the JSON-Schema `enum` those properties used to pin, which is what made
    an admin's addition unusable and a retirement ineffective.

    **Fails closed on a list that exists, open on one that does not.** A list holding
    codes and not this one is a genuine refusal. A list absent from the database
    entirely means the instance has no vocabularies seeded at all — a state no
    deployment is in, since `seed_option_lists` is a deploy step, but one plenty of
    tests are in legitimately while asserting something else. `_render_check` already
    made that call for the same reason, so this follows it rather than inventing a
    second policy.

    What makes failing open safe is the other end: `validate_render` refuses to
    publish a document naming an unknown list, and `delete_list` refuses to remove one
    a published document binds. A bound list therefore cannot go missing under a live
    document, which is the case that would otherwise slip through.

    One error per field, never per array index. jsonschema's native `items.enum`
    failure addresses `engagement_strategy/2`, and the handset matches server errors
    by whole-field path (`form_session.dart`) — so an index-addressed error rendered
    nothing on screen and did not block Submit, and the worker resubmitted it
    unchanged. Listing the offending codes in the message says more anyway.
    """
    from refdata.services import option_item_codes

    from .bound_options import bound_list_codes, iter_bound

    bound = list(iter_bound(document, payload))
    if not bound:
        return []
    known = option_item_codes(bound_list_codes(document))

    errors = []
    for value in bound:
        allowed = known.get(value.list_code) or set()
        if not allowed:
            continue  # no such list on this instance — see the docstring
        candidates = value.raw if value.multi else [value.raw]
        bad = [str(v) for v in candidates if not isinstance(v, bool) and str(v) not in allowed]
        if not bad:
            continue
        path = "/".join(str(part) for part in value.path_parts)
        listed = ", ".join(f'"{code}"' for code in bad)
        errors.append(
            {
                "path": path,
                # The plain sentence stays in `message`. `_property_description` is
                # deliberately not used here: it replaces the message with the
                # *field's* description, so a rejected code on `rep06.dip_day` would
                # be explained by "DIPDayPlan id from the cached DIP schedule".
                "message": f"{listed} is not an option for this field." if len(bad) == 1 else f"{listed} are not options for this field.",
                "detail": f"option list '{value.list_code}' has no such code",
                # `push_service` branches on `code`, so a device that simply has not
                # pulled reference data yet can be requeued rather than burned.
                "code": "UNKNOWN_OPTION_CODE",
            }
        )
    return errors


def bound_option_list_usage(option_list) -> int:
    """How many published documents bind this option list, by code.

    Registered with `refdata.services.register_reference_checker("OptionList", ...)`
    from `FormsEngineConfig.ready()`. refdata sits *below* forms_engine, so it cannot
    ask this question itself — the checker seam exists for exactly that, and `projects`
    already uses it for geo.

    Why it matters: the codes a bound field accepts now come from the list at
    validation time, so a list that vanishes under a live document would make every
    answer to that field unverifiable. `validate` deliberately fails open on a list
    that is absent entirely (see `_bound_option_errors`), and this is what keeps that
    from being a hole — publication refuses a document naming an unknown list, and
    this refuses removing a list a document names.
    """
    code = getattr(option_list, "code", None)
    if not code:
        return 0
    from .bound_options import bound_list_codes

    return sum(1 for schema in FormSchema.objects.filter(published_at__isnull=False) if code in bound_list_codes(schema.document or {}))


class FormsEngineService:
    @staticmethod
    def list_schemas(requester) -> dict:
        if not getattr(requester, "is_authenticated", False):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        # Latest published version per code (what a device/renderer would cache).
        latest: dict[str, FormSchema] = {}
        for schema in FormSchema.objects.filter(published_at__isnull=False):
            if schema.code not in latest or schema.version > latest[schema.code].version:
                latest[schema.code] = schema
        return {"success": True, "message": "Form schemas retrieved.", "data": [_serialize(s) for s in latest.values()]}

    @staticmethod
    def list_schemas_delta(requester, since_ts=None, since_id: str = "", limit: int = 500) -> dict:
        """Published schemas after the (updated_at, id) cursor — the /sync/schemas stream source.

        Published schemas are immutable (P-ADR-004), so a new version is a new row;
        the device caches by code with the highest version winning. Each item carries
        `updated_at` + `id` so syncapi can mint the next cursor.
        """
        if not getattr(requester, "is_authenticated", False):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        from common.cursors import delta_q

        qs = FormSchema.objects.filter(published_at__isnull=False).filter(delta_q(since_ts, since_id)).order_by("updated_at", "id")[:limit]
        items = []
        for schema in qs:
            data = _serialize(schema)
            data["updated_at"] = schema.updated_at.isoformat() if schema.updated_at else None
            items.append(data)
        return {"success": True, "message": "Form schema deltas retrieved.", "data": items}

    @staticmethod
    def get_schema(requester, code: str, version: Optional[int] = None) -> dict:
        if not getattr(requester, "is_authenticated", False):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        schema = FormsEngineService._resolve(code, version, published_only=True)
        if not schema:
            return {"success": False, "message": "Form schema not found.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "Form schema retrieved.", "data": _serialize(schema)}

    @staticmethod
    def _resolve(code: str, version: Optional[int], *, published_only: bool) -> Optional[FormSchema]:
        qs = FormSchema.objects.filter(code=code)
        if published_only:
            qs = qs.filter(published_at__isnull=False)
        if version is not None:
            return qs.filter(version=version).first()
        return qs.order_by("-version").first()

    @staticmethod
    def _render_check(document: dict) -> dict:
        """Rendering-contract consistency (P-ADR-004). Option-list existence is
        checked against refdata (lower layer) so a published document can never
        reference a list the device cannot resolve."""
        from refdata.services import option_list_codes

        from .rendering import validate_render

        # An empty registry means reference data hasn't been seeded (fresh/dev
        # DB) — skip existence checks rather than failing every option_list ref.
        return validate_render(document or {}, known_option_lists=option_list_codes() or None)

    @staticmethod
    def create_draft(requester, code: str, document: dict, title: str = "", ip=None) -> dict:
        auth = authorize(requester, Permission.MANAGE_FORMS)
        if not auth["success"]:
            return auth
        # Drafting is incremental: a render-less draft is fine, but a render
        # block that is present must already be contract-valid.
        if isinstance(document, dict) and "render" in document:
            check = FormsEngineService._render_check(document)
            if not check["success"]:
                return {"success": False, "message": "Render block violates the rendering contract.", "error_code": "VALIDATION_ERROR", "data": {"errors": check["errors"]}}
        latest = FormSchema.objects.filter(code=code).order_by("-version").first()
        version = (latest.version + 1) if latest else 1
        schema = FormSchema.objects.create(
            code=code,
            version=version,
            title=title,
            document=document,
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        AuditService.record(actor=requester, verb=AuditVerb.CREATE, entity_type="forms_engine.FormSchema", entity_id=schema.id, metadata={"code": code, "version": version}, ip=ip)
        return {"success": True, "message": "Draft schema created.", "http_status": 201, "data": _serialize(schema)}

    @staticmethod
    def publish(requester, schema_id, ip=None) -> dict:
        auth = authorize(requester, Permission.MANAGE_FORMS)
        if not auth["success"]:
            return auth
        schema = FormSchema.objects.filter(id=schema_id).first()
        if not schema:
            return {"success": False, "message": "Form schema not found.", "error_code": "NOT_FOUND"}
        if schema.is_published:
            return {"success": False, "message": "Schema is already published.", "error_code": "VALIDATION_ERROR"}
        # Publication gate (P-ADR-004): a schema cannot go live without a valid
        # rendering contract — devices could not render it.
        check = FormsEngineService._render_check(schema.document)
        if not check["success"]:
            return {"success": False, "message": "Schema cannot be published: render block missing or contract-invalid.", "error_code": "VALIDATION_ERROR", "data": {"errors": check["errors"]}}
        schema.published_at = timezone.now()
        schema.save(update_fields=["published_at", "updated_at"])
        meta = {"action": "publish", "code": schema.code, "version": schema.version}
        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type="forms_engine.FormSchema", entity_id=schema.id, metadata=meta, ip=ip)
        return {"success": True, "message": "Schema published.", "data": _serialize(schema)}

    @staticmethod
    def validate(code: str, version: int, payload: dict) -> dict:
        """
        Validate a payload against a published schema version. Returns
        {"success": bool, "errors": [{"path": "...", "message": "..."}]}.
        Public API — callers (workflow/syncapi) never touch the model.
        """
        schema = FormsEngineService._resolve(code, version, published_only=True)
        if not schema:
            return {"success": False, "message": f"No published schema for {code} v{version}.", "error_code": "NOT_FOUND", "errors": []}

        from jsonschema import Draft202012Validator

        document = schema.document or {}
        validator = Draft202012Validator(document)
        errors = []
        for err in sorted(validator.iter_errors(payload), key=lambda e: list(e.absolute_path)):
            path = "/".join(str(p) for p in err.absolute_path) or "(root)"
            # A raw jsonschema message is the rule as a machine states it —
            # "'12345' does not match '^0[789][01]\\d{8}$'" is no use to someone
            # holding a handset. Where the property documents itself, that
            # sentence is the rule in the author's words, so lead with it and keep
            # the validator's text alongside for logs and triage.
            described = _property_description(document, err.absolute_path)
            entry = {"path": path, "message": described or err.message}
            if described:
                entry["detail"] = err.message
            errors.append(entry)
        # The option lists own their codes now, so they are checked after the schema
        # rather than by it (W-SYS-013). Runs even when the schema pass failed, so a
        # worker sees every problem with a record at once instead of one per push.
        errors.extend(_bound_option_errors(document, payload if isinstance(payload, dict) else {}))
        if errors:
            return {"success": False, "message": "Payload failed schema validation.", "error_code": "VALIDATION_ERROR", "errors": errors}
        return {"success": True, "message": "Payload valid.", "errors": []}

    @staticmethod
    def has_published(code: str, version: int) -> bool:
        return FormSchema.objects.filter(code=code, version=version, published_at__isnull=False).exists()

    @staticmethod
    def describe_payload(code: str, version: int, payload: dict) -> dict:
        """A submission's answers rendered for a human (see `display.py`).

        Public here rather than on the module, because `workflow` already imports
        this service and should not learn a second seam to reach the same module.
        """
        from .display import describe_payload

        return describe_payload(code, version, payload)

    @staticmethod
    def title_for(code: str) -> str:
        """Full display name for a tool code (latest version); falls back to the code."""
        schema = FormSchema.objects.filter(code=code).order_by("-version").first()
        return schema.title if (schema and schema.title) else code

    @staticmethod
    def titles_for(codes) -> dict[str, str]:
        """Batch code→title map for a set of tool codes (avoids per-row lookups)."""
        titles: dict[str, str] = {}
        for schema in FormSchema.objects.filter(code__in=list(set(codes))).order_by("code", "version"):
            if schema.title:
                titles[schema.code] = schema.title  # later (higher) version wins
        return titles
