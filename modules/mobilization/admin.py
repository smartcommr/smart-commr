from django.contrib import admin

from .models import (
    ActionPlan,
    AdvocacyPlan,
    CommsPlan,
    DeploymentPlan,
    DIPDayPlan,
    DIPlan,
    DIPPlaceListing,
    Mobilizer,
    MobilizerScreening,
    NeedPrioritization,
    NeedsAssessment,
    ProblemAnalysisEntry,
    ProblemTree,
    ResourceItem,
    ResourceMappingEntry,
    ResourceMobilizationPlan,
    ScoringWeightSet,
    Stakeholder,
    StakeholderMatrix,
    SustainabilityPlan,
    TransitionRoadmap,
)


@admin.register(ActionPlan, ResourceMobilizationPlan, AdvocacyPlan, DeploymentPlan, CommsPlan, TransitionRoadmap, SustainabilityPlan)
class PlanAdmin(admin.ModelAdmin):
    list_display = ("community", "status", "version", "updated_at")
    list_filter = ("status",)
    raw_id_fields = ("community",)
    # `rows` carries structural keys the service owns — `row_id`, which the MON-01
    # tracker links to, and `provenance` on a field-captured activity. Pasting JSON
    # here would bypass `ensure_row_ids` and the version bump, so the grid is
    # read-only in the admin and edited through PlanService.
    readonly_fields = ("rows", "version")


@admin.register(DIPlan)
class DIPlanAdmin(admin.ModelAdmin):
    list_display = ("round_type", "year", "project", "state", "lga", "status", "updated_at")
    list_filter = ("status", "round_type")
    raw_id_fields = ("project", "state", "lga", "ward")


@admin.register(DIPDayPlan)
class DIPDayPlanAdmin(admin.ModelAdmin):
    list_display = ("day_date", "settlement_name", "dip", "households_planned")
    raw_id_fields = ("dip",)


@admin.register(DIPPlaceListing)
class DIPPlaceListingAdmin(admin.ModelAdmin):
    list_display = ("settlement", "market_type", "number_target", "dip")
    raw_id_fields = ("dip", "day")


@admin.register(Mobilizer)
class MobilizerAdmin(admin.ModelAdmin):
    list_display = ("name", "phone", "email", "created_at")
    search_fields = ("name", "phone", "email")


@admin.register(MobilizerScreening)
class MobilizerScreeningAdmin(admin.ModelAdmin):
    list_display = ("name", "phone", "lga", "experience_band", "created_at")
    list_filter = ("experience_band",)
    search_fields = ("name", "phone")
    raw_id_fields = ("mobilizer", "state", "lga", "ward", "settlement", "source_submission")


@admin.register(Stakeholder)
class StakeholderAdmin(admin.ModelAdmin):
    list_display = ("name", "community", "influence_level", "interest_level", "quadrant")
    list_filter = ("quadrant", "influence_level", "interest_level")
    search_fields = ("name", "role_in_community")
    raw_id_fields = ("community", "source_submission")


@admin.register(StakeholderMatrix)
class StakeholderMatrixAdmin(admin.ModelAdmin):
    list_display = ("community", "stakeholder_count", "updated_at")
    raw_id_fields = ("community",)


@admin.register(ScoringWeightSet)
class ScoringWeightSetAdmin(admin.ModelAdmin):
    list_display = ("version", "label", "created_at")


@admin.register(NeedsAssessment)
class NeedsAssessmentAdmin(admin.ModelAdmin):
    list_display = ("community", "weightset_version", "score_mismatch", "created_at")
    list_filter = ("score_mismatch", "weightset_version")
    raw_id_fields = ("community", "source_submission")


@admin.register(NeedPrioritization)
class NeedPrioritizationAdmin(admin.ModelAdmin):
    list_display = ("community", "assessment", "created_at")
    raw_id_fields = ("community", "assessment", "source_submission")


class ResourceItemInline(admin.TabularInline):
    model = ResourceItem
    extra = 0


@admin.register(ResourceMappingEntry)
class ResourceMappingEntryAdmin(admin.ModelAdmin):
    list_display = ("community", "completed_by", "created_at")
    raw_id_fields = ("community", "source_submission")
    inlines = [ResourceItemInline]


@admin.register(ProblemTree)
class ProblemTreeAdmin(admin.ModelAdmin):
    list_display = ("community", "core_problem", "created_at")
    raw_id_fields = ("community", "source_submission")


@admin.register(ProblemAnalysisEntry)
class ProblemAnalysisEntryAdmin(admin.ModelAdmin):
    list_display = ("community", "completed_by", "created_at")
    raw_id_fields = ("community", "source_submission")
