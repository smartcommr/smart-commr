"""MOB-02 screening: materialization from an approved submission + web-capture parity (W-MOB02-030/040)."""

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from mobilization.models import Mobilizer, MobilizerScreening
from mobilization.services import ScreeningService, register_mobilization_materializers
from refdata.tests.factories import LGAFactory, SettlementFactory, StateFactory, WardFactory
from workflow.services import WorkflowService
from workflow.tests.factories import SubmissionFactory

pytestmark = pytest.mark.django_db


def _screening_payload():
    state = StateFactory()
    lga = LGAFactory(state=state)
    ward = WardFactory(lga=lga)
    settlement = SettlementFactory(ward=ward)
    return {
        "name": "Amina Bello",
        "phone": "08030001234",
        "email": "amina@example.com",
        "residential_address": "12 Market Rd",
        "state": str(state.id),
        "lga": str(lga.id),
        "ward": str(ward.id),
        "settlement": str(settlement.id),
        "settlement_name": settlement.name_en,
        "experience_band": "5-10",
        "qualifications": ["hnd_bsc", "nce_ond"],
        "discipline": "engineering",
        "trainings": ["m_and_e"],
        "languages": ["hausa", "english"],
        "core_skills": ["analytical_skills"],
        "it_skills": ["ms_excel"],
        "applications": ["odk"],
    }


def _reviewer():
    return user_with_permissions(Permission.REVIEW_SUBMISSIONS)


def test_materializes_from_approved_submission():
    register_mobilization_materializers()  # apps.ready registers globally; ensure it after other tests poke the registry
    reviewer = _reviewer()
    payload = _screening_payload()
    sub = SubmissionFactory(tool_code="mob02_screening", payload=payload)

    result = WorkflowService.review(reviewer, sub.id, "approve")
    assert result["success"] is True

    screening = MobilizerScreening.objects.get(source_submission_id=sub.id)
    assert screening.name == "Amina Bello"
    assert screening.lga_id is not None
    assert screening.qualifications == ["hnd_bsc", "nce_ond"]
    assert screening.discipline == "engineering"
    # W-MOB02-040: a Mobilizer person record was created and linked.
    assert screening.mobilizer is not None
    assert screening.mobilizer.phone == "08030001234"


def test_reapproval_is_idempotent():
    register_mobilization_materializers()
    reviewer = _reviewer()
    sub = SubmissionFactory(tool_code="mob02_screening", payload=_screening_payload())
    WorkflowService.review(reviewer, sub.id, "approve")
    # Re-run the materializer directly (defensive: approval fires once, but guard holds).
    from mobilization.services import materialize_screening

    materialize_screening(sub)
    assert MobilizerScreening.objects.filter(source_submission_id=sub.id).count() == 1


def test_web_capture_matches_materialized_shape():
    register_mobilization_materializers()
    reviewer = _reviewer()
    payload = _screening_payload()

    sub = SubmissionFactory(tool_code="mob02_screening", payload=payload)
    WorkflowService.review(reviewer, sub.id, "approve")
    materialized = MobilizerScreening.objects.get(source_submission_id=sub.id)

    captor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    created = ScreeningService.create_screening(captor, payload)
    assert created["success"] is True
    web = MobilizerScreening.objects.get(id=created["data"]["id"])

    fields = ("name", "phone", "email", "state_id", "lga_id", "ward_id", "experience_band", "qualifications", "discipline", "trainings", "languages", "core_skills", "it_skills", "applications")
    for f in fields:
        assert getattr(web, f) == getattr(materialized, f), f


def test_mobilizer_deduplicated_by_phone():
    captor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    payload = _screening_payload()
    ScreeningService.create_screening(captor, payload)
    ScreeningService.create_screening(captor, {**payload, "name": "Amina B."})
    # Same phone → one person, two screenings.
    assert Mobilizer.objects.filter(phone="08030001234").count() == 1


