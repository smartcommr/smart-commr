"""Input serializers for mobilization web-capture endpoints (plain Serializers)."""

from rest_framework import serializers

from common.validators import validate_ng_phone_number, validate_optional_ng_phone

from .enums import (
    DayOutcomeStatus,
    DIPRoundType,
    DIPTransport,
    Level,
    MarketType,
    Sex,
    SignOffRole,
)


class ScreeningInputSerializer(serializers.Serializer):
    # Which project screened this person. Optional: a screening may legitimately
    # predate the project it later serves, and the mobile path sets it from the
    # submission's own anchor rather than from a captured field.
    project = serializers.UUIDField(required=False, allow_null=True)
    # Section A
    name = serializers.CharField(max_length=200)
    email = serializers.EmailField(required=False, allow_blank=True)
    # The field is an 11-digit Nigerian number per the SRD, and the register is keyed
    # on it (screenings dedupe by phone) — so an unusable number is a duplicate
    # waiting to happen, not just a cosmetic problem.
    phone = serializers.CharField(max_length=32, validators=[validate_ng_phone_number])
    date_of_birth = serializers.DateField(required=False, allow_null=True)
    residential_address = serializers.CharField(max_length=500, required=False, allow_blank=True)
    # Section B
    state = serializers.UUIDField(required=False, allow_null=True)
    lga = serializers.UUIDField(required=False, allow_null=True)
    ward = serializers.UUIDField(required=False, allow_null=True)
    settlement = serializers.UUIDField(required=False, allow_null=True)
    settlement_name = serializers.CharField(max_length=255, required=False, allow_blank=True)
    # Section I
    # Not ChoiceFields: these bind admin-editable option lists, and a closed set here
    # would refuse through the web door the very code a handset is allowed to send
    # (the reasoning `age_category` below has carried since W-SYS-013 landed). The
    # codes are validated against live refdata by `FormsEngineService.validate` on the
    # sync path; `sex`, `influence_level` and `interest_level` keep their ChoiceField
    # because their lists are `closed` — server logic compares against those exact
    # codes and `test_closed_vocabularies` holds the two halves together.
    experience_band = serializers.CharField(max_length=64, required=False, allow_blank=True)
    # Sections C–H (multi-enum arrays)
    qualifications = serializers.ListField(child=serializers.CharField(max_length=64), required=False)
    # Section C (MOB-02 v3) — a `disciplines` option code; not a ChoiceField for the
    # same reason as `experience_band` above.
    discipline = serializers.CharField(max_length=64, required=False, allow_blank=True)
    trainings = serializers.ListField(child=serializers.CharField(max_length=64), required=False)
    languages = serializers.ListField(child=serializers.CharField(max_length=64), required=False)
    core_skills = serializers.ListField(child=serializers.CharField(max_length=64), required=False)
    it_skills = serializers.ListField(child=serializers.CharField(max_length=64), required=False)
    applications = serializers.ListField(child=serializers.CharField(max_length=64), required=False)
    details = serializers.DictField(required=False)


class ScreeningUpdateSerializer(ScreeningInputSerializer):
    name = serializers.CharField(max_length=200, required=False)
    phone = serializers.CharField(max_length=32, required=False, validators=[validate_ng_phone_number])


class StakeholderInputSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    sex = serializers.ChoiceField(choices=Sex.choices, required=False, allow_blank=True)
    # Not a ChoiceField: the list is admin-editable, and a closed set here would
    # refuse through the web door the very code a handset is allowed to send.
    age_category = serializers.CharField(max_length=64, required=False, allow_blank=True)
    title_designation = serializers.CharField(max_length=200, required=False, allow_blank=True)
    role_in_community = serializers.CharField(max_length=200, required=False, allow_blank=True)
    # MOB-05's contact is a phone number. The SRD field table called it "phone +
    # optional email" until 2026-08-21, but nothing ever offered the email: the
    # rendering contract declares this field `type="phone", keyboard="phone"`, and
    # every value on the instance is a bare 11-digit number. Validated, not merely
    # labelled, so the column can be dialled.
    contact = serializers.CharField(max_length=160, required=False, allow_blank=True, validators=[validate_optional_ng_phone])
    is_primary = serializers.BooleanField(required=False, default=False)
    is_secondary = serializers.BooleanField(required=False, default=False)
    is_key = serializers.BooleanField(required=False, default=False)
    influence_level = serializers.ChoiceField(choices=Level.choices)
    interest_level = serializers.ChoiceField(choices=Level.choices)
    reason = serializers.CharField(required=False, allow_blank=True)
    engagement_strategy = serializers.ListField(child=serializers.CharField(max_length=64), required=False)
    notes = serializers.CharField(required=False, allow_blank=True)


