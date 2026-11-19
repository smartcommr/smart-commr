"""
PII convention (W-SYS-004).

A field is marked PII by wrapping it in PII(...). A serializer that mixes in
PIISerializerMixin drops every PII-marked field from its output unless the
requesting session holds the `view_pii` permission. This is structural, not UI
hiding: any role without `view_pii` — the seeded Donor/Observer role, or any
future role an admin creates without it — is PII-free by construction, and the
restriction lives in the API rather than the client.

The mixin resolves the requester from serializer context, in order:
  context["requester"]  (a User, passed by services)
  context["request"].user  (the DRF request, in view-driven serialization)
No requester ⇒ strip (fail closed).
"""

from rest_framework import serializers

# DRF deep-copies declared fields when a serializer is instantiated, rebuilding
# each from its init args — so a plain instance attribute would not survive. We
# instead retype the field to a cached `pii=True` subclass; the class-level flag
# is preserved through the copy (deepcopy reconstructs via self.__class__).
_PII_SUBCLASSES: dict[type, type] = {}


def PII(field: serializers.Field) -> serializers.Field:
    """Mark a serializer field as personally-identifiable (W-SYS-004)."""
    base = field.__class__
    pii_cls = _PII_SUBCLASSES.get(base)
    if pii_cls is None:
        pii_cls = type(f"PII_{base.__name__}", (base,), {"pii": True})
        _PII_SUBCLASSES[base] = pii_cls
    field.__class__ = pii_cls
    return field


class PIISerializerMixin:
    """Strip PII-marked fields unless the requester may view PII."""

    def to_representation(self, instance):
        rep = super().to_representation(instance)
        if self._pii_allowed():
            return rep
        for name, field in self.fields.items():
            if getattr(field, "pii", False):
                rep.pop(name, None)
        return rep

    def _pii_allowed(self) -> bool:
        # Lazy import: avoids an import cycle at app-load time.
        from identity.enums import Permission
        from identity.services import get_effective_permissions

        requester = self.context.get("requester")
        if requester is None:
            request = self.context.get("request")
            requester = getattr(request, "user", None)
        if requester is None or not getattr(requester, "is_authenticated", False):
            return False
        if getattr(requester, "is_superuser", False):
            return True
        return Permission.VIEW_PII in get_effective_permissions(requester)
