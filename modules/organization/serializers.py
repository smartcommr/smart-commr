"""Input serializers for organization."""

from rest_framework import serializers

from .enums import EmploymentType


class ProfileUpdateSerializer(serializers.Serializer):
    org_name = serializers.CharField(max_length=255, required=False)
    logo_media_id = serializers.UUIDField(required=False, allow_null=True)
    # {element_key: {content: any, supplied: bool?, mov_media_ids: [uuid]}} — keys validated in the service.
    elements = serializers.DictField(required=False)


class ToRUpdateSerializer(serializers.Serializer):
    position_title = serializers.CharField(max_length=200, required=False)
    location_state = serializers.UUIDField(required=False, allow_null=True)
    location_lga = serializers.UUIDField(required=False, allow_null=True)
    employment_type = serializers.ChoiceField(choices=EmploymentType.choices, required=False)
    reports_to = serializers.CharField(max_length=200, required=False, allow_blank=True)
    job_summary = serializers.CharField(required=False, allow_blank=True)
    key_responsibilities = serializers.ListField(child=serializers.CharField(), required=False)
    qualifications = serializers.ListField(child=serializers.CharField(), required=False)
    skill_requirements = serializers.CharField(required=False, allow_blank=True)
