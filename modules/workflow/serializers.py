"""Input serializers for workflow."""

from rest_framework import serializers

from .enums import ReviewAction


class ReviewActionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=ReviewAction.choices)
    reason_code = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    reason = serializers.CharField(required=False, allow_blank=True, default="")
