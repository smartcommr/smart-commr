"""
The Reporting half of the demo instance (Phase 25).

    python manage.py seed_demo_reporting --project <uuid>

Invoked by `seed_demo` after the Monitoring seeder, for the same layering reason:
`reporting` sits above `mobilization`, so the mobilization command cannot write
these tables (W-BE-001) — but it can dispatch to this one.

It produces one of each thing a manager would recognize on a fresh instance:

  * a **weekly report (REP-01)** carried all the way to `approved`, so the official
    pool, the PDF export and the public `facts:read` surface all have real content.
    The facts document is built by the ordinary builder from the Monitoring data
    seeded just before it — nothing here writes a fact by hand;
  * a **drafting** weekly report for the following week, so the Studio shows the
    pipeline behind the pool rather than only finished work;
  * a **payment sheet (REP-03)** drawn from a seeded attendance session, left in
    `draft` — finalizing is a finance decision, and a demo should not pretend one
    was made;
  * three **field reports** (REP-01 weekly, REP-02 monthly, REP-05 activity) pushed
    the way a handset pushes them — through `WorkflowService.create_submission` as
    `field@commr.local` — so the Field Reports list, the Studio review of a
    worker's own words, and the bulk Word export all have real rows. The weekly one
    is carried to `approved` (the export gate is approved-only, W-REP-010).
"""

import datetime as dt

from django.core.management.base import BaseCommand
from django.utils import timezone

from monitoring.services import AttendanceService

from reporting.enums import ReportState
from reporting.services import PaymentService, ReportService


FIELD_EMAIL = "field@commr.local"
FIELD_DEVICE = "seed-handset-field-reports"
# A second officer, so an officer-scoped roll-up (W-REP-012) has someone to narrow to.
SECOND_FIELD_EMAIL = "field2@commr.local"

#: The activity reports the field files over the last month (phase 38): a spread across
#: communities, weeks, officers, statuses and budgets, so a weekly or monthly roll-up
#: generated over any scope has real figures to sum. `weeks_ago`/`weekday` place the
#: activity relative to the current ISO week; `officer` 0 is Amina Yusuf, 1 is Bala Sule;
#: `approve=False` leaves one in review so the create dialog's "still in review" shows.
ACTIVITY_ROSTER = (
    {
        "community": 0,
        "officer": 0,
        "weeks_ago": 4,
        "weekday": 1,
        "title": "Caregiver dialogue at the primary school",
        "status": "completed",
        "budgeted": 30000,
        "spent": 28500,
        "gesi": (14, 22, 1, 2),
        "intro": "A morning dialogue with caregivers on the campaign dates.",
        "results": "Caregivers agreed to bring children on the first day.",
        "challenges": "Late start because the hall was double-booked.",
    },
    {
        "community": 1,
        "officer": 0,
        "weeks_ago": 4,
        "weekday": 3,
        "title": "Ward development committee briefing",
        "status": "completed",
        "budgeted": 15000,
        "spent": 15000,
        "gesi": (9, 4, 0, 0),
        "intro": "Briefed the committee on team routes and dates.",
        "results": "The committee named two volunteers per route.",
        "challenges": "The chair arrived an hour late.",
    },
    {
        "community": 2,
        "officer": 1,
        "weeks_ago": 3,
        "weekday": 2,
        "title": "Market-day sensitisation",
        "status": "completed",
        "budgeted": 25000,
        "spent": 23000,
        "gesi": (30, 41, 2, 1),
        "intro": "Megaphone announcements and a stall at the weekly market.",
        "results": "Reached traders from four neighbouring settlements.",
        "challenges": "Noise made the question session hard to hear.",
    },
    {
        "community": 0,
        "officer": 1,
        "weeks_ago": 3,
        "weekday": 4,
        "title": "Religious leaders' meeting",
        "status": "completed",
        "budgeted": 20000,
        "spent": 18000,
        "gesi": (12, 0, 1, 0),
        "intro": "Met the imam and the pastor together at the district head's house.",
        "results": "Both agreed to announce the campaign at Friday and Sunday services.",
        "challenges": "None worth recording.",
    },
    {
        "community": 3,
        "officer": 0,
        "weeks_ago": 2,
        "weekday": 1,
        "title": "Compound-to-compound sensitisation",
        "status": "completed",
        "budgeted": 40000,
        "spent": 39500,
        "gesi": (25, 48, 2, 3),
        "intro": "Two teams walked every compound on the eastern side.",
        "results": "Every compound visited; twelve non-compliant households noted for revisit.",
        "challenges": "Two compounds locked; revisited in the evening.",
    },
    {
        "community": 4,
        "officer": 1,
        "weeks_ago": 2,
        "weekday": 3,
        "title": "Youth football-pitch outreach",
        "status": "completed",
        "budgeted": 18000,
        "spent": 17200,
        "gesi": (46, 9, 1, 0),
        "intro": "A talk at half-time of the youth league match.",
        "results": "Young fathers asked where the fixed post would be.",
        "challenges": "Short attention span; kept it to ten minutes.",
    },
    {
        "community": 1,
        "officer": 0,
        "weeks_ago": 1,
        "weekday": 2,
        "title": "Caregiver health workshop",
        "status": "completed",
        "budgeted": 35000,
        "spent": 34000,
        "gesi": (6, 27, 0, 1),
        "intro": "A half-day workshop on the vaccination schedule with the PHC nurse.",
        "results": "Caregivers can now name the campaign dates and the fixed post.",
        "challenges": "Market day reduced attendance.",
    },
    {
        "community": 2,
        "officer": 1,
        "weeks_ago": 1,
        "weekday": 4,
        "title": "Revisit of non-compliant households",
        "status": "ongoing",
        "budgeted": 12000,
        "spent": 8000,
        "gesi": (7, 11, 0, 1),
        "intro": "Revisits to the households noted during the compound walk.",
        "results": "Eight of twelve households agreed; four still pending.",
        "challenges": "Two household heads travelling; return dates unknown.",
    },
    {
        "community": 3,
        "officer": 0,
        "weeks_ago": 0,
        "weekday": 1,
        "title": "Traditional leader's endorsement event",
        "status": "completed",
        "budgeted": 50000,
        "spent": 47000,
        "gesi": (58, 64, 3, 2),
        "intro": "The district head endorsed the campaign publicly at the palace.",
        "results": "Announced at the palace and carried by the town crier.",
        "challenges": "Seating ran out; many stood.",
        "approve": False,
    },
)


