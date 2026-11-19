"""Phase 24: grant `manage_integrations` — the machine-token / webhook gate (SAD §4.2).

Instance Super Admin only, and for the same reason `manage_payments` was kept
narrow: a token issued here speaks for a principal, so the ability to mint one is
the ability to hand a machine somebody else's read scope. eHA's integration admin
gets a purpose-made role at runtime (W-SYS-002 makes roles editable data), rather
than the capability arriving by default on a programme role. Idempotent, and
reversible.
"""

from django.db import migrations

GRANTS = {
    "Instance Super Admin": ["manage_integrations"],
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
        ("identity", "0010_grant_manage_payments"),
    ]

    operations = [migrations.RunPython(grant, revoke)]
