"""MobilizationDashboardService — approved-only aggregates, operational toggle,
geo scope, and provenance drill-down (W-DASH-010/040, W-NFR-006)."""

import pytest

from identity.services import assign_geo_scope
from identity.tests.factories import UserFactory
from mobilization.enums import DIPStatus, Level, PlanStatus, ResourceStatus
from mobilization.models import (
    ActionPlan,
    DIPlan,
    NeedPrioritization,
    NeedsAssessment,
    ResourceItem,
    ResourceMappingEntry,
)
from mobilization.services import MobilizationDashboardService as Dash
from mobilization.tests.factories import MobilizerScreeningFactory, StakeholderFactory
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory

pytestmark = pytest.mark.django_db


def _seed(project, community):
    # Stakeholders — one per quadrant.
    StakeholderFactory(community=community, influence_level=Level.HIGH, interest_level=Level.HIGH)
    StakeholderFactory(community=community, influence_level=Level.HIGH, interest_level=Level.LOW)
    StakeholderFactory(community=community, influence_level=Level.LOW, interest_level=Level.HIGH)
    StakeholderFactory(community=community, influence_level=Level.LOW, interest_level=Level.LOW)
    # Needs assessment + prioritization → community counts as assessed/prioritized.
    NeedsAssessment.objects.create(community=community, weightset_version=1)
    NeedPrioritization.objects.create(community=community, items=[])
    # Resources.
    entry = ResourceMappingEntry.objects.create(community=community)
    ResourceItem.objects.create(entry=entry, resource_type_name="Borehole", status=ResourceStatus.FUNCTIONAL)
    ResourceItem.objects.create(entry=entry, resource_type_name="Clinic", status=ResourceStatus.NON_FUNCTIONAL)
    # Plans — one FINAL, and (on a second community) DRAFT.
    ActionPlan.objects.create(community=community, status=PlanStatus.FINAL)
    # DIP — one approved.
    DIPlan.objects.create(project=project, round_type="ipd", year=2026, state=community.state, lga=community.lga, ward=community.ward, status=DIPStatus.APPROVED)


def test_project_summary_counts_approved_only():
    admin = UserFactory(is_superuser=True, is_staff=True)
    project = ProjectFactory()
    community = make_community(project=project)
    _seed(project, community)
    # A DRAFT plan on a second community + a submitted DIP — must be excluded by default.
    other = make_community(project=project, ward=WardFactory(), settlement_name="Other")
    ActionPlan.objects.create(community=other, status=PlanStatus.DRAFT)
    DIPlan.objects.create(project=project, round_type="ipd", year=2026, state=other.state, lga=other.lga, ward=other.ward, status=DIPStatus.SUBMITTED)
    MobilizerScreeningFactory()

    data = Dash.project_summary(admin, project.id)["data"]

    assert data["communities"] == {"assessed": 1, "prioritized": 1}
    assert data["stakeholders_by_quadrant"] == {
        "q1_key_players": 1,
        "q2_keep_satisfied": 1,
        "q3_keep_informed": 1,
        "q4_monitor": 1,
    }
    assert data["resources"] == {"functional": 1, "non_functional": 1}
    assert data["screening_total"] == 1
    # Approved-only: FINAL counted, DRAFT key absent entirely.
    assert data["plans_by_status"]["action"] == {"final": 1}
    assert data["dip_by_status"] == {"approved": 1}


def test_operational_toggle_adds_unreviewed_counts():
    admin = UserFactory(is_superuser=True, is_staff=True)
    project = ProjectFactory()
    community = make_community(project=project)
    _seed(project, community)
    other = make_community(project=project, ward=WardFactory(), settlement_name="Other")
    ActionPlan.objects.create(community=other, status=PlanStatus.DRAFT)
    DIPlan.objects.create(project=project, round_type="ipd", year=2026, state=other.state, lga=other.lga, ward=other.ward, status=DIPStatus.SUBMITTED)

    data = Dash.project_summary(admin, project.id, include_unreviewed=True)["data"]

    assert data["plans_by_status"]["action"] == {"final": 1, "draft": 1}
    assert data["dip_by_status"] == {"approved": 1, "submitted": 1, "draft": 0}


