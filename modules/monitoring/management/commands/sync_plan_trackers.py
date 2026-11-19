"""
Bring every approved plan's living tracker up to date — the one-off backfill for
plans approved before trackers followed their plan (`plan.approved`).

    python manage.py sync_plan_trackers [--as <email>] [--dry-run]

MOB-08 Action Plan → MON-01 Implementation Tracker, MOB-18 Transition Road Map →
MON-03 Transition Tracker. Until then a tracker existed only after a manager pressed
Create, and gained a later approval's activities only when someone pressed Sync. A
community whose plan was approved without either offers nothing in the handset's
REP-05 "Action plan" / "Transition roadmap" picker, and the event only fixes that for
the *next* approval. This walks the approved plans now. Idempotent: it is the same
`follow_approved_plan` the event calls.

The plans are read under `--as`'s scope (default: the first active superuser), so
run it as someone who sees the whole instance.
"""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from mobilization.services import PlanService

from monitoring.services import ImplementationTrackerService, TransitionTrackerService

TRACKERS = (("action", "implementation", ImplementationTrackerService), ("transition", "transition", TransitionTrackerService))


class Command(BaseCommand):
    help = "Create or sync the tracker of every community whose Action Plan or Transition Road Map is approved."

    def add_arguments(self, parser):
        parser.add_argument("--as", dest="email", default="", help="Run as this user (default: the first active superuser).")
        parser.add_argument("--dry-run", action="store_true", help="Report what would change, change nothing.")

    def handle(self, *args, email="", dry_run=False, **options):
        users = get_user_model().objects.filter(is_active=True)
        actor = users.filter(email=email).first() if email else users.filter(is_superuser=True).order_by("created_at").first()
        if actor is None:
            raise CommandError(f"No active user {email!r}." if email else "No active superuser; pass --as <email>.")

        for plan_kind, label, service in TRACKERS:
            communities = PlanService.communities_with_approved_plan(actor, plan_kind)
            created = synced = 0
            for community_id in communities:
                with transaction.atomic():
                    current = service.get(actor, community_id)
                    existed = current["success"]
                    before = len(current["data"]["rows"]) if existed else 0
                    result = service.follow_approved_plan(actor, community_id)
                    if not result["success"]:
                        self.stderr.write(f"{label} {community_id}: {result['message']}")
                        transaction.set_rollback(True)
                        continue
                    added = len(result["data"]["rows"]) - before
                    if not existed:
                        created += 1
                        self.stdout.write(f"{label} {community_id}: tracker created with {added} rows")
                    elif added:
                        synced += 1
                        self.stdout.write(f"{label} {community_id}: {added} rows added")
                    if dry_run:
                        transaction.set_rollback(True)
            verb = "would create" if dry_run else "created"
            self.stdout.write(self.style.SUCCESS(f"{label}: {verb} {created} trackers and sync {synced}, of {len(communities)} approved plans."))
