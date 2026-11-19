"""
Assign users to projects in bulk (W-SYS-024) — the cutover tool.

There is deliberately no data migration backfilling project assignments, so on
the day W-SYS-025 ships every existing handset user is locked out until somebody
assigns them. Doing that one user at a time through the SPA is fine for a team
and unreasonable for a programme, which is what this exists for:

    # everyone who holds the Field Worker role, onto one project
    python manage.py assign_projects --project "Kano RI 2026" --role "Field Worker (CSO)"

    # named people, adding to whatever they already have
    python manage.py assign_projects --project <uuid> --email a@x.org --email b@x.org --add

    # see what would happen and change nothing
    python manage.py assign_projects --project "Kano RI 2026" --role "Field Worker (CSO)" --dry-run

Replaces each user's assignments by default; `--add` widens instead. Run it
before the upgrade window, not after.
"""

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from identity.models import ProjectAssignment, Role, User
from identity.services import resolve_projects


class Command(BaseCommand):
    help = "Assign users to a project in bulk (W-SYS-024)."

    def add_arguments(self, parser):
        parser.add_argument("--project", required=True, help="Project id or exact name.")
        parser.add_argument("--email", action="append", default=[], help="User email (repeatable).")
        parser.add_argument("--role", action="append", default=[], help="Assign everyone holding this role (repeatable).")
        parser.add_argument("--add", action="store_true", help="Add to existing assignments instead of replacing them.")
        parser.add_argument("--dry-run", action="store_true", help="Report what would change and write nothing.")

    def handle(self, *args, **options):
        project = self._resolve_project(options["project"])
        users = self._resolve_users(options["email"], options["role"])
        if not users:
            raise CommandError("No users matched --email/--role.")

        changed, already = [], []
        for user in users:
            if ProjectAssignment.objects.filter(user=user, project_id=project["id"]).exists():
                already.append(user)
            else:
                changed.append(user)

        for user in already:
            self.stdout.write(f"  = {user.email} (already assigned)")
        for user in changed:
            self.stdout.write(f"  + {user.email}")

        if options["dry_run"]:
            self.stdout.write(self.style.WARNING(f"\nDry run — {len(changed)} would be assigned to {project['name']}, {len(already)} already were."))
            return

        with transaction.atomic():
            for user in users:
                if not options["add"]:
                    ProjectAssignment.objects.filter(user=user).exclude(project_id=project["id"]).delete()
                ProjectAssignment.objects.get_or_create(user=user, project_id=project["id"])

        verb = "added to" if options["add"] else "assigned to"
        self.stdout.write(self.style.SUCCESS(f"\n{len(users)} user(s) {verb} {project['name']}."))

    def _resolve_project(self, given: str) -> dict:
        projects = resolve_projects()
        if not projects:
            raise CommandError("No projects are resolvable — is the projects app installed?")
        for p in projects:
            if str(p["id"]) == given or p["name"] == given:
                return p
        raise CommandError(f"No project matches {given!r}. Known: {', '.join(sorted(p['name'] for p in projects))}")

    def _resolve_users(self, emails: list, role_names: list) -> list:
        users = {}
        for email in emails:
            user = User.objects.filter(email__iexact=email, archived_at__isnull=True).first()
            if not user:
                raise CommandError(f"No active user with email {email!r}.")
            users[user.pk] = user
        for name in role_names:
            role = Role.objects.filter(name=name).first()
            if not role:
                raise CommandError(f"No role named {name!r}.")
            for user in User.objects.filter(user_roles__role=role, archived_at__isnull=True, is_active=True):
                users[user.pk] = user
        return sorted(users.values(), key=lambda u: u.email)