class StakeholderUpdateSerializer(StakeholderInputSerializer):
    name = serializers.CharField(max_length=200, required=False)
    influence_level = serializers.ChoiceField(choices=Level.choices, required=False)
    interest_level = serializers.ChoiceField(choices=Level.choices, required=False)


# --- MOB-09 / MOB-10 / scoring settings ------------------------------------ #
class NeedsOverrideSerializer(serializers.Serializer):
    final_ranking = serializers.ListField(child=serializers.CharField())
    override_justification = serializers.CharField(required=False, allow_blank=True, default="")


class WeightSetInputSerializer(serializers.Serializer):
    weights = serializers.DictField()
    label = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    notes = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class ScoringPreviewSerializer(serializers.Serializer):
    sections = serializers.DictField()
    weights = serializers.DictField(required=False)


class PlanSaveSerializer(serializers.Serializer):
    """Header fields are the union across the three plan tools (all optional);
    rows are validated per-tool against their row schema in the service layer."""

    rows = serializers.ListField(child=serializers.DictField(), required=False, default=list)
    # `finalize` is a one-way publish and `reopen` the one-way un-publish, so an
    # autosave that sends neither cannot change publication state (W-BE-016).
    finalize = serializers.BooleanField(required=False, default=False)
    reopen = serializers.BooleanField(required=False, default=False)
    # Required at the HTTP boundary: the grid is written wholesale, so a save
    # without a version token is a save that can erase whatever it never saw
    # (FR-W-030). Internal callers pass None for an unconditional write.
    version = serializers.IntegerField(required=True, min_value=0)
    completed_by = serializers.CharField(required=False, allow_blank=True)
    activity_title = serializers.CharField(required=False, allow_blank=True)
    activity_location = serializers.CharField(required=False, allow_blank=True)
    activity_start = serializers.DateField(required=False, allow_null=True)
    activity_end = serializers.DateField(required=False, allow_null=True)
    # MOB-18 / MOB-19 headers.
    program_title = serializers.CharField(required=False, allow_blank=True)
    project_title = serializers.CharField(required=False, allow_blank=True)
    project_closure_date = serializers.DateField(required=False, allow_null=True)


# --- MOB-13 DIP planner ---------------------------------------------------- #
class DIPCreateSerializer(serializers.Serializer):
    project = serializers.UUIDField()
    round_type = serializers.ChoiceField(choices=DIPRoundType.choices)
    year = serializers.IntegerField(min_value=2000, max_value=2100)
    state = serializers.UUIDField()
    lga = serializers.UUIDField()
    ward = serializers.UUIDField(required=False, allow_null=True)
    team_code = serializers.CharField(max_length=64, required=False, allow_blank=True)
    settlement_head = serializers.CharField(max_length=255, required=False, allow_blank=True)


class DIPUpdateSerializer(serializers.Serializer):
    round_type = serializers.ChoiceField(choices=DIPRoundType.choices, required=False)
    year = serializers.IntegerField(min_value=2000, max_value=2100, required=False)
    state = serializers.UUIDField(required=False, allow_null=True)
    lga = serializers.UUIDField(required=False, allow_null=True)
    ward = serializers.UUIDField(required=False, allow_null=True)
    team_code = serializers.CharField(max_length=64, required=False, allow_blank=True)
    settlement_head = serializers.CharField(max_length=255, required=False, allow_blank=True)
    catchment_map_media_id = serializers.UUIDField(required=False, allow_null=True)


class UserRefField(serializers.Field):
    """A user reference the planner may post back exactly as it was read.

    `GET /dip/{id}` returns `assigned_to` as `{"id", "name"}` and the planner posts
    the whole day list back on save, so this accepts that object as well as a bare
    id. Either way the service sees a uuid string (or None) — a whitelist that
    refused the object would have made every unchanged day fail validation.
    """

    default_error_messages = {"invalid": "Must be a user id or a {id, name} reference."}

    def to_internal_value(self, data):
        if isinstance(data, dict):
            data = data.get("id")
        if data in (None, ""):
            return None
        try:
            return str(serializers.UUIDField().to_internal_value(data))
        except serializers.ValidationError:
            self.fail("invalid")

    def to_representation(self, value):
        return value


