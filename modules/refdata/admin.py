from django.contrib import admin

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


class _RefEntryAdmin(admin.ModelAdmin):
    list_display = ["name_en", "code", "active", "sort_order", "is_system"]
    list_filter = ["active", "is_system"]
    search_fields = ["name_en", "code"]


@admin.register(Country)
class CountryAdmin(_RefEntryAdmin):
    pass


@admin.register(State)
class StateAdmin(_RefEntryAdmin):
    list_select_related = ["country"]


@admin.register(LGA)
class LGAAdmin(_RefEntryAdmin):
    list_select_related = ["state"]


@admin.register(Ward)
class WardAdmin(_RefEntryAdmin):
    list_select_related = ["lga"]


@admin.register(Settlement)
class SettlementAdmin(_RefEntryAdmin):
    list_select_related = ["ward"]


@admin.register(RegulatoryAuthority)
class RegulatoryAuthorityAdmin(_RefEntryAdmin):
    pass


@admin.register(ExternalOrganization)
class ExternalOrganizationAdmin(_RefEntryAdmin):
    pass


@admin.register(HealthFacility)
class HealthFacilityAdmin(_RefEntryAdmin):
    pass


class OptionItemInline(admin.TabularInline):
    model = OptionItem
    extra = 0
    fields = ["code", "label_en", "label_ha", "sort_order", "active", "is_system"]


@admin.register(OptionList)
class OptionListAdmin(admin.ModelAdmin):
    list_display = ["name", "code", "allows_other_text", "is_system"]
    list_filter = ["is_system", "allows_other_text"]
    search_fields = ["name", "code"]
    inlines = [OptionItemInline]


@admin.register(OptionItem)
class OptionItemAdmin(admin.ModelAdmin):
    list_display = ["label_en", "code", "option_list", "active", "is_system", "sort_order"]
    list_filter = ["active", "is_system"]
    search_fields = ["label_en", "code"]
    list_select_related = ["option_list"]
