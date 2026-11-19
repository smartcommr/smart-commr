"""
Phase 58: the CoMM-R indicator snapshot — the document the DHIS2 middleware receives.

What matters: values are keyed on (indicator, month, LGA code, project, category);
"number of communities with …" counts a community once; only approved/finalized
records reach it (§7.5); and a pull is cut to the caller's project scope.
"""

import datetime as dt

import pytest
from django.utils import timezone

from identity.enums import Permission
from identity.tests.factories import UserFactory, assign_to_project, user_with_permissions
from mobilization.tests.factories import StakeholderFactory
from projects.tests.factories import make_community
from refdata.tests.factories import WardFactory
from reporting.enums import PaymentSheetStatus, ReportState, ReportTemplate
from reporting.indicators import BY_CODE, CATALOGUE_VERSION, INDICATORS
from reporting.models import PaymentRow, PaymentSheet, ReportInstance
from reporting.services import IndicatorService

pytestmark = pytest.mark.django_db

IN_OCT = timezone.make_aware(dt.datetime(2026, 10, 10, 12))
IN_SEP = timezone.make_aware(dt.datetime(2026, 9, 10, 12))


def _values(snapshot, code):
    return sorted((v["period"], v["org_unit"]["lga_code"], v["category"], v["value"]) for v in snapshot["values"] if v["indicator"] == code)


def _stakeholder(community, sex, when=IN_OCT):
    s = StakeholderFactory(community=community, sex=sex)
    type(s).objects.filter(pk=s.pk).update(created_at=when)
    return s


def test_the_catalogue_follows_the_framework_numbering():
    codes = [i.code for i in INDICATORS]
    assert codes == [f"CMR-IND-{n:02d}" for n in range(1, 31)]  # sheet v2: 1–30, no holes
    assert CATALOGUE_VERSION == "2"
    assert BY_CODE["CMR-IND-21"].name == "Number of children immunized"
    assert BY_CODE["CMR-IND-26"].name == "Number of activities tracked"  # was 21 in version 1
    assert BY_CODE["CMR-IND-30"].name == "Number of individuals paid during events"  # was 27
    assert BY_CODE["CMR-IND-12"].status == "gap"
    catalogue = IndicatorService.catalogue()
    assert {c["code"]: c["emitted"] for c in catalogue}["CMR-IND-12"] is False


def test_recent_periods_cross_the_year_boundary():
    assert IndicatorService.recent_periods(dt.date(2026, 1, 15)) == ["202601", "202512"]
    assert IndicatorService.recent_periods(dt.date(2026, 10, 26), months=3) == ["202610", "202609", "202608"]


def test_values_roll_up_to_lga_and_project_by_month_and_sex():
    ward = WardFactory()
    a = make_community(ward=ward, settlement_name="A")
    b = make_community(project=a.project, ward=WardFactory(lga=ward.lga), settlement_name="B")
    _stakeholder(a, "female")
    _stakeholder(b, "female")
    _stakeholder(b, "male", when=IN_SEP)
    snap = IndicatorService.snapshot(["202610", "202609"])
    lga = ward.lga.code
    assert _values(snap, "CMR-IND-15") == [("202609", lga, "male", 1), ("202610", lga, "female", 1), ("202610", lga, "female", 1)]
    values = [v for v in snap["values"] if v["indicator"] == "CMR-IND-15" and v["period"] == "202610"]
    assert {v["org_unit"]["name"] for v in values} == {"A", "B"}  # one value per settlement
    value = next(v for v in values if v["org_unit"]["name"] == "A")
    assert value["org_unit"] == {
        "level": "settlement",
        "code": f"{ward.code}/a",  # a typed settlement: ward code + normalized name
        "name": "A",
        "settlement_code": "",
        "ward_code": ward.code,
        "lga_code": lga,
        "state_code": ward.lga.state.code,
    }
    assert value["project"] == {"id": str(a.project_id), "name": a.project.name}
    assert snap["periods"] == ["202610", "202609"] and snap["complete"] is True
    assert snap["catalogue_version"] == CATALOGUE_VERSION and snap["period_type"] == "MONTHLY"
    assert snap["count"] == len(snap["values"])


def test_distinct_indicators_count_a_community_once_and_rates_send_both_terms():
    community = make_community(profile={"structures": [{"structure_type": "health_facilities", "functional": "yes"}, {"structure_type": "health_facilities", "functional": "no"}]})
    type(community).objects.filter(pk=community.pk).update(created_at=IN_OCT)
    snap = IndicatorService.snapshot(["202610"])
    lga = community.lga.code
    assert _values(snap, "CMR-IND-02") == [("202610", lga, "", 1)]
    assert _values(snap, "CMR-IND-06") == [("202610", lga, "existing", 2), ("202610", lga, "functional", 1)]