def test_list_summary_and_filters():
    captor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    p = _screening_payload()
    ScreeningService.create_screening(captor, p)
    ScreeningService.create_screening(captor, {**p, "name": "Other", "phone": "08099998888", "qualifications": ["ssce"], "experience_band": "1-5"})

    listed = ScreeningService.list_screenings(captor, {})
    assert listed["data"]["summary"]["total"] == 2
    assert listed["data"]["summary"]["by_experience"].get("5–10 years") == 1

    filtered = ScreeningService.list_screenings(captor, {"qualification": "ssce"})
    assert len(filtered["data"]["results"]) == 1

    searched = ScreeningService.list_screenings(captor, {"search": "Amina"})
    assert len(searched["data"]["results"]) == 1


def test_export_rows_map_labels_and_honor_filters():
    captor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    p = _screening_payload()
    ScreeningService.create_screening(captor, p)
    ScreeningService.create_screening(captor, {**p, "name": "Other", "phone": "08099998888", "qualifications": ["ssce"]})

    headers, rows = ScreeningService.export_rows(captor, {})
    assert "Qualifications" in headers
    amina = next(r for r in rows if r["Name"] == "Amina Bello")
    assert amina["Qualifications"] == "HND/BSC, NCE/OND"  # codes → labels

    # Filter honoured in the export too.
    _, filtered = ScreeningService.export_rows(captor, {"qualification": "ssce"})
    assert len(filtered) == 1 and filtered[0]["Name"] == "Other"


# --------------------------------------------------------------------------- #
# The phone is the register's dedupe key (screenings link a Mobilizer by phone),
# so an unusable number is a duplicate waiting to happen. The web capture form
# labels the field "Phone (NG)"; the serializer is what makes that true.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("bad", ["12345", "0803000123", "080300012345", "not-a-number", "+2348030001234"])
def test_screening_serializer_rejects_a_non_nigerian_phone(bad):
    from mobilization.serializers import ScreeningInputSerializer

    s = ScreeningInputSerializer(data={**_screening_payload(), "phone": bad})
    assert not s.is_valid()
    assert "phone" in s.errors
    assert "11-digit" in str(s.errors["phone"][0])


def test_screening_serializer_accepts_an_11_digit_nigerian_phone():
    from mobilization.serializers import ScreeningInputSerializer

    assert ScreeningInputSerializer(data={**_screening_payload(), "phone": "08031234567"}).is_valid()


def test_screening_update_serializer_applies_the_same_phone_rule():
    from mobilization.serializers import ScreeningUpdateSerializer

    assert not ScreeningUpdateSerializer(data={"phone": "12345"}, partial=True).is_valid()
    assert ScreeningUpdateSerializer(data={"phone": "07011112222"}, partial=True).is_valid()


def test_create_screening_over_http_rejects_a_bad_phone(api_client):
    """The defect this closes: POST /screenings answered 201 for phone="12345"."""
    from identity.tests.factories import DEFAULT_PASSWORD

    user = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, email="phone-qa@test.local", password=DEFAULT_PASSWORD)
    r = api_client.post("/api/v1/auth/token", {"email": user.email, "password": DEFAULT_PASSWORD}, format="json")
    api_client.credentials(HTTP_AUTHORIZATION="Bearer " + r.data["data"]["access"])

    res = api_client.post("/api/v1/screenings", {**_screening_payload(), "phone": "12345"}, format="json")
    assert res.status_code == 400
    assert res.data["error_code"] == "VALIDATION_ERROR"
    assert "11-digit" in str(res.data["data"]["phone"][0])
    assert MobilizerScreening.objects.count() == 0


def test_materialization_takes_the_project_from_the_submission_anchor():
    """A screening belongs to the project that screened the person (W-MOB02-040).

    MOB-02 was the one mobilization record with no project anchor, so the pool could
    only be browsed organization-wide. The anchor is read off the *submission*, not
    off the payload: the handset already says which project it is syncing under, so
    scoping costs no change to mob02's schema and none to the sync contract.
    """
    from projects.tests.factories import ProjectFactory

    register_mobilization_materializers()
    reviewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    project = ProjectFactory()
    sub = SubmissionFactory(tool_code="mob02_screening", project=project, payload=_screening_payload())

    WorkflowService.review(reviewer, sub.id, "approve")

    assert MobilizerScreening.objects.get(source_submission_id=sub.id).project_id == project.id


