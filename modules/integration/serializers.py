"""Request validation for the integration module. Shape only — no business logic."""

from rest_framework import serializers

from .enums import TokenScope, WebhookEvent


class TokenIssueSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    description = serializers.CharField(required=False, allow_blank=True)
    # Omitted → the issuing admin. A token can never exceed its principal, so this
    # is the field that decides how much the token could possibly reach.
    principal = serializers.UUIDField(required=False, allow_null=True)
    scopes = serializers.ListField(child=serializers.ChoiceField(choices=TokenScope.choices), allow_empty=False)


class WebhookSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120, required=False, allow_blank=True)
    url = serializers.URLField(max_length=500)
    events = serializers.ListField(child=serializers.ChoiceField(choices=WebhookEvent.choices), allow_empty=False)
    active = serializers.BooleanField(required=False, default=True)


class WebhookPatchSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120, required=False)
    url = serializers.URLField(max_length=500, required=False)
    events = serializers.ListField(child=serializers.ChoiceField(choices=WebhookEvent.choices), required=False, allow_empty=False)
    active = serializers.BooleanField(required=False)


class FormDefinitionSerializer(serializers.Serializer):
    """The replication payload (SAD §5.4).

    Three fields, and that is the point: there is no field here through which a
    reporting value could travel, so the one-way invariant (I-ADR-002) is a property
    of the request shape rather than of a check somebody has to keep passing.
    """

    code = serializers.CharField(max_length=64)
    title = serializers.CharField(max_length=255, required=False, allow_blank=True)
    document = serializers.JSONField()

    def validate_document(self, value):
        if not isinstance(value, dict) or not value:
            raise serializers.ValidationError("`document` must be a non-empty JSON-Schema object.")
        return value
