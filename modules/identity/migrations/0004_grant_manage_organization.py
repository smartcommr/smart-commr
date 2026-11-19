"""Phase 3: grant the new `manage_organization` permission to the system roles
that own settings (Instance Super Admin, Programme Manager). Idempotent."""

from django.db import migrations

GRANTS = {
    "Instance Super Admin": "manage_organization",
    "Programme Manager": "manage_organization",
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
        ("identity", "0003_geoscopeassignment_lga_id_and_more"),
    ]

    operations = [migrations.RunPython(grant, revoke)]
