"""Phase 16: grant the new `manage_monitoring` permission to the roles that own
the Monitoring tools (Programme Manager, Supervisor / Monitor). Idempotent."""

from django.db import migrations

GRANTS = {
    "Programme Manager": "manage_monitoring",
    "Supervisor / Monitor": "manage_monitoring",
}


def grant(apps, schema_editor):
    Role = apps.get_model("identity", "Role")
    for name, code in GRANTS.items():
        role = Role.objects.filter(name=name, is_system=True).first()
        if role and code not in role.permissions:
            role.permissions = [*role.permissions, code]
            role.save(update_fields=["permissions"])


def revoke(apps, schema_editor):
    Role = apps.get_model("identity", "Role")
    for name, code in GRANTS.items():
        role = Role.objects.filter(name=name, is_system=True).first()
        if role and code in role.permissions:
            role.permissions = [c for c in role.permissions if c != code]
            role.save(update_fields=["permissions"])


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0007_grant_view_audit"),
    ]

    operations = [migrations.RunPython(grant, revoke)]
