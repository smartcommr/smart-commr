"""List the active users who will see nothing on the web once phase 53 ships.

Project visibility fails closed: a user who is not a super admin and is assigned to
no project sees an empty project list and no project data. Run this before
upgrading an instance, then assign people with `assign_projects`:

    python manage.py users_without_projects
    python manage.py assign_projects --project "Kano RI 2026" --email a@x.org --add

Read-only.
"""

from django.core.management.base import BaseCommand

from identity.models import ProjectAssignment, User
from identity.services import is_super_admin


class Command(BaseCommand):
    help = "List active, non-super-admin users with no project assignment (phase 53)."

    def handle(self, *args, **options):
        assigned = set(ProjectAssignment.objects.values_list("user_id", flat=True))
        users = User.objects.filter(is_active=True, archived_at__isnull=True).exclude(id__in=assigned).prefetch_related("roles").order_by("email")
        stranded = [u for u in users if not is_super_admin(u)]
        if not stranded:
            self.stdout.write(self.style.SUCCESS("Every active user is a super admin or assigned to a project."))
            return
        for user in stranded:
            roles = ", ".join(sorted(r.name for r in user.roles.all())) or "no role"
            self.stdout.write(f"{user.email}  ({user.get_full_name() or '—'}; {roles})")
        self.stdout.write(self.style.WARNING(f"{len(stranded)} user(s) will see no projects until assigned (manage.py assign_projects)."))
