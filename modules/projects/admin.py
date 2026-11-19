from django.contrib import admin

from .models import Community, CommunityInfluencer, CommunityOrgVolunteer, Project


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ["name", "programme_type", "status", "start_date", "end_date"]
    list_filter = ["status"]
    search_fields = ["name"]


class InfluencerInline(admin.TabularInline):
    model = CommunityInfluencer
    extra = 0


class OrgInline(admin.TabularInline):
    model = CommunityOrgVolunteer
    extra = 0


@admin.register(Community)
class CommunityAdmin(admin.ModelAdmin):
    list_display = ["settlement_name", "project", "state", "lga", "ward", "estimated_population", "accessibility_status"]
    list_filter = ["accessibility_status"]
    search_fields = ["settlement_name"]
    list_select_related = ["project", "state", "lga", "ward"]
    inlines = [InfluencerInline, OrgInline]