def _week_containing(day: dt.date) -> tuple:
    """(Monday, Sunday) of that day's ISO week — the weekly report's cadence
    (per project per week, ADD-REP Open Item 2)."""
    monday = day - dt.timedelta(days=day.isoweekday() - 1)
    return monday, monday + dt.timedelta(days=6)


class Command(BaseCommand):
    help = "Seed an approved weekly report, a draft one, and a payment sheet for a project."

    def add_arguments(self, parser):
        parser.add_argument("--project", required=True, help="project id to report on")
        parser.add_argument("--email", default="demo@commr.local", help="the demo user to attribute records to")
        parser.add_argument("--purge", action="store_true", help="delete this project's reports and payment sheets and exit (used by seed_demo's reset)")
        parser.add_argument(
            "--field-only", action="store_true", help="file only the field reports (skips the web weekly/monthly and the payment sheet); safe to re-run — titles already present are skipped"
        )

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

        # Field reports first (phase 38): the generated weekly rolls up the week's
        # approved activity reports, so the activity report must exist and be
        # approved before the weekly's facts are built.
        field = self._field_reports(actor, project_id)
        if options["field_only"]:
            self.stdout.write(self.style.SUCCESS(f"  reporting: {field} field reports"))
            return
        approved = self._weekly(actor, project_id, weeks_ago=1, approve=True)
        drafting = self._weekly(actor, project_id, weeks_ago=0, approve=False)
        sheets = self._payment_sheet(actor, project_id)

        summary = [f"{int(approved)} approved weekly", f"{int(drafting)} draft weekly", f"{sheets} payment sheet", f"{field} field reports"]
        self.stdout.write(self.style.SUCCESS("  reporting: " + " · ".join(summary)))

    def _purge(self, project_id) -> None:
        """Drop this project's reports and payment sheets before a rebuild.

        `ReportInstance.project` cascades, but `PaymentSheet.project` is SET_NULL —
        deleting the demo project would orphan its sheets rather than remove them, so
        every re-seed left another set behind. Found by the e2e suite, which met six
        identical "Ward stakeholder dialogue" sheets on a supposedly idempotent demo.
        """
        from reporting.models import PaymentSheet, ReportInstance
        from workflow.services import purge_device_submissions

        removed = PaymentSheet.objects.filter(project_id=project_id).delete()[0]
        removed += ReportInstance.objects.filter(project_id=project_id).delete()[0]
        # The seeded handset's records go too, or the next run's field reports would
        # sit beside orphaned submissions nobody can review.
        removed += purge_device_submissions(FIELD_DEVICE, project_id=project_id)
        if removed:
            self.stdout.write(f"  purged {removed} reporting rows")

    def _weekly(self, actor, project_id, *, weeks_ago: int, approve: bool) -> bool:
        """One REP-01 instance, carried as far as `approve` asks. Returns whether it
        got there — a seeder that reports success it did not achieve is worse than
        one that fails loudly."""
        start, end = _week_containing((timezone.now() - dt.timedelta(weeks=weeks_ago)).date())
        created = ReportService.create_report(actor, "weekly", {"project": str(project_id), "period_start": str(start), "period_end": str(end)})
        if not created["success"]:
            self.stderr.write(self.style.WARNING(f"  weekly report not created: {created['message']}"))
            return False
        report = created["data"]

        # `create_report` hands the facts build to Celery. Whether a worker is up is
        # not something a seed command may depend on, and "still assembling" would
        # block the submit below — so run the build here, synchronously. It is the
        # same service entry point the worker calls.
        built = ReportService.run_facts_build(report["id"])
        if not built.get("success"):
            self.stderr.write(self.style.WARNING(f"  facts build failed: {built.get('message')}"))
            return False

        # A little prose, so the PDF and the official pool are not blank pages. Written
        # by "the demo manager": `ai_drafted` stays false — nothing here pretends a
        # model wrote it (P-ADR-006 provenance).
        ReportService.update_report(
            actor,
            report["id"],
            {
                "prepared_by": "Demo Programme Manager",
                "sections": {
                    "summary": {"text": "<p>Mobilization continued across the demo settlements. House-to-house teams completed their planned days and the ward committee met as scheduled.</p>"},
                    "challenges": {"text": "<p>Two settlements were unreachable on market day; the visits were rescheduled.</p>"},
                    "next_steps": {"text": "<p>Complete the outstanding revisits and prepare the next round's microplan.</p>"},
                },
            },
            template="weekly",
        )

        if not approve:
            return True

        submitted = ReportService.submit_for_review(actor, report["id"], template="weekly")
        if not submitted["success"]:
            self.stderr.write(self.style.WARNING(f"  weekly report not submitted: {submitted['message']}"))
            return False
        signed = ReportService.approve(actor, report["id"], template="weekly", signatory={"name": "Demo Programme Manager", "role": "Programme Manager"})
        if not signed["success"]:
            # Most likely an open numeric flag — say so rather than leaving a mystery.
            self.stderr.write(self.style.WARNING(f"  weekly report not approved: {signed['message']}"))
            return False
        if signed["data"]["state"] != ReportState.APPROVED:
            self.stderr.write(self.style.WARNING("  weekly report has sign-off gates still open."))
            return False
        return True

    def _payment_sheet(self, actor, project_id) -> int:
        """REP-03 from a seeded MON-04 session — the only source a sheet may draw from."""
        sessions = AttendanceService.committed_sessions(actor, project_id=project_id)
        options = sessions.get("data") if isinstance(sessions, dict) else sessions
        if not options:
            return 0
        session = options[0]
        created = PaymentService.create_from_session(
            actor,
            {"attendance_session": session["id"]},
        )
        if not created["success"]:
            self.stderr.write(self.style.WARNING(f"  payment sheet not created: {created['message']}"))
            return 0
        return 1

    # ------------------------------------------------------------------ field --- #
    def _field_reports(self, actor, project_id) -> int:
        """REP-01/02/05 as a handset files them (W-REP-008): through the sync path's
        service, as a field user assigned to the project, so every gate a real push
        meets is met here too. Returns how many landed."""
        import uuid

        from django.contrib.auth import get_user_model
        from django.core.management import call_command

        from forms_engine.services import FormsEngineService
        from identity.services import assign_geo_scope
        from projects.services import CommunityService
        from reporting.models import ReportInstance
        from workflow.services import WorkflowService

        if not FormsEngineService.has_published("rep01_weekly", 1):
            # A handset push validates against the published document; the demo's
            # own push must meet the same gate, so publish the tool documents first.
            call_command("seed_form_schemas", verbosity=0)

        User = get_user_model()

        def officer(email, first, last):
            user = User.objects.filter(email=email).first()
            if user is None:
                user = User.objects.create_user(email=email, password="demo-field-2026", first_name=first, last_name=last, is_active=True)
            if not user.geo_scopes.filter(project_id=project_id).exists():
                assign_geo_scope(user, project_id=project_id)
            return user

        worker = officer(FIELD_EMAIL, "Amina", "Yusuf")
        officers = [worker, officer(SECOND_FIELD_EMAIL, "Bala", "Sule")]

        communities = CommunityService.list_communities(actor, project_id=str(project_id)).get("data") or []
        # Prefer the named demo settlements over whatever sorts first (an instance can
        # carry hundreds of e2e fixtures), so the roll-ups read like a real project.
        communities = sorted(communities, key=lambda c: (not c["settlement_name"].startswith("Demo"), c["settlement_name"]))
        community = communities[0] if communities else None
        week_start, week_end = _week_containing((timezone.now() - dt.timedelta(weeks=1)).date())
        month = (timezone.now().date().replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")

        records = [
            (
                "rep01_weekly",
                None,
                {
                    "period": {"start": str(week_start), "end": str(week_end)},
                    "locations_covered": ", ".join(c["settlement_name"] for c in communities[:3]) or "Demo settlements",
                    "summary_of_activities": "Held two community dialogues and supported the ward committee meeting.\nVisited the primary health centre with the WDC chair.",
                    "planned_target": "Two dialogues and one committee meeting.",
                    "target_achieved": "Both dialogues held; the committee met on Thursday.",
                    "community_feedback": "Caregivers asked for weekend sessions.",
                    "successes": "The traditional leader endorsed the campaign publicly.",
                    "mov": "Attendance sheets for both dialogues; committee minutes.",
                    "challenges": "Rain delayed the second dialogue by a day.",
                    "recommendations_next_week": "Schedule a weekend session.",
                },
            ),
            (
                "rep02_monthly",
                community,
                {
                    "basic_info": {
                        "reporting_month": month,
                        "location": community["settlement_name"] if community else "Project-wide",
                        "prepared_by_name": "Amina Yusuf",
                        "prepared_by_role": "Community Mobilizer",
                    },
                    "introduction": "The month focused on the campaign lead-up and committee strengthening.",
                    "activities": [
                        {"activity": "Caregiver health workshop", "date": f"{month}-12", "location": "Ward hall", "participants": 34, "description": "Session on the vaccination schedule."},
                    ],
                    "program_performance": [{"indicator": "Caregivers reached", "target": "40", "achieved": "34"}],
                    "program_performance_notes": "Slightly under target because of the market-day clash.",
                    "outcomes": "Caregivers can now name the campaign dates.",
                    "challenges": "Market days reduce attendance.",
                    "lessons_learned": "Schedule around market days.",
                    "recommendations_next_steps": "Add a Saturday session next month.",
                    "photos_materials": "Photos of the workshop; the attendance sheet.",
                    "sign_off": {"name": "Amina Yusuf", "role": "Community Mobilizer", "date": str(timezone.now().date())},
                },
            ),
        ]
        if community:
            records.append(
                (
                    "rep05_activity",
                    community,
                    {
                        "community": community["id"],
                        "activity_source_kind": "unplanned",
                        "activity_title": "Emergency town-hall on vaccine rumours",
                        "start_date": str(week_start + dt.timedelta(days=2)),
                        "end_date": str(week_start + dt.timedelta(days=2)),
                        "amount_budgeted": 45000,
                        "amount_spent": 41000,
                        "activity_status": "completed",
                        "intro_overview": "A one-day town-hall called after rumours spread at the market.",
                        "activity_brief": "Objective: answer caregivers' questions with the PHC in-charge present.",
                        "results_accomplishments": "Rumours addressed; three households agreed to revisits.",
                        "challenges_mitigation": "Loudspeaker failed; the imam lent the mosque's.",
                        "lessons_recommendations": "Keep a spare loudspeaker on the team.",
                        "gesi": {"non_disability_male": 20, "non_disability_female": 31, "disability_male": 1, "disability_female": 2, "total": 54},
                        "unintended_outcomes": "The market association asked for a monthly slot.",
                        "next_steps": [{"activity": "Revisit the three households", "dri": "Team lead", "timeline": "Next week"}],
                    },
                )
            )

        existing_titles = set(ReportInstance.objects.filter(project_id=project_id).values_list("title", flat=True))
        records = [(t, c, p) for t, c, p in records if t != "rep05_activity" or p["activity_title"] not in existing_titles]
        landed = 0
        first_weekly = None
        to_approve = []
        for tool_code, comm, payload in records:
            result = WorkflowService.create_submission(
                worker,
                {
                    "device_id": FIELD_DEVICE,
                    "client_uuid": uuid.uuid4(),
                    "tool_code": tool_code,
                    "form_version": 1,
                    "payload": payload,
                    "project": str(project_id),
                    "community": comm["id"] if comm else None,
                    "captured_at": timezone.now(),
                },
            )
            if not result["success"]:
                self.stderr.write(self.style.WARNING(f"  {tool_code} not accepted: {result['message']}"))
                continue
            landed += 1
            report = ReportInstance.objects.filter(submission_id=result["data"]["id"]).first()
            if report is not None:
                # The ingest hook dispatches the build on commit; a seed command is its
                # own transaction, so build now (the `_weekly` reasoning).
                ReportService.run_facts_build(report.id)
                if tool_code == "rep01_weekly":
                    first_weekly = report
                # The activity report is approved too: it is what the generated weekly
                # and monthly roll up (phase 38), and the export gate is approved-only.
                if tool_code == "rep05_activity":
                    to_approve.append(("activity", report))

        if first_weekly is not None:
            to_approve.append(("weekly", first_weekly))
        for template, report in to_approve:
            signed = ReportService.approve(actor, report.id, template=template, signatory={"name": "Demo Programme Manager", "role": "Programme Manager"})
            if not signed["success"]:
                self.stderr.write(self.style.WARNING(f"  field {template} report not approved: {signed['message']}"))
        landed += self._activity_roster(actor, project_id, officers, communities, existing_titles)
        return landed

    def _activity_roster(self, actor, project_id, officers, communities, existing_titles) -> int:
        """The month of activity reports the roll-ups are generated from (phase 38):
        `ACTIVITY_ROSTER` filed by two officers across the demo communities and
        approved, except the one left in review. Titles already on the project are
        skipped, so re-running the seed adds nothing twice."""
        import uuid

        from reporting.models import ReportInstance
        from workflow.services import WorkflowService

        if not communities:
            return 0
        this_monday, _ = _week_containing(timezone.now().date())
        landed = 0
        for entry in ACTIVITY_ROSTER:
            if entry["title"] in existing_titles:
                continue
            comm = communities[entry["community"] % len(communities)]
            filer = officers[entry["officer"] % len(officers)]
            monday = this_monday - dt.timedelta(weeks=entry["weeks_ago"])
            day = monday + dt.timedelta(days=entry["weekday"])
            nd_m, nd_f, d_m, d_f = entry["gesi"]
            payload = {
                "community": comm["id"],
                "activity_source_kind": "unplanned",
                "activity_title": entry["title"],
                "start_date": str(day),
                "end_date": str(day),
                "amount_budgeted": entry["budgeted"],
                "amount_spent": entry["spent"],
                "activity_status": entry["status"],
                "reporting_period": {"start": str(monday), "end": str(monday + dt.timedelta(days=6))},
                "intro_overview": entry["intro"],
                "activity_brief": "Objective: prepare caregivers and leaders for the campaign in this settlement.",
                "results_accomplishments": entry["results"],
                "challenges_mitigation": entry["challenges"],
                "lessons_recommendations": "Keep the session short and hold it away from market day.",
                "unintended_outcomes": "",
                "gesi": {"non_disability_male": nd_m, "non_disability_female": nd_f, "disability_male": d_m, "disability_female": d_f, "total": nd_m + nd_f + d_m + d_f},
                "next_steps": [{"activity": "Follow-up visit", "dri": filer.get_full_name(), "timeline": "Next week"}],
            }
            result = WorkflowService.create_submission(
                filer,
                {
                    "device_id": FIELD_DEVICE,
                    "client_uuid": uuid.uuid4(),
                    "tool_code": "rep05_activity",
                    "form_version": 1,
                    "payload": payload,
                    "project": str(project_id),
                    "community": comm["id"],
                    "captured_at": timezone.make_aware(dt.datetime.combine(day, dt.time(16, 30))),
                },
            )
            if not result["success"]:
                self.stderr.write(self.style.WARNING(f"  activity report '{entry['title']}' not accepted: {result['message']}"))
                continue
            landed += 1
            report = ReportInstance.objects.filter(submission_id=result["data"]["id"]).first()
            if report is None:
                continue
            ReportService.run_facts_build(report.id)
            if entry.get("approve", True):
                signed = ReportService.approve(actor, report.id, template="activity", signatory={"name": "Demo Programme Manager", "role": "Programme Manager"})
                if not signed["success"]:
                    self.stderr.write(self.style.WARNING(f"  activity report '{entry['title']}' not approved: {signed['message']}"))
        return landed