def test_a_screening_without_a_project_is_left_unassigned_not_guessed():
    """Null is an answer here, and the honest one.

    A screening captured before the anchor existed belongs to no project on record.
    Attributing it to whichever project looks likely would invent programme history;
    it stays findable under the `unassigned` filter instead.
    """
    register_mobilization_materializers()
    reviewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    sub = SubmissionFactory(tool_code="mob02_screening", project=None, payload=_screening_payload())

    WorkflowService.review(reviewer, sub.id, "approve")

    assert MobilizerScreening.objects.get(source_submission_id=sub.id).project_id is None


def test_the_pool_filters_by_project_and_by_unassigned():
    from projects.tests.factories import ProjectFactory

    admin = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    mine, theirs = ProjectFactory(), ProjectFactory()
    ScreeningService.create_screening(admin, {**_screening_payload(), "name": "Mine", "phone": "08030001111", "project": str(mine.id)})
    ScreeningService.create_screening(admin, {**_screening_payload(), "name": "Theirs", "phone": "08030002222", "project": str(theirs.id)})
    ScreeningService.create_screening(admin, {**_screening_payload(), "name": "Nobody's", "phone": "08030003333"})

    def names(**filters):
        return [row["name"] for row in ScreeningService.list_screenings(admin, filters)["data"]["results"]]

    assert names(project=str(mine.id)) == ["Mine"]
    assert names(project=str(theirs.id)) == ["Theirs"]
    assert names(project="unassigned") == ["Nobody's"]
    # The unfiltered pool is still the whole pool — the tab scopes, it does not hide.
    assert sorted(names()) == ["Mine", "Nobody's", "Theirs"]


def test_editing_a_screening_without_naming_a_project_keeps_the_one_it_has():
    """`_assign` copies only keys that are present.

    The mobile path sets the anchor before `_assign` runs, so a later edit that does
    not mention `project` — every field edit from the web form — must not blank it.
    """
    from projects.tests.factories import ProjectFactory

    admin = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    project = ProjectFactory()
    created = ScreeningService.create_screening(admin, {**_screening_payload(), "project": str(project.id)})

    ScreeningService.update_screening(admin, created["data"]["id"], {"name": "Amina Bello-Yusuf"})

    updated = MobilizerScreening.objects.get(id=created["data"]["id"])
    assert updated.name == "Amina Bello-Yusuf"
    assert updated.project_id == project.id


def test_discipline_filters_counts_and_exports_as_its_label():
    from django.core.management import call_command

    call_command("seed_option_lists", only=["disciplines"])
    captor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    p = _screening_payload()
    ScreeningService.create_screening(captor, p)
    ScreeningService.create_screening(captor, {**p, "name": "Pharm", "phone": "08099998888", "discipline": "pharmacy"})
    ScreeningService.create_screening(captor, {**p, "name": "Before v3", "phone": "08099997777", "discipline": ""})

    listed = ScreeningService.list_screenings(captor, {})
    assert listed["data"]["summary"]["by_discipline"] == {"Engineering": 1, "Pharmacy": 1, "Unspecified": 1}

    filtered = ScreeningService.list_screenings(captor, {"discipline": "pharmacy"})
    assert [r["name"] for r in filtered["data"]["results"]] == ["Pharm"]
    assert filtered["data"]["results"][0]["discipline"] == "pharmacy"

    headers, rows = ScreeningService.export_rows(captor, {})
    assert "Discipline" in headers
    assert {r["Name"]: r["Discipline"] for r in rows} == {"Amina Bello": "Engineering", "Pharm": "Pharmacy", "Before v3": ""}
