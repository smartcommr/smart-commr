"""
The Monitoring + campaign-execution half of the demo instance (Phase 25).

    python manage.py seed_demo_monitoring --project <uuid>

Normally invoked by `seed_demo`, which owns the demo project and calls this at the
end. It is a separate command rather than more code inside `seed_demo` for the
reason the whole codebase is arranged this way: `mobilization` sits *below*
`monitoring`, so the mobilization command cannot touch these tables (W-BE-001).
`call_command` is a runtime dispatch, not an import — each app seeds what it owns,
and the boundary survives a piece of dev tooling.

What it lays down, all of it review-gated content that a real instance could only
reach through capture → sync → approve:

  * MON-01 implementation tracker per community, some rows progressed;
  * MON-03 transition tracker on the first community;
  * MON-02 supervision visits with findings and follow-ups;
  * MON-04 attendance sessions (the source REP-03 payment sheets draw from);
  * MON-05 dissemination checklist for the project;
  * REP-07 tally + REP-06 non-compliance against real approved DIP days, so the
    campaign dashboard and the public aggregates have something to show.
"""

import datetime as dt

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from mobilization.services import DIPService
from projects.services import CommunityService

from monitoring.models import NonComplianceRecord, TallySheet
from monitoring.services import (
    AttendanceService,
    DisseminationChecklistService,
    ImplementationTrackerService,
    SupervisionVisitService,
    TransitionTrackerService,
    materialize_noncompliance,
    materialize_tally,
)

ATTENDEES = [
    ("Amina Bello", "female", "08031234567", "Ward Development Committee"),
    ("Sani Abubakar", "male", "08039876543", "Traditional leader"),
    ("Hauwa Musa", "female", "08037654321", "Women's group"),
    ("Ibrahim Danjuma", "male", "08031112233", "Youth group"),
]


class _SeedSubmission:
    """The materializer contract (id, payload, project_id, community_id, created_by).

    REP-06/07 rows have exactly one writer — the materializer that runs when a
    submission is approved (§7.5) — so the demo goes through it too. Seeding those
    tables directly would be the one place in the codebase where a tally exists
    without an approval behind it.
    """

    def __init__(self, payload, *, project_id, created_by):
        from common.mixins import uuid7

        self.id = uuid7()
        self.payload = payload
        self.project_id = project_id
        self.community_id = None
        self.created_by = created_by


