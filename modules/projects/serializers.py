"""Input serializers for projects."""

from rest_framework import serializers

from common.validators import validate_optional_ng_phone

from .enums import ProjectStatus


class ProjectInputSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255)
    programme_type = serializers.CharField(max_length=120, required=False, allow_blank=True)
    start_date = serializers.DateField(required=False, allow_null=True)
    end_date = serializers.DateField(required=False, allow_null=True)
    status = serializers.ChoiceField(choices=ProjectStatus.choices, required=False)
    # The states this project covers (W-SYS-023). Required on create, and never
    # empty: a programme covering nowhere can have no communities mapped into it,
    # so an empty list is a mistake rather than a choice.
    state_ids = serializers.ListField(child=serializers.UUIDField(), allow_empty=False)


class ProjectUpdateSerializer(ProjectInputSerializer):
    name = serializers.CharField(max_length=255, required=False)
    state_ids = serializers.ListField(child=serializers.UUIDField(), allow_empty=False, required=False)


class InfluencerSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    title_role = serializers.CharField(max_length=200, required=False, allow_blank=True)
    # Same field, same story as MOB-05's (see mobilization.serializers): the
    # rendering contract declares it a phone and every value on the instance is one.
    contact = serializers.CharField(max_length=120, required=False, allow_blank=True, validators=[validate_optional_ng_phone])
    influence_level = serializers.CharField(max_length=64, required=False, allow_blank=True)


class OrganizationSerializer(serializers.Serializer):
    org_name = serializers.CharField(max_length=200)
    org_type = serializers.CharField(max_length=32, required=False, allow_blank=True)
    active = serializers.BooleanField(required=False, default=True)


class CommunityInputSerializer(serializers.Serializer):
    state = serializers.UUIDField()
    lga = serializers.UUIDField()
    ward = serializers.UUIDField()
    settlement = serializers.UUIDField(required=False, allow_null=True)
    settlement_name = serializers.CharField(max_length=255)
    estimated_population = serializers.IntegerField(required=False, allow_null=True, min_value=0)
    accessibility_status = serializers.CharField(max_length=64, required=False, allow_blank=True)
    security_situation = serializers.CharField(max_length=255, required=False, allow_blank=True)
    geo_latitude = serializers.FloatField(required=False, allow_null=True)
    geo_longitude = serializers.FloatField(required=False, allow_null=True)
    geo_accuracy_m = serializers.FloatField(required=False, allow_null=True)
    volunteer_count = serializers.IntegerField(required=False, min_value=0, default=0)
    profile = serializers.DictField(required=False)
    influencers = InfluencerSerializer(many=True, required=False)
    organizations = OrganizationSerializer(many=True, required=False)


class CommunityUpdateSerializer(CommunityInputSerializer):
    state = serializers.UUIDField(required=False)
    lga = serializers.UUIDField(required=False)
    ward = serializers.UUIDField(required=False)
    settlement_name = serializers.CharField(max_length=255, required=False)
