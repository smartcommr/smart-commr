"""
Find and repair DIP days that belong to nobody (W-MOB13-070).

    python manage.py dip_day_assignments                       # report
    python manage.py dip_day_assignments --approved-only       # only what handsets pull
    python manage.py dip_day_assignments --day <id>  --to a@b.ng
    python manage.py dip_day_assignments --plan <id> --to a@b.ng

Why this exists. Migration `0018` added `assigned_to` and deliberately left every
web-authored day null — "their owner was never recorded and is not ours to guess"
— on the understanding that the planner would supply one the next time the plan
was saved. But `save_days` refuses a plan that is not a DRAFT, and only APPROVED
plans reach a handset, so on a live instance those nulls could never be filled:
the days sat in the inbox belonging to no one. Mobile read that as "the team's"
and showed them to every field user in the plan's scope, which is how a freshly
created account opened My Schedule onto a whole ward's round. Mobile now hides an
unassigned day from everybody, so these rows are invisible until someone names
their owner. This is that someone.

**It never guesses.** With no `--to` it only reports, because the one thing the
migration was right about is that nobody here knows whose day it was. `--to`
assigns explicitly, one day or one plan at a time, through the same service the
web planner and the API use — so project membership, the one-day-per-person-per-
date rule, the audit record and the `updated_at` bump that carries the change to
the handsets all apply exactly as they would to a planner's click.
"""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from identity.services import project_members
from mobilization.enums import DIPStatus
from mobilization.models import DIPDayPlan
from mobilization.services import DIPService


class Command(BaseCommand):
    help = "Report DIP days with no assignee, and assign them to a named field user."

    def add_arguments(self, parser):
        parser.add_argument("--approved-only", action="store_true", help="Only plans handsets actually pull.")
        parser.add_argument("--day", help="Assign this one day.")
        parser.add_argument("--plan", help="Assign every unassigned day on this plan.")
        parser.add_argument("--to", help="Email of the field user to assign to.")
        parser.add_argument("--actor", help="Email to record as the actor; defaults to the first superuser.")

    def handle(self, *args, **options):
        orphans = DIPDayPlan.objects.filter(assigned_to__isnull=True, source_submission_id__isnull=True)
        if options["approved_only"]:
            orphans = orphans.filter(dip__status=DIPStatus.APPROVED)
        if options["day"]:
            orphans = orphans.filter(id=options["day"])
        if options["plan"]:
            orphans = orphans.filter(dip_id=options["plan"])
        orphans = orphans.select_related("dip").order_by("dip_id", "day_date")

        if not options["to"]:
            return self._report(orphans)
        return self._assign(orphans, options)

    def _report(self, orphans):
        rows = list(orphans)
        if not rows:
            self.stdout.write(self.style.SUCCESS("Every DIP day names a field user."))
            return
        self.stdout.write(self.style.WARNING(f"{len(rows)} day(s) belong to nobody — no handset shows them:"))
        current = None
        for day in rows:
            if day.dip_id != current:
                current = day.dip_id
                dip = day.dip
                self.stdout.write(f"\n  plan {dip.id}  {dip.round_type} {dip.year}  team {dip.team_code or '—'}  [{dip.status}]")
                members = project_members(dip.project_id)
                offer = ", ".join(f"{m['email']}" for m in members) or "nobody is assigned to this project"
                self.stdout.write(f"    can be assigned to: {offer}")
            self.stdout.write(f"    day {day.id}  {day.day_date}  {day.settlement_name or '—'}")
        self.stdout.write(
            "\nAssign with:  python manage.py dip_day_assignments --day <id> --to <email>"
            "\n          or:  python manage.py dip_day_assignments --plan <id> --to <email>"
        )

    def _assign(self, orphans, options):
        if not (options["day"] or options["plan"]):
            raise CommandError("--to needs --day or --plan: this command does not assign in bulk across plans.")
        User = get_user_model()
        assignee = User.objects.filter(email__iexact=options["to"]).first()
        if not assignee:
            raise CommandError(f"No user with email {options['to']}.")
        actor = (
            User.objects.filter(email__iexact=options["actor"]).first()
            if options.get("actor")
            else User.objects.filter(is_superuser=True, is_active=True).order_by("created_at").first()
        )
        if not actor:
            raise CommandError("No actor to record the change against — pass --actor <email>.")

        rows = list(orphans)
        if not rows:
            self.stdout.write("Nothing to assign — those days already name someone.")
            return
        failures = 0
        for day in rows:
            res = DIPService.assign_day(actor, day.dip_id, day.id, str(assignee.id))
            if res["success"]:
                self.stdout.write(self.style.SUCCESS(f"  {day.day_date}  {day.settlement_name or '—'}  → {assignee.email}"))
            else:
                failures += 1
                self.stdout.write(self.style.ERROR(f"  {day.day_date}  {day.settlement_name or '—'}  refused: {res['message']}"))
        if failures:
            raise CommandError(f"{failures} of {len(rows)} day(s) were refused — nothing about them was changed.")
        self.stdout.write(self.style.SUCCESS(f"{len(rows)} day(s) assigned. Handsets pick it up on the next sync."))
