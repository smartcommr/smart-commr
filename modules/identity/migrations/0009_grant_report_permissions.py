"""Phase 19: grant the Reporting-component permissions (W-REP-001/004).

`manage_reports` authors instances (Programme Manager, Supervisor / Monitor);
`approve_reports` is the sign-off gate and stays with the Programme Manager and
the Instance Super Admin — a supervisor drafts, a manager approves. Idempotent.
"""

from django.db import migrations

GRANTS = {
    "Instance Super Admin": ["manage_reports", "approve_reports"],
    "Programme Manager": ["manage_reports", "approve_reports"],
    "Supervisor / Monitor": ["manage_reports"],
}


def grant(apps, schema_editor):
    Role = apps.get_model("identity", "Role")
    for name, codes in GRANTS.items():
        role = Role.objects.filter(name=name, is_system=True).first()
        if not role:
            continue
        missing = [code for code in codes if code not in role.permissions]
        if missing:
            role.permissions = [*role.permissions, *missing]
            role.save(update_fields=["permissions"])


def revoke(apps, schema_editor):
    Role = apps.get_model("identity", "Role")
    for name, codes in GRANTS.items():
        role = Role.objects.filter(name=name, is_system=True).first()
        if not role:
            continue
        role.permissions = [c for c in role.permissions if c not in codes]
        role.save(update_fields=["permissions"])


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0008_grant_manage_monitoring"),
    ]

    operations = [migrations.RunPython(grant, revoke)]
