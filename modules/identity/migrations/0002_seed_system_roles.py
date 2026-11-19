"""Seed the five system roles from SRD §1.4 (W-SYS-002).

Idempotent via get_or_create keyed on name, so an admin's later edits to a
system role's permissions are never clobbered on re-run. Super Admin is seeded
with the full catalogue known at install time; each later phase that introduces
new permission codes appends them to the system roles in its own migration.
"""

from django.db import migrations

# Permission codes are written as literals (not imported from enums) so this
# migration is a stable historical snapshot independent of future enum edits.
SUPER_ADMIN = [
    "manage_users",
    "manage_roles",
    "manage_reference_data",
    "manage_tor",
    "edit_community_mapping",
    "review_submissions",
    "view_dashboards",
    "view_pii",
]

SYSTEM_ROLES = [
    ("Instance Super Admin", "Full administrative control: onboarding, reference data, users, roles, settings, integrations.", SUPER_ADMIN),
    ("Programme Manager", "Projects, mobilization planning tools, dashboards, exports, form publication.", ["manage_tor", "edit_community_mapping", "review_submissions", "view_dashboards", "view_pii"]),
    ("Supervisor / Monitor", "Review queues, community and stakeholder registers, competency screening, DIP contribution.", ["edit_community_mapping", "review_submissions", "view_dashboards", "view_pii"]),
    ("Field Worker (CSO)", "Mobile capture; web read access to own submissions where granted.", []),
    ("Donor / Observer", "Read-only dashboards, PII-free by construction.", ["view_dashboards"]),
]


def seed_roles(apps, schema_editor):
    Role = apps.get_model("identity", "Role")
    for name, description, permissions in SYSTEM_ROLES:
        Role.objects.get_or_create(
            name=name,
            defaults={"description": description, "permissions": permissions, "is_system": True},
        )


def unseed_roles(apps, schema_editor):
    Role = apps.get_model("identity", "Role")
    Role.objects.filter(name__in=[r[0] for r in SYSTEM_ROLES], is_system=True).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(seed_roles, unseed_roles),
    ]
