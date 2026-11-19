"""Input serializers for the notifications endpoints."""

from rest_framework import serializers

from .enums import EmailMode, NotificationKind


class PreferenceItemSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=NotificationKind.choices)
    in_app = serializers.BooleanField()
    email_mode = serializers.ChoiceField(choices=EmailMode.choices)


class PreferencesInputSerializer(serializers.Serializer):
    items = PreferenceItemSerializer(many=True)
