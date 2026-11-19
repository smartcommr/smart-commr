"""Phase 21: grant `manage_payments` — the REP-03 financial-PII gate (W-REP-006).

Deliberately narrow. The Payment Sheet holds bank details, so the code goes to the
**Instance Super Admin only**: eHA's finance officer gets a purpose-made role an
admin creates at runtime (W-SYS-002 makes roles editable data, not code), and no
seeded programme/supervision role acquires the ability to read an account number
by default. Idempotent, and reversible.
"""

from django.db import migrations

GRANTS = {
    "Instance Super Admin": ["manage_payments"],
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
        ("identity", "0009_grant_report_permissions"),
    ]

    operations = [migrations.RunPython(grant, revoke)]