def test_only_approved_activity_reports_and_finalized_payees_count():
    community = make_community()
    for state in (ReportState.APPROVED, ReportState.IN_REVIEW):
        ReportInstance.objects.create(template=ReportTemplate.ACTIVITY, project=community.project, community=community, state=state, period_start=dt.date(2026, 10, 3), period_end=dt.date(2026, 10, 3))
    for status in (PaymentSheetStatus.FINALIZED, PaymentSheetStatus.DRAFT):
        sheet = PaymentSheet.objects.create(project=community.project, community_id=community.id, activity_title="Dialogue", activity_start=dt.date(2026, 10, 3), status=status)
        PaymentRow.objects.create(sheet=sheet, position=0, full_name="Aisha", sex="female", amount=1000)
        PaymentRow.objects.create(sheet=sheet, position=1, full_name="Musa", sex="male", amount=1000)
        PaymentRow.objects.create(sheet=sheet, position=2, full_name="Gone", sex="male", amount=1000, excluded=True)
    snap = IndicatorService.snapshot(["202610"])
    lga = community.lga.code
    assert _values(snap, "CMR-IND-29") == [("202610", lga, "", 1)]
    assert _values(snap, "CMR-IND-30") == [("202610", lga, "female", 1), ("202610", lga, "male", 1)]


def test_gap_indicators_are_never_emitted():
    make_community()
    snap = IndicatorService.snapshot(IndicatorService.recent_periods())
    assert not [v for v in snap["values"] if BY_CODE[v["indicator"]].status == "gap"]


@pytest.mark.project_scoped
def test_a_pull_is_gated_and_cut_to_the_callers_projects():
    mine, theirs = make_community(settlement_name="Mine"), make_community(settlement_name="Theirs")
    _stakeholder(mine, "female")
    _stakeholder(theirs, "female")
    reader = user_with_permissions(Permission.VIEW_DASHBOARDS)
    assign_to_project(reader, mine.project_id)
    result = IndicatorService.approved_snapshot(reader, "202610", "202610")
    assert result["success"], result
    assert {v["project"]["id"] for v in result["data"]["values"]} == {str(mine.project_id)}
    assert IndicatorService.approved_snapshot(UserFactory(), "202610", "202610")["error_code"] == "FORBIDDEN"


def test_pull_periods_are_validated_and_capped():
    reader = user_with_permissions(Permission.VIEW_DASHBOARDS)
    assert IndicatorService.approved_snapshot(reader, "2026-10", "202610")["error_code"] == "VALIDATION_ERROR"
    assert IndicatorService.approved_snapshot(reader, "202611", "202610")["error_code"] == "VALIDATION_ERROR"
    assert IndicatorService.approved_snapshot(reader, "202501", "202610")["error_code"] == "VALIDATION_ERROR"
    year = IndicatorService.approved_snapshot(reader, "202511", "202610")
    assert year["success"] and len(year["data"]["periods"]) == 12
    assert IndicatorService.approved_snapshot(reader, period_to="202603")["data"]["periods"] == ["202603"]
    assert len(IndicatorService.approved_snapshot(reader)["data"]["periods"]) == 2


# --------------------------------------------------------------------------- #
# Phase 60 — the middleware's metadata read, and the filtered pull
# --------------------------------------------------------------------------- #
def _option_list(code, *items):
    """The named list with exactly these `(code, active)` items — the seed may or may not
    have loaded it, so reuse it if present and add what is missing."""
    from refdata.tests.factories import OptionItemFactory, OptionListFactory

    model = OptionListFactory._meta.model
    option_list = model.objects.filter(code=code).first() or OptionListFactory(code=code)
    for n, (item, active) in enumerate(items):
        if not option_list.items.filter(code=item).exists():
            OptionItemFactory(option_list=option_list, code=item, active=active, sort_order=100 + n)
        else:
            option_list.items.filter(code=item).update(active=active)
    return option_list


