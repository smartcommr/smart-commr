"""The grant migrations must reach the seeded system roles.

A permission nobody holds is a feature nobody can reach, and the grants only run
as data migrations — so the seeded roles are asserted here rather than in the
consuming module (which may not import `identity.models`, W-BE-001).
"""

import pytest

from identity.models import Role

pytestmark = pytest.mark.django_db


def _system_role(name: str) -> Role:
    return Role.objects.get(name=name, is_system=True)


def test_seeded_roles_carry_the_report_permissions():
    """Phase 19 (W-REP-001/004): a supervisor drafts, a manager approves."""
    manager = _system_role("Programme Manager")
    supervisor = _system_role("Supervisor / Monitor")

    assert {"manage_reports", "approve_reports"} <= set(manager.permissions)
    assert "manage_reports" in supervisor.permissions
    assert "approve_reports" not in supervisor.permissions


def test_super_admin_carries_the_report_permissions():
    assert {"manage_reports", "approve_reports"} <= set(_system_role("Instance Super Admin").permissions)
