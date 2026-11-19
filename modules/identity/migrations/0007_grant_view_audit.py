"""Phase 13: grant `view_audit` (Audit Explorer, W-SYS-041) to Instance Super
Admin — the admin role that operates the explorer. Idempotent."""

from django.db import migrations

GRANTS = {
    "Instance Super Admin": "view_audit",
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
        ("identity", "0006_grant_manage_forms"),
    ]

    operations = [migrations.RunPython(grant, revoke)]
