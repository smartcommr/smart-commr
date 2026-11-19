"""Phase 58: monitoring's facts for the CoMM-R indicator push."""

import datetime as dt

import pytest

from monitoring.enums import IndicatorFact
from monitoring.models import AttendanceSession, ImplementationTracker, SupervisionVisit
from monitoring.services import MonitoringIndicatorService
from projects.tests.factories import make_community

pytestmark = pytest.mark.django_db

OCT = (dt.date(2026, 10, 1), dt.date(2026, 10, 31))


def _facts(**kwargs):
    return sorted(f["fact"] for f in MonitoringIndicatorService.approved_facts(*OCT, **kwargs))


def test_meetings_tracker_rows_and_visits_are_counted_in_their_month():
    community = make_community()
    AttendanceSession.objects.create(community=community, project=community.project, activity_title="Dialogue", activity_start=dt.date(2026, 10, 8))
    AttendanceSession.objects.create(community=community, project=community.project, activity_title="Last month", activity_start=dt.date(2026, 9, 8))
    # No community → nowhere to put it on an org unit.
    AttendanceSession.objects.create(community=None, project=community.project, activity_title="Floating", activity_start=dt.date(2026, 10, 8))
    ImplementationTracker.objects.create(
        community=community,
        rows=[
            {"activity": "A", "start_date": "2026-10-01", "end_date": "2026-10-20", "status": "completed"},
            {"activity": "B", "start_date": "2026-10-15", "status": "ongoing"},
            {"activity": "C", "start_date": "2026-09-20", "end_date": "2026-10-02", "status": "completed"},
            {"activity": "D", "start_date": "not a date"},
        ],
    )
    SupervisionVisit.objects.create(community=community, project=community.project, visit_date=dt.date(2026, 10, 12))
    assert _facts() == sorted(
        [
            IndicatorFact.COMMUNITY_MEETING,
            IndicatorFact.ACTIVITY_TRACKED,
            IndicatorFact.ACTIVITY_TRACKED,
            IndicatorFact.ACTIVITY_COMPLETED,
            IndicatorFact.ACTIVITY_COMPLETED,
            IndicatorFact.SUPERVISION_VISIT,
        ]
    )
    assert _facts(community_ids=set()) == []
