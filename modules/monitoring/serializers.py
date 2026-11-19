"""Input serializers for monitoring (validate → service → APIResponse)."""

from rest_framework import serializers

from .enums import ActivitySource


class TrackerCreateSerializer(serializers.Serializer):
    organization_name = serializers.CharField(max_length=255, required=False, allow_blank=True)
    activity_location = serializers.CharField(max_length=255, required=False, allow_blank=True)


class RowPatchSerializer(serializers.Serializer):
    row_version = serializers.IntegerField(min_value=1)
    changes = serializers.DictField(child=serializers.JSONField(), required=False, default=dict)


class RowAddSerializer(serializers.Serializer):
    """A new living-tracker row: a dict of column → value (filtered to the
    kind's editable columns server-side)."""

    values = serializers.DictField(child=serializers.JSONField(), required=False, default=dict)


class DisseminationCreateSerializer(serializers.Serializer):
    project = serializers.UUIDField(required=False, allow_null=True)
    organization_name = serializers.CharField(max_length=255, required=False, allow_blank=True)
    rows = serializers.ListField(child=serializers.DictField(), required=False, default=list)


class SupervisionVisitSerializer(serializers.Serializer):
    organization_name = serializers.CharField(max_length=255, required=False, allow_blank=True)
    visit_date = serializers.DateField(required=False, allow_null=True)
    supervisors = serializers.CharField(max_length=500, required=False, allow_blank=True)
    focus_areas = serializers.ListField(child=serializers.DictField(), required=False, default=list)
    general_comments = serializers.CharField(required=False, allow_blank=True)
    prepared_by = serializers.DictField(required=False, default=dict)


class ReviewedBySerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255)
    designation = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    date = serializers.DateField(required=False, allow_null=True)


class TallySignOffSerializer(serializers.Serializer):
    """Tally sheet sign-off: a role from the fixed set; the actor + timestamp are
    server-stamped (sign-offs are data, never images)."""

    role = serializers.CharField(max_length=32)


class RevisitSummarySerializer(serializers.Serializer):
    """Manual override of the computed revisit summary (computed + editable)."""

    identified = serializers.IntegerField(min_value=0, required=False)
    revisited_resolved = serializers.IntegerField(min_value=0, required=False)
    pending = serializers.IntegerField(min_value=0, required=False)


class AttendanceExtractRequestSerializer(serializers.Serializer):
    """Attendance path (c): the uploaded photograph**s** plus the session header the
    reviewer supplies (the sheet's own header is not transcribed — see the service).

    Both image fields are optional *here* and one of them is required by the service,
    which is unusual and deliberate: `source_image` is what every shipped handset sends
    and `source_images` is the bundle (phase 41). Declaring either as required would
    break one of the two clients, and expressing "exactly one of" in a serializer only
    to re-explain it in the error message is worse than the service saying it once.
    """

    source_image = serializers.UUIDField(required=False, allow_null=True)
    source_images = serializers.ListField(child=serializers.UUIDField(), required=False, allow_empty=False)
    community = serializers.UUIDField(required=False, allow_null=True)
    project = serializers.UUIDField(required=False, allow_null=True)
    activity_title = serializers.CharField(max_length=255)
    activity_location = serializers.CharField(max_length=255, required=False, allow_blank=True)
    activity_start = serializers.DateField(required=False, allow_null=True)
    activity_end = serializers.DateField(required=False, allow_null=True)
    activity_source = serializers.ChoiceField(choices=ActivitySource.choices, required=False, default=ActivitySource.UNPLANNED)
    activity_row_id = serializers.UUIDField(required=False, allow_null=True)


class ExtractRowSerializer(serializers.Serializer):
    """One row as the review screen holds it. No `row_id` means the reviewer added a
    row the model missed; an omitted row_id means they deleted one it invented.

    `page` names which page of the bundle a *new* row was typed into (phase 41); an
    existing row keeps the page it was read off and ignores this.
    """

    row_id = serializers.CharField(required=False, allow_blank=True)
    page = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    values = serializers.DictField(child=serializers.JSONField(allow_null=True), required=False, default=dict)


class AttendanceExtractReviewSerializer(serializers.Serializer):
    # No `default`: an absent `rows` means "not talking about the rows", and an explicit
    # `[]` means delete them all. With the default, a client correcting only the stated
    # total wiped the transcription — the trap phase 40 found and fixed on the payment
    # serializer while this one kept it. On a sixteen-page bundle that is 160 rows.
    rows = serializers.ListField(child=ExtractRowSerializer(), required=False)
    visited_rows = serializers.ListField(child=serializers.CharField(), required=False, default=list)
    visited_flags = serializers.ListField(child=serializers.CharField(), required=False, default=list)
    stated_total = serializers.IntegerField(min_value=0, required=False, allow_null=True)


class AttendanceExtractRejectSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class ExtractPageSerializer(serializers.Serializer):
    """One page added to, or replacing a page of, a bundle already handed in (phase 41).

    `source_images` is accepted so adding three pages at once is one request; replacing
    a page takes exactly one and the service says so.
    """

    source_image = serializers.UUIDField(required=False, allow_null=True)
    source_images = serializers.ListField(child=serializers.UUIDField(), required=False, allow_empty=False)


class AttendanceSessionSerializer(serializers.Serializer):
    community = serializers.UUIDField(required=False, allow_null=True)
    project = serializers.UUIDField(required=False, allow_null=True)
    activity_title = serializers.CharField(max_length=255)
    activity_location = serializers.CharField(max_length=255, required=False, allow_blank=True)
    activity_start = serializers.DateField(required=False, allow_null=True)
    activity_end = serializers.DateField(required=False, allow_null=True)
    activity_source = serializers.ChoiceField(choices=ActivitySource.choices, required=False, default=ActivitySource.UNPLANNED)
    activity_row_id = serializers.UUIDField(required=False, allow_null=True)
    attendees = serializers.ListField(child=serializers.DictField(), required=False, default=list)


class TallyReportFilterSerializer(serializers.Serializer):
    """The tally report's query filters (W-REP-007.1). Every key optional; the view
    drops blank query values before validating so `?state=` means "no filter"."""

    project = serializers.UUIDField(required=False)
    dip_day = serializers.UUIDField(required=False)
    tally = serializers.UUIDField(required=False)
    state = serializers.UUIDField(required=False)
    lga = serializers.UUIDField(required=False)
    ward = serializers.UUIDField(required=False)
    team_code = serializers.CharField(max_length=64, required=False)
    field_user = serializers.UUIDField(required=False)
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)

    def validate(self, attrs):
        if attrs.get("date_from") and attrs.get("date_to") and attrs["date_from"] > attrs["date_to"]:
            raise serializers.ValidationError({"date_to": "date_to must not be before date_from."})
        return attrs