def test_metadata_lists_every_code_a_value_can_carry():
    _option_list("sex", ("male", True), ("female", True))
    _option_list("school_status", ("functional", True), ("closed", False))
    community = make_community()
    reader = user_with_permissions(Permission.VIEW_DASHBOARDS)

    result = IndicatorService.metadata(reader)
    assert result["success"], result
    data = result["data"]
    assert data["catalogue_version"] == CATALOGUE_VERSION and data["period_type"] == "MONTHLY"
    by_code = {i["code"]: i for i in data["indicators"]}
    assert len(by_code) == 30

    assert [o["code"] for o in by_code["CMR-IND-02"]["category_options"]] == [""]
    assert [o["code"] for o in by_code["CMR-IND-06"]["category_options"]] == ["functional", "existing"]
    sex = [o["code"] for o in by_code["CMR-IND-15"]["category_options"]]
    assert {"male", "female"} <= set(sex) and sex[-1] == "unknown"
    assert by_code["CMR-IND-30"]["category_set"] == "sex"
    assert [o["code"] for o in by_code["CMR-IND-21"]["category_options"]] == ["in_house", "out_of_house"]
    school = {o["code"]: o["active"] for o in by_code["CMR-IND-10"]["category_options"]}
    assert school["functional"] is True and school["closed"] is False  # retired codes stay mappable
    assert data["category_sets"]["school_status"] == by_code["CMR-IND-10"]["category_options"]
    assert data["option_lists"]["school_status"]["name"]

    lga = community.lga
    assert {"code": lga.code, "name": lga.name_en, "state_code": lga.state.code} in data["org_units"]["lgas"]
    assert {"code": lga.state.code, "name": lga.state.name_en} in data["org_units"]["states"]
    assert str(community.project_id) in {p["id"] for p in data["projects"]}
    assert data["fingerprint"].startswith("sha256:")


def test_the_metadata_fingerprint_moves_only_when_the_reference_data_does():
    option_list = _option_list("water_sources", ("borehole", True))
    reader = user_with_permissions(Permission.VIEW_DASHBOARDS)
    first = IndicatorService.metadata(reader)["data"]["fingerprint"]
    assert IndicatorService.metadata(reader)["data"]["fingerprint"] == first
    _option_list(option_list.code, ("borehole", True), ("stream", True))
    assert IndicatorService.metadata(reader)["data"]["fingerprint"] != first


def test_metadata_is_gated():
    assert IndicatorService.metadata(UserFactory())["error_code"] == "FORBIDDEN"


@pytest.mark.project_scoped
def test_metadata_projects_are_the_callers():
    mine, theirs = make_community(settlement_name="Mine"), make_community(settlement_name="Theirs")
    reader = user_with_permissions(Permission.VIEW_DASHBOARDS)
    assign_to_project(reader, mine.project_id)
    projects = {p["id"] for p in IndicatorService.metadata(reader)["data"]["projects"]}
    assert str(mine.project_id) in projects and str(theirs.project_id) not in projects


def test_a_filtered_pull_narrows_the_values_and_is_not_complete():
    a = make_community(settlement_name="A")
    b = make_community(settlement_name="B")
    for community in (a, b):
        _stakeholder(community, "female")
    type(a).objects.filter(pk=a.pk).update(created_at=IN_OCT)
    reader = user_with_permissions(Permission.VIEW_DASHBOARDS)

    whole = IndicatorService.approved_snapshot(reader, "202610", "202610")["data"]
    assert whole["complete"] is True and "filters" not in whole
    assert {v["project"]["id"] for v in whole["values"]} == {str(a.project_id), str(b.project_id)}

    by_project = IndicatorService.approved_snapshot(reader, "202610", "202610", {"project": str(a.project_id)})["data"]
    assert by_project["complete"] is False and by_project["filters"]["project"] == str(a.project_id)
    assert {v["project"]["id"] for v in by_project["values"]} == {str(a.project_id)}

    by_indicator = IndicatorService.approved_snapshot(reader, "202610", "202610", {"indicator": "CMR-IND-15"})["data"]
    assert {v["indicator"] for v in by_indicator["values"]} == {"CMR-IND-15"}
    assert by_indicator["count"] == len(by_indicator["values"]) == 2

    by_lga = IndicatorService.approved_snapshot(reader, "202610", "202610", {"lga_code": b.lga.code, "indicator": ["CMR-IND-15"]})["data"]
    assert [v["org_unit"]["lga_code"] for v in by_lga["values"]] == [b.lga.code]
    by_ward = IndicatorService.approved_snapshot(reader, "202610", "202610", {"ward_code": a.ward.code, "indicator": "CMR-IND-15"})["data"]
    assert [v["org_unit"]["ward_code"] for v in by_ward["values"]] == [a.ward.code]
    by_state = IndicatorService.approved_snapshot(reader, "202610", "202610", {"state_code": a.lga.state.code})["data"]
    assert {v["org_unit"]["state_code"] for v in by_state["values"]} == {a.lga.state.code}

    unknown = IndicatorService.approved_snapshot(reader, "202610", "202610", {"indicator": "CMR-IND-15,CMR-IND-99"})
    assert unknown["error_code"] == "VALIDATION_ERROR" and "CMR-IND-99" in unknown["message"]


# --------------------------------------------------------------------------- #
# Phase 61 — catalogue v2: campaign indicators 21–25, values per settlement
# --------------------------------------------------------------------------- #
def _campaign_fact(fact, value, *, ward, settlement="Unguwar Rimi", project_id="", category="", day=dt.date(2026, 10, 3), ward_level=True):
    place = {
        "level": "ward" if ward_level else "lga",
        "code": ward.code if ward_level else ward.lga.code,
        "state_code": ward.lga.state.code,
        "lga_code": ward.lga.code,
        "ward_code": ward.code if ward_level else "",
        "settlement": settlement,
    }
    return {"fact": fact, "place": place, "project_id": project_id, "date": day, "category": category, "value": value}


