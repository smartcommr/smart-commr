from django.contrib import admin

from .models import (
    AttendanceExtract,
    AttendanceExtractPage,
    AttendanceRow,
    AttendanceSession,
    DisseminationChecklist,
    ImplementationTracker,
    NonComplianceRecord,
    SupervisionVisit,
    TallySheet,
    TrackerRowChange,
    TransitionTracker,
)


@admin.register(TransitionTracker)
class TransitionTrackerAdmin(admin.ModelAdmin):
    list_display = ["id", "community", "organization_name", "updated_at"]
    readonly_fields = ["created_at", "updated_at"]


@admin.register(SupervisionVisit)
class SupervisionVisitAdmin(admin.ModelAdmin):
    list_display = ["id", "community", "visit_date", "supervisors", "created_at"]
    readonly_fields = ["created_at", "updated_at", "source_submission_id"]


class AttendanceRowInline(admin.TabularInline):
    model = AttendanceRow
    extra = 0


@admin.register(AttendanceSession)
class AttendanceSessionAdmin(admin.ModelAdmin):
    list_display = ["id", "activity_title", "community", "source", "created_at"]
    list_filter = ["source"]
    inlines = [AttendanceRowInline]
    readonly_fields = ["created_at", "updated_at", "source_submission_id"]


class AttendanceExtractPageInline(admin.TabularInline):
    """The bundle's pages. Readable here, never editable: replacing a page's image goes
    through the service so the page's rows and the reviewer's visits are dealt with."""

    model = AttendanceExtractPage
    extra = 0
    readonly_fields = ["page_number", "source_image_id", "state", "job_id", "model_tag", "prompt_version", "error"]
    can_delete = False


@admin.register(AttendanceExtract)
class AttendanceExtractAdmin(admin.ModelAdmin):
    list_display = ["id", "activity_title", "community", "state", "model_tag", "committed_session", "created_at"]
    list_filter = ["state"]
    # The transcription, its flags and the commit diff are provenance: readable here,
    # never editable — a corrected cell must go through the review service so the diff
    # and the audit record stay true (P-ADR-007).
    readonly_fields = ["created_at", "updated_at", "cells", "header", "flags", "commit_diff", "preprocessing", "reviewed_by", "job_id"]
    inlines = [AttendanceExtractPageInline]


@admin.register(ImplementationTracker)
class ImplementationTrackerAdmin(admin.ModelAdmin):
    list_display = ["id", "community", "organization_name", "updated_at"]
    search_fields = ["organization_name", "activity_location"]
    readonly_fields = ["created_at", "updated_at"]


@admin.register(DisseminationChecklist)
class DisseminationChecklistAdmin(admin.ModelAdmin):
    list_display = ["id", "project", "organization_name", "updated_at"]
    search_fields = ["organization_name"]
    readonly_fields = ["created_at", "updated_at"]


@admin.register(TallySheet)
class TallySheetAdmin(admin.ModelAdmin):
    list_display = ["id", "implementation_date", "dip_day", "project", "created_at"]
    readonly_fields = ["created_at", "updated_at", "source_submission_id"]


@admin.register(NonComplianceRecord)
class NonComplianceRecordAdmin(admin.ModelAdmin):
    list_display = ["id", "implementation_date", "dip_day", "project", "created_at"]
    readonly_fields = ["created_at", "updated_at", "source_submission_id"]


@admin.register(TrackerRowChange)
class TrackerRowChangeAdmin(admin.ModelAdmin):
    list_display = ["tracker_kind", "tracker_id", "row_id", "row_version", "source", "created_by", "created_at"]
    list_filter = ["tracker_kind", "source"]
    readonly_fields = ["created_at", "updated_at"]
