"""TextChoices for identity. Never inline string constants in models."""

from django.db import models


class Language(models.TextChoices):
    """UI / notification language preference (W-NFR-005: en now, ha-ready)."""

    EN = "en", "English"
    HA = "ha", "Hausa"


# The seeded system role whose holders are exempt from every RBAC restriction —
# permissions, geo scope and project visibility (phase 53). System roles cannot be
# renamed or deleted (RoleService), so the name is a stable key.
SUPER_ADMIN_ROLE_NAME = "Instance Super Admin"


class Permission(models.TextChoices):
    """
    The permission catalogue (W-SYS-002). Roles are bundles of these codes.

    This enum is the single source of truth for permission codes and is
    extended one entry at a time as each phase introduces gated actions.
    The stored value (e.g. "manage_users") is what lives in Role.permissions
    and what services pass to identity.services.authorize().
    """

    MANAGE_USERS = "manage_users", "Manage users"
    MANAGE_ROLES = "manage_roles", "Manage roles"
    MANAGE_REFERENCE_DATA = "manage_reference_data", "Manage reference data"
    MANAGE_ORGANIZATION = "manage_organization", "Manage organization profile"
    MANAGE_PROJECTS = "manage_projects", "Manage projects"
    MANAGE_FORMS = "manage_forms", "Publish form schemas"
    MANAGE_TOR = "manage_tor", "Manage Terms of Reference"
    EDIT_COMMUNITY_MAPPING = "edit_community_mapping", "Edit community mapping"
    REVIEW_SUBMISSIONS = "review_submissions", "Review submissions"
    MANAGE_MONITORING = "manage_monitoring", "Manage monitoring tools"
    MANAGE_REPORTS = "manage_reports", "Author narrative reports"
    APPROVE_REPORTS = "approve_reports", "Approve / sign off narrative reports"
    # REP-03 financial PII: gates the Payment Sheet tool, unmasks account numbers,
    # and is the only permission that may export a sheet (W-REP-006).
    MANAGE_PAYMENTS = "manage_payments", "Manage payment sheets (financial PII)"
    # Phase 24: issue/rotate/revoke the machine tokens and webhooks the DHIS2
    # middleware (and any other external consumer) connects through. An admin
    # capability — holding it does not grant any data scope, it grants the ability
    # to delegate a *narrower* slice of somebody's existing scope to a machine.
    MANAGE_INTEGRATIONS = "manage_integrations", "Manage integration tokens and webhooks"
    VIEW_DASHBOARDS = "view_dashboards", "View dashboards"
    VIEW_PII = "view_pii", "View personal information"
    VIEW_AUDIT = "view_audit", "View audit log"
