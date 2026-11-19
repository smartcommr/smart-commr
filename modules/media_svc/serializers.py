"""Input + output serializers for media_svc."""

from rest_framework import serializers

from .enums import MediaKind


class UploadRequestSerializer(serializers.Serializer):
    filename = serializers.CharField(max_length=255)
    mime = serializers.CharField(max_length=127)
    size = serializers.IntegerField(min_value=1)
    kind = serializers.ChoiceField(choices=MediaKind.choices, default=MediaKind.IMAGE)
    sha256 = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
