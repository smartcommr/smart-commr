"""List communities that map the same place twice in one project (phase 52).

`python manage.py find_duplicate_communities` — run it before migrating an instance to
`projects.0009`, which refuses to add the uniqueness constraint while duplicates exist.
Read-only: which of a pair keeps its plans, trackers and reports is a person's call.
"""

from django.core.management.base import BaseCommand

from projects.models import Community
from projects.services import normalize_settlement_name


class Command(BaseCommand):
    help = "List communities mapped twice in one project (same ward, same normalized name)."

    def handle(self, *args, **options):
        groups: dict = {}
        qs = Community.objects.select_related("project", "ward", "lga", "state").order_by("created_at")
        for c in qs:
            groups.setdefault((c.project_id, c.ward_id, normalize_settlement_name(c.settlement_name)), []).append(c)
        duplicates = [rows for rows in groups.values() if len(rows) > 1]
        if not duplicates:
            self.stdout.write(self.style.SUCCESS("No duplicate communities."))
            return
        for rows in duplicates:
            first = rows[0]
            self.stdout.write(f"{first.project.name} · {first.state.name_en} / {first.lga.name_en} / {first.ward.name_en} · '{first.settlement_name}'")
            for c in rows:
                self.stdout.write(f"    {c.id}  '{c.settlement_name}'  created {c.created_at:%Y-%m-%d}")
        self.stdout.write(self.style.WARNING(f"{len(duplicates)} group(s) to resolve before migrating projects.0009."))