def test_geo_scope_limits_stakeholder_counts():
    project = ProjectFactory()
    in_scope = make_community(project=project)
    out_ward = WardFactory()
    out_scope = make_community(project=project, ward=out_ward, settlement_name="Out")
    StakeholderFactory(community=in_scope, influence_level=Level.HIGH, interest_level=Level.HIGH)
    StakeholderFactory(community=out_scope, influence_level=Level.HIGH, interest_level=Level.HIGH)

    scoped = UserFactory()
    assign_geo_scope(scoped, state_id=in_scope.state_id)

    data = Dash.project_summary(scoped, project.id)["data"]
    # Only the in-scope community's stakeholder is visible.
    assert data["stakeholders_by_quadrant"]["q1_key_players"] == 1


def test_provenance_returns_contributing_ids():
    admin = UserFactory(is_superuser=True, is_staff=True)
    project = ProjectFactory()
    community = make_community(project=project)
    s = StakeholderFactory(community=community, influence_level=Level.HIGH, interest_level=Level.HIGH)

    result = Dash.provenance(admin, project.id, "stakeholders.q1_key_players")
    assert result["success"] is True
    assert result["data"]["entity_type"] == "mobilization.Stakeholder"
    assert result["data"]["record_ids"] == [str(s.id)]
    assert result["data"]["count"] == 1


def test_provenance_unknown_widget_is_not_found():
    admin = UserFactory(is_superuser=True, is_staff=True)
    project = ProjectFactory()
    result = Dash.provenance(admin, project.id, "bogus.widget")
    assert result["success"] is False
    assert result["error_code"] == "NOT_FOUND"


def test_provenance_draft_bucket_requires_unreviewed_flag():
    admin = UserFactory(is_superuser=True, is_staff=True)
    project = ProjectFactory()
    # Without the flag → forbidden; with it → allowed.
    denied = Dash.provenance(admin, project.id, "plans.action.draft", include_unreviewed=False)
    assert denied["success"] is False
    assert denied["error_code"] == "FORBIDDEN"
    allowed = Dash.provenance(admin, project.id, "plans.action.draft", include_unreviewed=True)
    assert allowed["success"] is True
    assert allowed["data"]["entity_type"] == "mobilization.ActionPlan"


def test_date_window_narrows_counts():
    from datetime import date, timedelta

    from mobilization.models import Stakeholder

    admin = UserFactory(is_superuser=True, is_staff=True)
    project = ProjectFactory()
    community = make_community(project=project)
    old = StakeholderFactory(community=community, influence_level=Level.HIGH, interest_level=Level.HIGH)
    recent = StakeholderFactory(community=community, influence_level=Level.HIGH, interest_level=Level.HIGH)
    # Backdate one stakeholder well into the past (bypass auto_now_add via queryset update).
    Stakeholder.objects.filter(id=old.id).update(created_at="2020-01-01T00:00:00Z")

    cutoff = date.today() - timedelta(days=30)
    windowed = Dash.project_summary(admin, project.id, dates=(cutoff, None))["data"]
    assert windowed["stakeholders_by_quadrant"]["q1_key_players"] == 1  # only the recent one

    everything = Dash.project_summary(admin, project.id, dates=None)["data"]
    assert everything["stakeholders_by_quadrant"]["q1_key_players"] == 2

    # Provenance honours the same window.
    prov = Dash.provenance(admin, project.id, "stakeholders.q1_key_players", dates=(cutoff, None))
    assert prov["data"]["record_ids"] == [str(recent.id)]


def test_timeseries_buckets_by_interval():
    from mobilization.models import Stakeholder

    admin = UserFactory(is_superuser=True, is_staff=True)
    project = ProjectFactory()
    community = make_community(project=project)
    s1 = StakeholderFactory(community=community, influence_level=Level.HIGH, interest_level=Level.HIGH)
    s2 = StakeholderFactory(community=community, influence_level=Level.LOW, interest_level=Level.LOW)
    Stakeholder.objects.filter(id=s1.id).update(created_at="2026-01-10T00:00:00Z")
    Stakeholder.objects.filter(id=s2.id).update(created_at="2026-03-10T00:00:00Z")

    data = Dash.timeseries(admin, project.id, interval="month")["data"]
    assert data["interval"] == "month"
    months = {row["period"]: row["count"] for row in data["series"]["stakeholders"]}
    assert months.get("2026-01-01") == 1
    assert months.get("2026-03-01") == 1
