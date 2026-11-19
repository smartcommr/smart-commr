"""Input + output serializers for reporting."""

from rest_framework import serializers

from monitoring.enums import ActivitySource


class ReportCreateSerializer(serializers.Serializer):
    """New narrative-report instance (FR-W-070 step 1). The template comes from the
    URL; period + scope drive every facts query."""

    project = serializers.UUIDField()
    period_start = serializers.DateField()
    period_end = serializers.DateField()
    scope = serializers.DictField(child=serializers.JSONField(), required=False, default=dict)
    title = serializers.CharField(max_length=255, required=False, allow_blank=True)
    prepared_by = serializers.CharField(max_length=255, required=False, allow_blank=True)


class SectionPatchSerializer(serializers.Serializer):
    text = serializers.CharField(required=False, allow_blank=True)


class PrefillOverrideSerializer(serializers.Serializer):
    """An edit to a prefilled element (W-REP-005). `reset` drops the override and
    returns the element to its deterministic value; otherwise `value` is the edit
    and `justification` is mandatory for the classes the registry marks."""

    path = serializers.CharField(max_length=200)
    value = serializers.JSONField(required=False, allow_null=True)
    justification = serializers.CharField(required=False, allow_blank=True, default="")
    reset = serializers.BooleanField(required=False, default=False)


class ReportUpdateSerializer(serializers.Serializer):
    sections = serializers.DictField(child=SectionPatchSerializer(), required=False)
    prefill_overrides = serializers.ListField(child=PrefillOverrideSerializer(), required=False)
    title = serializers.CharField(max_length=255, required=False, allow_blank=True)
    prepared_by = serializers.CharField(max_length=255, required=False, allow_blank=True)
    period_start = serializers.DateField(required=False)
    period_end = serializers.DateField(required=False)


class SectionDraftSerializer(serializers.Serializer):
    """Request a facts-grounded AI draft for one prose section (FR-W-070 step 3).

    Nothing else is accepted: the caller does not get to supply a prompt, a model,
    or any text of its own. What reaches the model is assembled from the facts
    document and the template's own section brief (SAD §7.3).
    """

    section = serializers.CharField(max_length=64)


class FlagJustifySerializer(serializers.Serializer):
    """Justify-and-override for a flagged numeral (W-REP-003)."""

    section = serializers.CharField(max_length=64)
    numeral = serializers.CharField(max_length=64)
    justification = serializers.CharField()


class PaymentSheetCreateSerializer(serializers.Serializer):
    """New payment sheet from a committed attendance session (FR-W-071)."""

    attendance_session = serializers.UUIDField()
    notes = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class PaymentRowPatchSerializer(serializers.Serializer):
    """One row's editable fields. Name and designation are absent by design — they
    are prefilled from the session and a disbursement record does not rewrite them."""

    id = serializers.UUIDField()
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    account_name = serializers.CharField(max_length=255, required=False, allow_blank=True)
    # Not validated here: `validate_nuban` runs in the service so the same rule
    # applies to every caller, HTTP or not (W-SYS-002 service-layer enforcement).
    account_number = serializers.CharField(max_length=32, required=False, allow_blank=True)
    bank_name = serializers.CharField(max_length=255, required=False, allow_blank=True)
    amount = serializers.IntegerField(required=False, min_value=0)
    signature_present = serializers.BooleanField(required=False)
    excluded = serializers.BooleanField(required=False)
    exclusion_reason = serializers.CharField(max_length=255, required=False, allow_blank=True)


class PaymentSheetUpdateSerializer(serializers.Serializer):
    notes = serializers.CharField(max_length=500, required=False, allow_blank=True)
    rows = serializers.ListField(child=PaymentRowPatchSerializer(), required=False)


class ReportApproveSerializer(serializers.Serializer):
    """Record one sign-off gate; omit to take the next unmet gate (W-REP-004).

    `signatory_name`/`signatory_role` are what the printed sign-off block shows
    (Monthly Narrative `sign_off`, Program Handover `acknowledgement`); both default to the acting user.
    """

    gate = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    signatory_name = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    signatory_role = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class ReportCommentSerializer(serializers.Serializer):
    """A reviewer's remark on a report or one of its sections (W-REP-009)."""

    body = serializers.CharField(max_length=4000)
    section_key = serializers.CharField(max_length=64, required=False, allow_blank=True, allow_null=True)