def test_campaign_facts_become_indicators_21_to_25_on_the_days_settlement(monkeypatch):
    from monitoring.services import MonitoringIndicatorService
    from projects.tests.factories import ProjectFactory

    ward, project = WardFactory(), ProjectFactory()
    pid = str(project.id)
    facts = [
        _campaign_fact("children_immunized", 6, ward=ward, project_id=pid, category="in_house"),
        _campaign_fact("children_immunized", 3, ward=ward, project_id=pid, category="out_of_house"),
        _campaign_fact("children_immunized", 2, ward=ward, project_id=pid, category="in_house", settlement="  unguwar   RIMI "),  # same place, other spelling
        _campaign_fact("children_noncompliant", 4, ward=ward, project_id=pid),
        _campaign_fact("children_absent", 5, ward=ward, project_id=pid),
        _campaign_fact("children_absent_resolved", 2, ward=ward, project_id=pid),
        _campaign_fact("children_absent_pending", 3, ward=ward, project_id=pid),
    ]
    monkeypatch.setattr(MonitoringIndicatorService, "approved_campaign_facts", staticmethod(lambda a, b, requester=None: facts))

    snap = IndicatorService.snapshot(["202610"])
    got = {(v["indicator"], v["category"]): v["value"] for v in snap["values"]}
    assert got == {
        ("CMR-IND-21", "in_house"): 8,
        ("CMR-IND-21", "out_of_house"): 3,
        ("CMR-IND-22", ""): 4,
        ("CMR-IND-23", ""): 5,
        ("CMR-IND-24", ""): 2,
        ("CMR-IND-25", ""): 3,
    }
    value = snap["values"][0]
    assert value["project"] == {"id": pid, "name": project.name}
    assert value["org_unit"] == {
        "level": "settlement",
        "code": f"{ward.code}/unguwar rimi",
        "name": "Unguwar Rimi",
        "settlement_code": "",
        "ward_code": ward.code,
        "lga_code": ward.lga.code,
        "state_code": ward.lga.state.code,
    }


def test_a_registered_settlement_is_keyed_on_its_permanent_code(monkeypatch):
    from monitoring.services import MonitoringIndicatorService
    from refdata.tests.factories import SettlementFactory

    ward = WardFactory()
    SettlementFactory(ward=ward, code="MLOS-985252", name_en="Unguwar Rimi")
    community = make_community(ward=ward, settlement_name="unguwar rimi")  # typed, never linked
    _stakeholder(community, "female")
    monkeypatch.setattr(MonitoringIndicatorService, "approved_campaign_facts", staticmethod(lambda a, b, requester=None: [_campaign_fact("children_absent", 5, ward=ward)]))

    snap = IndicatorService.snapshot(["202610"])
    units = {v["indicator"]: v["org_unit"] for v in snap["values"]}
    # The typed community and the campaign day resolve to the registry's code — one place.
    assert units["CMR-IND-15"]["code"] == units["CMR-IND-23"]["code"] == "MLOS-985252"
    assert units["CMR-IND-15"]["settlement_code"] == "MLOS-985252"


def test_a_campaign_day_above_ward_level_publishes_at_its_lga(monkeypatch):
    from monitoring.services import MonitoringIndicatorService

    ward = WardFactory()
    monkeypatch.setattr(MonitoringIndicatorService, "approved_campaign_facts", staticmethod(lambda a, b, requester=None: [_campaign_fact("children_absent", 5, ward=ward, ward_level=False)]))
    (value,) = IndicatorService.snapshot(["202610"])["values"]
    assert value["org_unit"]["level"] == "lga" and value["org_unit"]["code"] == ward.lga.code


def test_metadata_lists_wards_and_the_settlements_values_will_carry():
    from refdata.tests.factories import SettlementFactory

    ward = WardFactory()
    SettlementFactory(ward=ward, code="MLOS-1", name_en="Registered")
    make_community(ward=ward, settlement_name="Registered")
    make_community(ward=ward, settlement_name="Typed Only")
    reader = user_with_permissions(Permission.VIEW_DASHBOARDS)

    units = IndicatorService.metadata(reader)["data"]["org_units"]
    assert {"code": ward.code, "name": ward.name_en, "lga_code": ward.lga.code} in units["wards"]
    codes = {s["code"] for s in units["settlements"]}
    assert codes == {"MLOS-1", f"{ward.code}/typed only"}
    assert next(s for s in units["settlements"] if s["code"] == "MLOS-1")["settlement_code"] == "MLOS-1"