class Command(BaseCommand):
    help = "Seed Monitoring (MON-01..05) and campaign-execution demo data for a project."

    def add_arguments(self, parser):
        parser.add_argument("--project", required=True, help="project id to attach the data to")
        parser.add_argument("--email", default="demo@commr.local", help="the demo user to attribute records to")
        parser.add_argument("--purge", action="store_true", help="delete this project's monitoring/campaign rows and exit (used by seed_demo's reset)")

    @transaction.atomic
    def handle(self, *args, **options):
        from django.contrib.auth import get_user_model

        if options["purge"]:
            self._purge(options["project"])
            return

        actor = get_user_model().objects.filter(email=options["email"]).first()
        if actor is None:
            self.stderr.write(self.style.ERROR(f"No user {options['email']} — run `python manage.py seed_demo` first."))
            return
        project_id = options["project"]

        communities = CommunityService.list_communities(actor, project_id=project_id)["data"]
        if not communities:
            self.stderr.write(self.style.ERROR("That project has no communities; nothing to monitor."))
            return

        counts = {
            "trackers": self._trackers(actor, communities),
            "visits": self._visits(actor, communities),
            "sessions": self._attendance(actor, project_id, communities),
            "checklists": self._dissemination(actor, project_id),
            "tallies": self._campaign(actor, project_id),
        }
        self.stdout.write(self.style.SUCCESS("  monitoring: " + " · ".join(f"{value} {name}" for name, value in counts.items())))

    def _purge(self, project_id) -> None:
        """Remove this project's campaign rows so the DIP days they executed against
        can be deleted.

        `TallySheet.dip_day` is `PROTECT` on purpose — a plan a team has already
        executed must not vanish under the record of it (W-REP-007) — which means the
        demo project cannot be torn down until its tallies are gone. `seed_demo`
        cannot do this itself: it lives a layer below these tables, so it asks the app
        that owns them.
        """
        removed = NonComplianceRecord.objects.filter(project_id=project_id).delete()[0]
        removed += TallySheet.objects.filter(project_id=project_id).delete()[0]
        if removed:
            self.stdout.write(f"  purged {removed} campaign rows")

    # -- MON-01 / MON-03 ---------------------------------------------------- #
    def _trackers(self, actor, communities) -> int:
        created = 0
        for index, community in enumerate(communities[:4]):
            result = ImplementationTrackerService.create(actor, community["id"], {"activity_location": community["settlement_name"]})
            if not result["success"]:
                continue
            created += 1
            tracker = result["data"]
            # Progress a couple of rows so the dashboard is not a wall of "planned".
            for offset, row in enumerate(tracker.get("rows", [])[:3]):
                ImplementationTrackerService.patch_row(
                    actor,
                    community["id"],
                    row["row_id"],
                    row["row_version"],
                    {
                        "status": ["completed", "ongoing", "planned"][offset % 3],
                        "start_date": str((timezone.now() - dt.timedelta(days=30 - offset * 7)).date()),
                        "comments": "Progress recorded during the weekly review." if offset == 0 else "",
                    },
                )
            if index == 0:
                TransitionTrackerService.create(actor, community["id"], {"organization_name": "eHealth Africa"})
        return created

    # -- MON-02 ------------------------------------------------------------- #
    def _visits(self, actor, communities) -> int:
        created = 0
        for index, community in enumerate(communities[:3]):
            visit = SupervisionVisitService.create(
                actor,
                community["id"],
                {
                    "visit_date": str((timezone.now() - dt.timedelta(days=14 * (index + 1))).date()),
                    "supervisors": "A. Bello, M. Yusuf",
                    "general_comments": "Mobilizers active; follow-up agreed with the ward head.",
                    "focus_areas": [
                        {"area": "community_mobilization_process", "status": "done", "observations": "House-to-house coverage on track."},
                        {"area": "challenges_encountered", "status": "not_done", "observations": "Two settlements unreached during market day.", "follow_up_action": "Reschedule to a non-market day."},
                        {"area": "community_feedback_captured", "status": "done", "observations": "Caregivers asked for earlier session times."},
                    ],
                },
            )
            if visit["success"]:
                created += 1
        return created

    # -- MON-04 ------------------------------------------------------------- #
    def _attendance(self, actor, project_id, communities) -> int:
        created = 0
        for index, community in enumerate(communities[:3]):
            start = timezone.now() - dt.timedelta(days=7 * (index + 1))
            session = AttendanceService.create(
                actor,
                {
                    "community": community["id"],
                    "project": project_id,
                    "activity_title": ["Ward stakeholder dialogue", "Caregiver sensitization", "Town announcer briefing"][index],
                    "activity_location": community["settlement_name"],
                    "activity_start": str(start.date()),
                    "attendees": [{"full_name": name, "sex": sex, "phone": phone, "organization": org, "signature_present": True} for name, sex, phone, org in ATTENDEES[: 3 + index]],
                },
            )
            if session["success"]:
                created += 1
        return created

    # -- MON-05 ------------------------------------------------------------- #
    def _dissemination(self, actor, project_id) -> int:
        result = DisseminationChecklistService.create(actor, {"project": project_id, "organization_name": "eHealth Africa"})
        return 1 if result["success"] else 0

    # -- REP-06 / REP-07 ---------------------------------------------------- #
    def _campaign(self, actor, project_id) -> int:
        """Approved tallies against real DIP days, through the materializer."""
        days = DIPService.execution_days_for_project(actor, project_id)
        if not days:
            return 0
        created = 0
        for index, day in enumerate(days[:3]):
            households = [{"n": n + 1, "children_u5": 3 + (n % 3), "children_immunized": 3 + (n % 3) - (1 if n % 5 == 0 else 0)} for n in range(12 + index * 4)]
            materialize_tally(
                _SeedSubmission(
                    {
                        "dip_day": day["dip_day"],
                        "implementation_date": day["day_date"],
                        "households": households,
                        "out_of_house": {"streets": 3, "schools": 2, "water_points": 1},
                        "zero_dose": {"months_0_11": 2, "months_12_59": 1},
                        "surveillance": {"afp_cases_seen": 0, "guinea_worm_seen": False},
                        "vaccine_accountability": [{"vaccine": "nopv2", "vials_received": 20, "vials_used": 14, "vials_returned": 5}],
                        "supervisor_visits": [{"household_at_meet": 4, "household_at_leave": 11, "supervisor_name": "M. Yusuf", "time": "11:20"}],
                    },
                    project_id=project_id,
                    created_by=actor,
                )
            )
            materialize_noncompliance(
                _SeedSubmission(
                    {
                        "dip_day": day["dip_day"],
                        "implementation_date": day["day_date"],
                        "rows": [
                            {
                                "household_number": "07",
                                "head_name": "Bala Idris",
                                "children_absent_count": 2,
                                "reason_code": "travelled",
                                "revisited": "yes",
                                "revisit_date": day["day_date"],
                                "children_immunized_on_revisit": 2,
                            },
                            {"household_number": "19", "head_name": "Zainab Sule", "children_noncompliant_count": 1, "reason_code": "refusal", "revisited": "no", "who_intervened": "Ward head"},
                        ],
                    },
                    project_id=project_id,
                    created_by=actor,
                )
            )
            created += 1
        return created
