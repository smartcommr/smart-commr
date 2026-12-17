"""Input + output serializers for refdata.

Output serializers expose a `referenced_count` (how many rows depend on this
entry) so the UI can show which entries are safe to hard-delete vs must be
deactivated (W-SYS-014). Registry/geo lists are drilled down by parent so the
per-row count stays cheap.
"""

from rest_framework import serializers

from .models import (
    LGA,
    Country,
    ExternalOrganization,
    HealthFacility,
    OptionItem,
    OptionList,
    RegulatoryAuthority,
    Settlement,
    State,
    Ward,
)


class _RefCountMixin(serializers.Serializer):
    referenced_count = serializers.SerializerMethodField()

    def get_fields(self):
        # The sync stream passes `for_sync`: the count is an admin-screen figure
        # that costs queries per row and no handset reads (refdata `_SYNC_COLUMNS`).
        fields = super().get_fields()
        if self.context.get("for_sync"):
            fields.pop("referenced_count", None)
        return fields

    def get_referenced_count(self, obj) -> int:
        from .services import reference_count

        return reference_count(obj)


class CountrySerializer(_RefCountMixin, serializers.ModelSerializer):
    class Meta:
        model = Country
        fields = ["id", "code", "name_en", "name_ha", "active", "sort_order", "is_system", "referenced_count"]


class StateSerializer(_RefCountMixin, serializers.ModelSerializer):
    class Meta:
        model = State
        fields = ["id", "code", "name_en", "name_ha", "active", "sort_order", "is_system", "country", "referenced_count"]


class LGASerializer(_RefCountMixin, serializers.ModelSerializer):
    class Meta:
        model = LGA
        fields = ["id", "code", "name_en", "name_ha", "active", "sort_order", "is_system", "state", "referenced_count"]


class WardSerializer(_RefCountMixin, serializers.ModelSerializer):
    class Meta:
        model = Ward
        fields = ["id", "code", "name_en", "name_ha", "active", "sort_order", "is_system", "lga", "referenced_count"]


class SettlementSerializer(_RefCountMixin, serializers.ModelSerializer):
    class Meta:
        model = Settlement
        fields = ["id", "code", "name_en", "name_ha", "active", "sort_order", "is_system", "ward", "referenced_count"]


class RegulatoryAuthoritySerializer(_RefCountMixin, serializers.ModelSerializer):
    class Meta:
        model = RegulatoryAuthority
        fields = ["id", "code", "name_en", "name_ha", "acronym", "active", "sort_order", "is_system", "referenced_count"]


class ExternalOrganizationSerializer(_RefCountMixin, serializers.ModelSerializer):
    class Meta:
        model = ExternalOrganization
        fields = ["id", "code", "name_en", "name_ha", "acronym", "active", "sort_order", "is_system", "referenced_count"]


class HealthFacilitySerializer(_RefCountMixin, serializers.ModelSerializer):
    # The LGA's name and state, so the table can show it and the edit form can
    # prefill its State → LGA cascade without a second request.
    lga_name = serializers.SerializerMethodField()
    lga_state = serializers.SerializerMethodField()

    class Meta:
        model = HealthFacility
        fields = ["id", "code", "name_en", "name_ha", "facility_type", "lga", "lga_name", "lga_state", "active", "sort_order", "is_system", "referenced_count"]

    def get_lga_name(self, obj) -> str:
        return obj.lga.name_en if obj.lga_id else ""

    def get_lga_state(self, obj) -> str | None:
        return str(obj.lga.state_id) if obj.lga_id else None


class OptionItemSerializer(_RefCountMixin, serializers.ModelSerializer):
    class Meta:
        model = OptionItem
        fields = ["id", "code", "label_en", "label_ha", "sort_order", "active", "is_system", "referenced_count"]


class OptionListSerializer(serializers.ModelSerializer):
    items = OptionItemSerializer(many=True, read_only=True)
    item_count = serializers.IntegerField(source="items.count", read_only=True)

    class Meta:
        model = OptionList
        fields = ["id", "code", "name", "description", "allows_other_text", "is_system", "closed", "item_count", "items"]


# --------------------------------------------------------------------------- #
# Input
# --------------------------------------------------------------------------- #
class ReferenceEntryInputSerializer(serializers.Serializer):
    """Shared create/update body for geo nodes and flat registries."""

    code = serializers.CharField(max_length=64, required=False)
    name_en = serializers.CharField(max_length=200)
    name_ha = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    # No `default` on sort_order, deliberately: DRF puts a default into
    # validated_data whether or not the client sent the field, which would make the
    # services' "append to the end" fallback (`data.get("sort_order", <count>)`)
    # unreachable and pin every new entry at 0. Absent must stay absent.
    sort_order = serializers.IntegerField(required=False, min_value=0)


class OptionListInputSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=64)
    name = serializers.CharField(max_length=200)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    allows_other_text = serializers.BooleanField(default=False)


class OptionItemInputSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=64, required=False)
    label_en = serializers.CharField(max_length=200)
    label_ha = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    # See ReferenceEntryInputSerializer.sort_order — no default, so a new item
    # appends instead of landing at 0 and re-sorting alphabetically.
    sort_order = serializers.IntegerField(required=False, min_value=0)


class ReorderSerializer(serializers.Serializer):
    """Ordered list of ids; index becomes the new sort_order."""

    ids = serializers.ListField(child=serializers.UUIDField(), allow_empty=False)