class FieldReportBundleSerializer(serializers.Serializer):
    """`POST /exports/field-reports`: a selection (`ids`) or the list's filters (W-REP-010)."""

    ids = serializers.ListField(child=serializers.UUIDField(), required=False, allow_empty=False, max_length=1000)
    filters = serializers.DictField(required=False)


class EnhancementPatchSerializer(serializers.Serializer):
    """A reviewer's fix to the enhanced narrative of one or more sections (W-REP-011)."""

    sections = serializers.DictField(child=SectionPatchSerializer())


class PaymentExtractRequestSerializer(serializers.Serializer):
    """Payment sheet path (c): the photographed sheet**s** plus the header the person
    holding the paper supplies (the sheet's own printed header is deliberately not
    transcribed).

    Both image fields are optional *here* and one of them is required by the service.
    Deliberate: `source_image` is what every shipped handset sends and `source_images`
    is the bundle (phase 41). Requiring either would break one of the two clients.
    """

    source_image = serializers.UUIDField(required=False, allow_null=True)
    source_images = serializers.ListField(child=serializers.UUIDField(), required=False, allow_empty=False)
    community = serializers.UUIDField()
    project = serializers.UUIDField(required=False, allow_null=True)
    activity_title = serializers.CharField(max_length=255)
    activity_location = serializers.CharField(max_length=255, required=False, allow_blank=True)
    activity_start = serializers.DateField(required=False, allow_null=True)
    activity_end = serializers.DateField(required=False, allow_null=True)
    activity_source = serializers.ChoiceField(choices=ActivitySource.choices, required=False, default=ActivitySource.UNPLANNED)
    activity_row_id = serializers.UUIDField(required=False, allow_null=True)


class PaymentExtractRowSerializer(serializers.Serializer):
    """One row as the review screen holds it. No `row_id` means the reviewer added a
    row the model missed; an omitted row_id means they deleted one it invented.

    `page` names which page of the bundle a *new* row was typed into (phase 41); an
    existing row keeps the page it was read off and ignores this.
    """

    row_id = serializers.CharField(required=False, allow_blank=True)
    page = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    values = serializers.DictField(child=serializers.JSONField(allow_null=True), required=False, default=dict)


class PaymentExtractReviewSerializer(serializers.Serializer):
    # **No `default`, on purpose.** With `default=list` an omitted `rows` arrives as
    # `[]`, which the service cannot tell from "delete every row" — so a client
    # correcting only the sheet's stated total would wipe the grid. Absent means
    # "leave the rows alone"; an explicit `[]` still means what it says.
    rows = serializers.ListField(child=PaymentExtractRowSerializer(), required=False)
    visited_rows = serializers.ListField(child=serializers.CharField(), required=False, default=list)
    visited_flags = serializers.ListField(child=serializers.CharField(), required=False, default=list)
    stated_total = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    stated_amount = serializers.IntegerField(min_value=0, required=False, allow_null=True)


class PaymentExtractRejectSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class PaymentExtractPageSerializer(serializers.Serializer):
    """One page added to, or replacing a page of, a bundle already handed in (phase 41).

    `source_images` is accepted so adding three pages at once is one request; replacing
    a page takes exactly one and the service says so.
    """

    source_image = serializers.UUIDField(required=False, allow_null=True)
    source_images = serializers.ListField(child=serializers.UUIDField(), required=False, allow_empty=False)


class ActivityPhotoAttachSerializer(serializers.Serializer):
    """Phase 49 (contract §7.18): pictures of an activity, handed in beside the Activity
    Report they illustrate. `report_client_uuid` is the push record's `client_uuid`."""

    media_ids = serializers.ListField(child=serializers.UUIDField(), allow_empty=False)
    captions = serializers.ListField(child=serializers.CharField(max_length=500, allow_blank=True), required=False, default=list)
    report_client_uuid = serializers.UUIDField(required=False, allow_null=True)
    community = serializers.UUIDField()
    project = serializers.UUIDField(required=False, allow_null=True)
    activity_title = serializers.CharField(max_length=255, required=False, allow_blank=True)
    activity_source = serializers.ChoiceField(choices=ActivitySource.choices, required=False, default=ActivitySource.UNPLANNED)
    activity_row_id = serializers.UUIDField(required=False, allow_null=True)
    position_offset = serializers.IntegerField(required=False, min_value=0, default=0)
    taken_at = serializers.DateTimeField(required=False, allow_null=True)