class DIPDaySerializer(serializers.Serializer):
    # A field-captured day (W-MOB13-050) is posted back by the planner exactly as
    # it was read, and this marker is how `save_days` knows to leave it alone. It
    # has to survive validation: a whitelist that dropped it turned every planner
    # save into a fresh web copy of the team's day (found on the dev instance,
    # 2026-09-17 — two "fadisonka" days on one plan).
    source_submission_id = serializers.UUIDField(required=False, allow_null=True)
    # Whose day this is (W-MOB13-070): a user id from `GET /dip/{id}/assignees`.
    # Optional *here* so a field day can be posted back as read (the server owns its
    # owner); the service requires it on every web day.
    assigned_to = UserRefField(required=False, allow_null=True)
    day_date = serializers.DateField()
    settlement_name = serializers.CharField(max_length=255, required=False, allow_blank=True)
    distance_from_meeting_point = serializers.CharField(max_length=255, required=False, allow_blank=True)
    estimated_travel_time = serializers.CharField(max_length=255, required=False, allow_blank=True)
    transport = serializers.ChoiceField(choices=DIPTransport.choices, required=False, allow_blank=True)
    settlement_profile = serializers.CharField(required=False, allow_blank=True)
    scattered_households = serializers.BooleanField(required=False, default=False)
    scattered_household_heads = serializers.ListField(child=serializers.CharField(), required=False)
    high_risk = serializers.BooleanField(required=False, default=False)
    start_point = serializers.CharField(max_length=255, required=False, allow_blank=True)
    via_midpoint = serializers.CharField(max_length=255, required=False, allow_blank=True)
    end_point = serializers.CharField(max_length=255, required=False, allow_blank=True)
    important_places = serializers.ListField(child=serializers.DictField(), required=False)
    team_meeting_point = serializers.CharField(max_length=255, required=False, allow_blank=True)
    social_event = serializers.CharField(max_length=255, required=False, allow_blank=True)
    households_planned = serializers.IntegerField(min_value=0, required=False, default=0)
    vaccine_doses_required = serializers.IntegerField(min_value=0, required=False, default=0)
    vials_given = serializers.IntegerField(min_value=0, required=False, default=0)
    safety_boxes = serializers.IntegerField(min_value=0, required=False, default=0)


class DIPDaysSerializer(serializers.Serializer):
    days = serializers.ListField(child=DIPDaySerializer(), default=list)


class DIPDayOutcomeSerializer(serializers.Serializer):
    """PATCH /dip/{id}/days/{day_id}/outcome (W-MOB13-060). Same shape as the handset's
    `mob13_day_outcome` payload minus `dip_day`, which is the URL."""

    outcome_version = serializers.IntegerField(min_value=1)
    status = serializers.ChoiceField(choices=DayOutcomeStatus.choices)
    reason_code = serializers.CharField(max_length=64, required=False, allow_blank=True)
    comment = serializers.CharField(required=False, allow_blank=True)


class DIPDayAssignmentSerializer(serializers.Serializer):
    """PATCH /dip/{id}/days/{day_id}/assignment (W-MOB13-070) — who carries this day out.

    Separate from the day-list save because that one is DRAFT-only and rewrites
    every day; assignment is one field on one day and stays editable after sign-off.
    """

    assigned_to = serializers.UUIDField()


class DIPPlaceSerializer(serializers.Serializer):
    day = serializers.UUIDField(required=False, allow_null=True)
    settlement = serializers.CharField(max_length=255, required=False, allow_blank=True)
    school_islamic = serializers.BooleanField(required=False, default=False)
    school_quranic = serializers.BooleanField(required=False, default=False)
    school_nursery = serializers.BooleanField(required=False, default=False)
    school_primary = serializers.BooleanField(required=False, default=False)
    market_type = serializers.ChoiceField(choices=MarketType.choices, required=False, allow_blank=True)
    planned_visit_timing = serializers.CharField(max_length=255, required=False, allow_blank=True)
    number_target = serializers.IntegerField(min_value=0, required=False, default=0)


class DIPPlacesSerializer(serializers.Serializer):
    places = serializers.ListField(child=DIPPlaceSerializer(), default=list)


class DIPApproveSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=SignOffRole.choices)
