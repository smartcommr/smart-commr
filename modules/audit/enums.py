"""TextChoices for audit. Never inline string constants in models."""

from django.db import models


class AuditVerb(models.TextChoices):
    """
    The action recorded on an AuditEvent (W-SYS-041). Extended per phase as
    new gated actions appear (e.g. review, export already reserved here).
    """

    LOGIN = "login", "Login"
    LOGIN_FAILED = "login_failed", "Login failed"
    LOGOUT = "logout", "Logout"
    TOKEN_REFRESH = "token_refresh", "Token refresh"
    LOCKOUT = "lockout", "Account locked"
    UNLOCK = "unlock", "Account unlocked"
    PASSWORD_RESET_REQUEST = "password_reset_request", "Password reset requested"
    PASSWORD_RESET_CONFIRM = "password_reset_confirm", "Password reset confirmed"
    PERMISSION_BYPASS = "permission_bypass", "Superuser permission bypass"
    CREATE = "create", "Create"
    UPDATE = "update", "Update"
    DELETE = "delete", "Delete"
    REVIEW = "review", "Review"
    EXPORT = "export", "Export"
    # Reads are not normally audited — the log would drown. VIEW exists for the
    # financial-PII class only, where W-REP-006 requires *every* view of a payment
    # sheet (list and detail) to be recorded alongside its exports.
    VIEW = "view", "View"
