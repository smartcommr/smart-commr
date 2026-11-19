"""Phase 5: grant `manage_forms` (form publication, SRD §1.4) to Instance Super
Admin + Programme Manager. Idempotent."""

from django.db import migrations

GRANTS = {
    "Instance Super Admin": "manage_forms",
    "Programme Manager": "manage_forms",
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
        ("identity", "0005_grant_manage_projects"),
    ]

    operations = [migrations.RunPython(grant, revoke)]
