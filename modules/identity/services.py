"""
Identity service layer — the module's public interface (W-BE-001).

authorize() is the single permission gate every service in every module calls
(W-SYS-002, architecture §6.2). It returns the standard service-result dict, so a
caller forwards a denial straight through:

    auth = authorize(user, Permission.MANAGE_USERS)
    if not auth["success"]:
        return auth   # → APIResponse.from_service maps error_code to 403/401

Services accept plain dicts (never request objects), return plain dicts, and
never raise HTTP exceptions. `ip` is extracted at the endpoint and passed in.
"""

import logging
from datetime import timedelta
from itertools import chain
from typing import Any, Optional
from uuid import UUID

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from audit.services import AuditService, AuditVerb

from django.db.models import Q

from .enums import SUPER_ADMIN_ROLE_NAME, Permission
from .models import GeoScopeAssignment, ProjectAssignment, Role, User, UserRole

logger = logging.getLogger(__name__)

# The seeded Donor/Observer role must stay PII-free by construction (W-SYS-004).
DONOR_ROLE_NAME = "Donor / Observer"


# --------------------------------------------------------------------------- #
# Project resolution seam (W-SYS-024)
# --------------------------------------------------------------------------- #
# identity is the foundational layer and must never import `projects`
# (W-BE-001), yet an assignment names a project and a mobile session needs that
# project's name and states. Same shape as refdata's `register_reference_checker`:
# the higher module registers a callback from its AppConfig.ready().
#
# The callback takes an iterable of ids (or None for "all active") and returns
# [{"id", "name", "status", "states": [{"id", "code", "name"}]}].
_PROJECT_RESOLVER: Optional[Any] = None


def register_project_resolver(fn: Any) -> None:
    """Let `projects` teach identity how to resolve a project id to a name + states."""
    global _PROJECT_RESOLVER
    _PROJECT_RESOLVER = fn


def resolve_projects(ids: Optional[Any] = None) -> list[dict]:
    """Resolve project ids to display dicts, or [] when nothing is registered.

    Unregistered is a legitimate state — identity's own unit tests run without
    the projects app's ready() hook — so this degrades to "I cannot name them"
    rather than failing. Membership itself never depends on the resolver.
    """
    if _PROJECT_RESOLVER is None:
        return []
    try:
        return list(_PROJECT_RESOLVER(ids))
    except Exception:  # a reporting seam must never break a login
        logger.exception("Project resolver failed for ids=%s", ids)
        return []


# --------------------------------------------------------------------------- #
# Authorization gate (W-SYS-002)
# --------------------------------------------------------------------------- #
def get_effective_permissions(user: Any) -> set[str]:
    """
    Union of permission codes across a user's roles, computed in one query and
    memoized on the user instance. DRF builds a fresh user per request, so this
    is per-request caching with no invalidation problem (role edits take effect
    next request).
    """
    if user is None or not getattr(user, "is_authenticated", False):
        return set()
    cached = getattr(user, "_effective_permissions", None)
    if cached is None:
        _load_roles(user)
        cached = user._effective_permissions
    return cached


def _load_roles(user: Any) -> None:
    """One query for both role facts, memoized on the user like the permissions."""
    rows = list(user.roles.values_list("permissions", "name", "is_system"))
    holds = any(is_system and name == SUPER_ADMIN_ROLE_NAME for _, name, is_system in rows)
    user._holds_super_admin_role = holds
    # A super admin role holder carries the whole catalogue — including codes
    # added after their role was last edited — so they never hit a gate.
    user._effective_permissions = set(Permission.values) if holds else set(chain.from_iterable(p for p, _, _ in rows))


def _holds_super_admin_role(user: Any) -> bool:
    if getattr(user, "_holds_super_admin_role", None) is None:
        _load_roles(user)
    return user._holds_super_admin_role


def is_super_admin(user: Any) -> bool:
    """Exempt from every RBAC restriction: a Django superuser, or a holder of the
    seeded "Instance Super Admin" role (phase 53).

    Exempt from permissions, geo scope and project visibility — but *not* from the
    handset sign-in gate, which asks which project a capture belongs to; see
    [assigned_project_ids].
    """
    if user is None or not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return False
    return bool(getattr(user, "is_superuser", False)) or _holds_super_admin_role(user)


def advertised_permissions(user: Any) -> list[str]:
    """What a session is *told* it may do — `/auth/token` and `/auth/me`.

    Deliberately not [get_effective_permissions]. That function answers "which
    grants do this user's roles carry", which for a Django superuser is
    routinely the empty set: `createsuperuser` attaches no role, and
    [authorize] lets them through anyway by bypass. Publishing the empty set
    told every client the instance's most powerful account could do nothing,
    and clients believe it — the Flutter app hides supervisor tools on this
    list, and it is the answer anyone gets when they ask the API who may review
    a submission. On 2026-08-10 that sent an administrator hunting the web UI
    for a review queue their own account could already open.

    The bypass itself is untouched, and so is its audit trail: [authorize]
    still records `PERMISSION_BYPASS` for every superuser action taken without
    an explicit grant. This only stops the *description* of the session from
    contradicting what the session can actually do.
    """
    if is_super_admin(user):
        return sorted(Permission.values)
    return sorted(get_effective_permissions(user))


def authorize(user: Any, permission: str, scope: Optional[Any] = None) -> dict:
    """
    The single authorization gate.

        {"success": True, "data": {"bypass": bool}}                      allowed
        {"success": False, "error_code": "FORBIDDEN"}                    denied
        {"success": False, "error_code": "UNAUTHORIZED"}                 anonymous/inactive

    `scope` (geo/project) is accepted now for signature stability; it is enforced
    from Phase 2 once GeoScopeAssignment carries its FKs.
    """
    if user is None or not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}

    if permission in get_effective_permissions(user):
        return {"success": True, "message": "Authorized.", "data": {"bypass": False}}

    # A Django superuser may act without an explicit grant — but the bypass is audited.
    if getattr(user, "is_superuser", False):
        AuditService.record(actor=user, verb=AuditVerb.PERMISSION_BYPASS, metadata={"permission": str(permission)})
        return {"success": True, "message": "Authorized (superuser bypass).", "data": {"bypass": True}}

    return {"success": False, "message": "You do not have permission to perform this action.", "error_code": "FORBIDDEN"}


def scope_queryset(user: Any, qs, *, state_field: Optional[str] = None, lga_field: Optional[str] = None, ward_field: Optional[str] = None, project_field: Optional[str] = None):
    """
    Narrow a queryset to the caller's geo/project scope (W-SYS-002).

    The caller passes the lookup path on `qs` that reaches each scope dimension
    (e.g. state_field="state_id" when listing LGAs, or "lga__state_id" for wards);
    only the dimensions provided are constrained. Semantics:

      * anonymous/inactive  → empty queryset (fail closed);
      * super admin, or a user with no scope assignments → unchanged (instance-wide);
      * otherwise rows matching ANY of the user's assignments at any provided level.

    When `project_field` is given, the rows are first narrowed to the projects the
    caller is assigned to (`scope_to_projects`) — that half fails **closed**: a
    user assigned to no project sees nothing.

    A user is included via the broadest level they hold, so a state-level
    assignment still returns every LGA/ward under that state.
    """
    if user is None or not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return qs.none()
    if is_super_admin(user):
        return qs
    # Project visibility (phase 53) rides on the same call: whatever names a
    # project column is narrowed to the caller's assigned projects — failing
    # closed — before the (fail-open) geo slice is applied on top.
    if project_field:
        qs = scope_to_projects(user, qs, project_field)

    scopes = list(GeoScopeAssignment.objects.filter(user=user).values("state_id", "lga_id", "ward_id", "project_id"))
    if not scopes:
        return qs

    buckets = {
        state_field: {s["state_id"] for s in scopes if s["state_id"]},
        lga_field: {s["lga_id"] for s in scopes if s["lga_id"]},
        ward_field: {s["ward_id"] for s in scopes if s["ward_id"]},
        project_field: {s["project_id"] for s in scopes if s["project_id"]},
    }
    combined = Q()
    matched = False
    for field, ids in buckets.items():
        if field and ids:
            combined |= Q(**{f"{field}__in": ids})
            matched = True
    # Scopes exist but none apply to this queryset's dimensions → leave unfiltered.
    return qs.filter(combined) if matched else qs


def geo_scope_signature(user: Any) -> tuple:
    """What `scope_queryset` would narrow this user by, as a sortable tuple.

    For callers that must notice a *change* of scope rather than apply one — the
    settlement sync cursor carries a hash of it, because a keyset cursor cannot
    see rows that moved into scope with an old `updated_at`.
    """
    if user is None or not getattr(user, "is_authenticated", False):
        return ()
    if is_super_admin(user):
        return ("*",)
    rows = GeoScopeAssignment.objects.filter(user=user).values_list("state_id", "lga_id", "ward_id", "project_id")
    return tuple(sorted(tuple(str(v) if v else "" for v in r) for r in rows))


def assign_geo_scope(user: User, *, state_id=None, lga_id=None, ward_id=None, project_id=None) -> GeoScopeAssignment:
    """Create a geo-scope assignment for a user (soft references — see the model)."""
    return GeoScopeAssignment.objects.create(user=user, state_id=state_id, lga_id=lga_id, ward_id=ward_id, project_id=project_id)


def geo_scope_reference_count(level: str, geo_id: Any) -> int:
    """How many geo-scope assignments pin `level` ("state" | "lga" | "ward") to `geo_id`.

    The references are soft ids, so no FK stops refdata deleting the row under them;
    refdata asks here before a delete instead (W-SYS-011).
    """
    if level not in ("state", "lga", "ward"):
        return 0
    return GeoScopeAssignment.objects.filter(**{f"{level}_id": geo_id}).count()


# --------------------------------------------------------------------------- #
# Project assignment (W-SYS-024) — membership, not a geo slice
# --------------------------------------------------------------------------- #
def assigned_project_ids(user: Any) -> set:
    """The project ids this user is assigned to. Empty set = assigned to none.

    Note what this deliberately does *not* do: there is no superuser shortcut.
    A superuser bypasses *permissions*, but membership answers a different
    question — which project should this person's captures be stamped with —
    and being powerful is not an answer to it.
    """
    if user is None or not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return set()
    return set(ProjectAssignment.objects.filter(user=user).values_list("project_id", flat=True))


def project_members(project_id: Any) -> list[dict]:
    """The active, unarchived users assigned to a project, as `{id, name, email}` —
    the people a planner can hand a DIP day to (W-MOB13-070).

    Lives here because `ProjectAssignment` is identity's and no higher module may
    read it directly (W-BE-001). Plain dicts, sorted by display name, so the caller
    can validate a posted id against the same list it offered.
    """
    if not project_id:
        return []
    try:
        pid = UUID(str(project_id))
    except (ValueError, AttributeError, TypeError):
        return []
    users = User.objects.filter(project_assignments__project_id=pid, is_active=True, archived_at__isnull=True).distinct()
    members = [{"id": str(u.id), "name": u.get_full_name(), "email": u.email} for u in users]
    return sorted(members, key=lambda m: (m["name"].lower(), m["email"]))


def users_who_can(permission: str, *, project_id: Any = None, exclude: Any = None) -> list:
    """The active users who hold `permission` and may see `project_id` — the people a
    notification about that project's work is for (phase 56).

    The inverse of [authorize] + [can_see_project], in one query: a holder of the
    grant through any role, a Django superuser, or an Instance Super Admin (exempt
    from project visibility, as everywhere since phase 53). Without a project only
    the super admins qualify, because a restricted user sees no unattributed work.

    Geo scope is *not* applied here — it hangs off the record (a community's
    state/LGA/ward), which identity cannot read; the caller narrows with the owning
    module's own scope check (`CommunityService.in_scope`), so "who is told" and
    "who can open it" stay one definition.

    Returns `User` instances (the caller needs them for that scope check), ordered
    for stable fan-out. `exclude` is the actor, who never notifies themselves.
    """
    super_q = Q(is_superuser=True) | Q(roles__name=SUPER_ADMIN_ROLE_NAME, roles__is_system=True)
    grant_q = Q(roles__permissions__contains=[str(permission)])
    if project_id:
        try:
            pid = UUID(str(project_id))
        except (ValueError, AttributeError, TypeError):
            return []
        who = super_q | (grant_q & Q(project_assignments__project_id=pid))
    else:
        who = super_q
    qs = User.objects.filter(who, is_active=True, archived_at__isnull=True).distinct().order_by("email")
    if exclude is not None and getattr(exclude, "pk", exclude):
        qs = qs.exclude(pk=getattr(exclude, "pk", exclude))
    return list(qs)


def active_users_seeing_project(user_ids, project_id: Any) -> list:
    """Of `user_ids`, the active users who may see `project_id` (phase 56) — a report's
    author is told about it only while they can still open it."""
    ids = [u for u in (user_ids or []) if u]
    if not ids:
        return []
    users = User.objects.filter(id__in=ids, is_active=True, archived_at__isnull=True).order_by("email")
    return [u for u in users if can_see_project(u, project_id)]


def user_display_name(user_id: Any) -> str:
    """A user's full name, or their email — for a sentence like "Amina commented"."""
    if not user_id:
        return ""
    user = User.objects.filter(id=user_id).only("first_name", "last_name", "email").first()
    if not user:
        return ""
    return (user.get_full_name() or user.email or "").strip()


def visible_project_ids(user: Any) -> Optional[set]:
    """The projects this user may see on the web (phase 53).

    `None` means unrestricted (a super admin). Otherwise the assigned set — and an
    empty set means nothing: project visibility fails closed, unlike geo scope.
    """
    if is_super_admin(user):
        return None
    return assigned_project_ids(user)


def can_see_project(user: Any, project_id: Any) -> bool:
    """May this user see this project (and everything that belongs to it)?"""
    visible = visible_project_ids(user)
    if visible is None:
        return True
    if not project_id:
        return False
    try:
        return UUID(str(project_id)) in visible
    except (ValueError, AttributeError, TypeError):
        return False


def scope_to_projects(user: Any, qs, project_field: str = "project_id", *, include_unattributed: bool = False):
    """Narrow a queryset to the caller's visible projects (phase 53).

    Unchanged for a super admin; empty for a user assigned to nothing. A row whose
    `project_field` is null belongs to no project and is hidden from a restricted
    user — there is no project that grants it — unless `include_unattributed`, for
    rosters that are programme-wide by design.
    """
    visible = visible_project_ids(user)
    if visible is None:
        return qs
    condition = Q(**{f"{project_field}__in": visible}) if visible else Q(pk__in=[])
    if include_unattributed:
        condition |= Q(**{f"{project_field}__isnull": True})
    return qs.filter(condition)


def project_forbidden(message: str = "You do not have permission to view this project.") -> dict:
    """The refusal every service returns for a project the caller cannot see."""
    return {"success": False, "message": message, "error_code": "FORBIDDEN"}


def add_project_assignment(user: Any, project_id: Any) -> None:
    """Assign a user to a project, idempotently — for a service acting on the
    user's own behalf (a project's creator). Admin edits go through
    `UserService.set_project_assignments`, which is permission-checked."""
    if user is None or not getattr(user, "pk", None) or not project_id:
        return
    ProjectAssignment.objects.get_or_create(user=user, project_id=project_id)


def has_project_assignment(user: Any, project_id: Any) -> bool:
    """Is this user assigned to this project?"""
    if not project_id:
        return False
    try:
        return UUID(str(project_id)) in assigned_project_ids(user)
    except (ValueError, AttributeError, TypeError):
        return False


def search_audit(requester: Any, filters: Optional[dict] = None, *, limit: int = 50, offset: int = 0) -> dict:
    """
    Gated Audit Explorer entry point (W-SYS-041). Admins only (VIEW_AUDIT).

    audit is the lowest layer and cannot import identity, so the permission gate
    lives here — identity legally imports audit.services — and delegates the pure,
    newest-first, filtered query to AuditService.search. Filters: actor, actor_email,
    verb, entity_type, entity_id, date_from, date_to.
    """
    auth = authorize(requester, Permission.VIEW_AUDIT)
    if not auth["success"]:
        return auth
    return AuditService.search(filters=filters, limit=limit, offset=offset)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def assigned_projects(user: User) -> list[dict]:
    """The user's assigned projects, resolved to names + states (W-SYS-024).

    Falls back to bare ids when `projects` has registered no resolver, so the
    membership facts survive even where the display data cannot be fetched.
    """
    ids = assigned_project_ids(user)
    if not ids:
        return []
    resolved = resolve_projects(ids)
    return resolved if resolved else [{"id": str(pid)} for pid in sorted(ids, key=str)]


def _session_user_dict(user: User) -> dict:
    """Self-identity payload for login / me (the requester views their own data)."""
    return {
        "id": str(user.id),
        "email": user.email,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "full_name": user.get_full_name(),
        "language": user.language,
        "is_superuser": user.is_superuser,
        "is_super_admin": is_super_admin(user),
    }


def _serialize_user(user: User, requester: User) -> dict:
    from .serializers import UserSerializer

    return UserSerializer(user, context={"requester": requester}).data


def _serialize_role(role: Role) -> dict:
    from .serializers import RoleSerializer

    return RoleSerializer(role).data


# --------------------------------------------------------------------------- #
# Authentication (W-SYS-001)
# --------------------------------------------------------------------------- #
class AuthService:
    @staticmethod
    def login(email: str, password: str, ip: Optional[str] = None, device_id: Optional[str] = None) -> dict:
        UserModel = get_user_model()
        now = timezone.now()

        try:
            user = UserModel.objects.get(email__iexact=email)
        except UserModel.DoesNotExist:
            # Anti-enumeration: identical response to a wrong password.
            AuditService.record(verb=AuditVerb.LOGIN_FAILED, entity_type="identity.User", metadata={"email": email, "reason": "unknown_email"}, ip=ip)
            return {"success": False, "message": "Invalid email or password.", "error_code": "INVALID_CREDENTIALS"}

        if user.locked_until and user.locked_until > now:
            AuditService.record(actor=user, verb=AuditVerb.LOGIN_FAILED, entity_type="identity.User", entity_id=user.id, metadata={"reason": "locked"}, ip=ip)
            return {"success": False, "message": "Account locked. Try again later or contact an administrator.", "error_code": "ACCOUNT_LOCKED"}

        if not user.is_active or not user.check_password(password):
            return AuthService._register_failed_attempt(user, now, ip)

        # A handset session needs a project to stamp its captures with (W-SYS-025,
        # M-SYS-007). `device_id` is what makes a session a mobile one — it becomes
        # the JWT device claim every /sync/* call reads — so the gate keys on it and
        # web sign-in for the same account is untouched.
        #
        # Superusers are not exempt. The bypass in authorize() answers "may this
        # person do this thing"; this answers "which project does this capture
        # belong to", and no amount of privilege supplies that answer.
        if device_id:
            refusal = AuthService._refuse_unassigned_device_session(user, ip)
            if refusal:
                return refusal

        # Success — reset lockout state.
        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_login = now
        user.save(update_fields=["failed_login_attempts", "locked_until", "last_login", "updated_at"])

        refresh = RefreshToken.for_user(user)
        if device_id:
            # Bind the session to the device; the claim rides on every access token
            # so the sync API can enforce token ↔ batch device match (architecture §9.1).
            refresh[settings.JWT_DEVICE_CLAIM] = device_id
        AuditService.record(actor=user, verb=AuditVerb.LOGIN, entity_type="identity.User", entity_id=user.id, ip=ip)
        return {
            "success": True,
            "message": "Login successful.",
            "data": {
                "access": str(refresh.access_token),
                "refresh": str(refresh),
                "user": _session_user_dict(user),
                "permissions": advertised_permissions(user),
                # FR-M-001's "assignment context", finally defined: the projects
                # this session may work in, each with the states it covers, so the
                # handset can render its project chip and scope its pickers offline.
                "assigned_projects": assigned_projects(user),
            },
        }

    @staticmethod
    def _refuse_unassigned_device_session(user: User, ip: Optional[str]) -> Optional[dict]:
        """The W-SYS-025 gate: no project assignment, no handset session.

        Returns a refusal dict, or None when the session may proceed. Shared by
        login and refresh so that withdrawing an assignment ends the session at
        the next token rotation rather than the end of the 7-day refresh
        lifetime — the M-SYS-006 path the app already knows how to handle.
        """
        if assigned_project_ids(user):
            return None
        AuditService.record(
            actor=user,
            verb=AuditVerb.LOGIN_FAILED,
            entity_type="identity.User",
            entity_id=user.id,
            metadata={"reason": "no_project_assignment"},
            ip=ip,
        )
        return {
            "success": False,
            "message": "No project has been assigned to your account. Ask your supervisor to assign one, then sign in again.",
            "error_code": "NO_PROJECT_ASSIGNED",
        }

    @staticmethod
    def _register_failed_attempt(user: User, now, ip: Optional[str]) -> dict:
        user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
        locked = False
        if user.failed_login_attempts >= settings.LOGIN_MAX_FAILED_ATTEMPTS:
            user.locked_until = now + timedelta(minutes=settings.LOGIN_LOCKOUT_MINUTES)
            locked = True
        user.save(update_fields=["failed_login_attempts", "locked_until", "updated_at"])
        AuditService.record(
            actor=user,
            verb=AuditVerb.LOCKOUT if locked else AuditVerb.LOGIN_FAILED,
            entity_type="identity.User",
            entity_id=user.id,
            metadata={"attempts": user.failed_login_attempts},
            ip=ip,
        )
        return {"success": False, "message": "Invalid email or password.", "error_code": "INVALID_CREDENTIALS"}

    @staticmethod
    def refresh(raw_refresh: Optional[str], ip: Optional[str] = None) -> dict:
        if not raw_refresh:
            return {"success": False, "message": "No active session.", "error_code": "UNAUTHORIZED"}
        try:
            token = RefreshToken(raw_refresh)  # verifies signature, expiry, and blacklist
        except TokenError:
            return {"success": False, "message": "Invalid or expired session.", "error_code": "INVALID_TOKEN"}

        device_id = token.get(settings.JWT_DEVICE_CLAIM)
        UserModel = get_user_model()
        actor = UserModel.objects.filter(id=token.get("user_id")).first()

        # Re-check the W-SYS-025 gate on every rotation. Without this, withdrawing
        # a field worker's last assignment would leave their handset working for
        # the remaining refresh lifetime — up to seven days of captures filed
        # against a project nobody meant them to be on. Checked before the
        # blacklist so a refusal leaves the presented token untouched.
        if device_id and actor:
            refusal = AuthService._refuse_unassigned_device_session(actor, ip)
            if refusal:
                return refusal

        access = str(token.access_token)
        # Rotate: blacklist the presented refresh, mint a fresh one (settings enforce both).
        try:
            token.blacklist()
        except AttributeError:
            pass
        token.set_jti()
        token.set_exp()
        token.set_iat()
        if device_id:
            token[settings.JWT_DEVICE_CLAIM] = device_id  # survive rotation for mobile sessions
        new_refresh = str(token)

        AuditService.record(actor=actor, verb=AuditVerb.TOKEN_REFRESH, entity_type="identity.User", entity_id=token.get("user_id"), ip=ip)
        return {"success": True, "message": "Session refreshed.", "data": {"access": access, "refresh": new_refresh}}

    @staticmethod
    def logout(raw_refresh: Optional[str], ip: Optional[str] = None) -> dict:
        # The actor is resolved from the refresh token itself: the access token
        # is often expired at logout, so the view cannot authenticate the caller.
        actor = None
        if raw_refresh:
            try:
                token = RefreshToken(raw_refresh)
                actor = get_user_model().objects.filter(id=token.get("user_id")).first()
                token.blacklist()
            except (TokenError, AttributeError):
                pass  # already-dead token: logout is idempotent
        AuditService.record(actor=actor, verb=AuditVerb.LOGOUT, ip=ip)
        return {"success": True, "message": "Logged out.", "data": None}

    @staticmethod
    def request_password_reset(email: str, ip: Optional[str] = None) -> dict:
        UserModel = get_user_model()
        user = UserModel.objects.filter(email__iexact=email, is_active=True).first()
        if user:
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            token = default_token_generator.make_token(user)
            link = f"{settings.FRONTEND_URL}/reset-password?uid={uid}&token={token}"
            try:
                send_mail(
                    subject="Reset your SMART CoMM-R password",
                    message=f"Use this link to reset your password:\n\n{link}\n\nIf you did not request this, ignore this email.",
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[user.email],
                    fail_silently=True,
                )
            except Exception:  # noqa: BLE001
                logger.exception("Failed to send password-reset email")
            AuditService.record(actor=user, verb=AuditVerb.PASSWORD_RESET_REQUEST, entity_type="identity.User", entity_id=user.id, ip=ip)
        # Same response whether or not the account exists (anti-enumeration).
        return {"success": True, "message": "If that account exists, a reset email has been sent.", "data": None}

    @staticmethod
    def confirm_password_reset(uid: str, token: str, new_password: str, ip: Optional[str] = None) -> dict:
        UserModel = get_user_model()
        try:
            pk = urlsafe_base64_decode(uid).decode()
            user = UserModel.objects.get(pk=pk)
        except (UserModel.DoesNotExist, ValueError, TypeError, OverflowError, DjangoValidationError):
            return {"success": False, "message": "Invalid reset link.", "error_code": "VALIDATION_ERROR"}

        if not default_token_generator.check_token(user, token):
            return {"success": False, "message": "Invalid or expired reset link.", "error_code": "VALIDATION_ERROR"}

        try:
            validate_password(new_password, user)
        except DjangoValidationError as exc:
            return {"success": False, "message": " ".join(exc.messages), "error_code": "VALIDATION_ERROR"}

        user.set_password(new_password)
        user.failed_login_attempts = 0
        user.locked_until = None
        user.save(update_fields=["password", "failed_login_attempts", "locked_until", "updated_at"])
        AuditService.record(actor=user, verb=AuditVerb.PASSWORD_RESET_CONFIRM, entity_type="identity.User", entity_id=user.id, ip=ip)
        return {"success": True, "message": "Password updated. You can now sign in.", "data": None}

    @staticmethod
    def me(user: User) -> dict:
        if user is None or not getattr(user, "is_authenticated", False):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        return {
            "success": True,
            "message": "Current session.",
            "data": {"user": _session_user_dict(user), "permissions": advertised_permissions(user), "assigned_projects": assigned_projects(user)},
        }


# --------------------------------------------------------------------------- #
# User administration (gated by manage_users)
# --------------------------------------------------------------------------- #
class UserService:
    @staticmethod
    def list_users(requester: User, filters: Optional[dict] = None) -> dict:
        """The user list, narrowed by `filters` (phase 52): `search` over name, email
        and phone; `role` (a role id); `status` (`active` / `inactive`); `project`
        (users assigned to it)."""
        auth = authorize(requester, Permission.MANAGE_USERS)
        if not auth["success"]:
            return auth
        from common.search import search_q

        filters = filters or {}
        # Archived accounts are "deleted" from an administrator's point of view; the row
        # only survives so the audit trail and `created_by` authorship keep their subject.
        users = User.objects.filter(archived_at__isnull=True)
        if filters.get("search"):
            users = users.filter(search_q(filters["search"], ["first_name", "last_name", "email", "phone"]))
        if filters.get("role"):
            users = users.filter(roles__id=filters["role"])
        if filters.get("status") == "active":
            users = users.filter(is_active=True)
        elif filters.get("status") == "inactive":
            users = users.filter(is_active=False)
        if filters.get("project"):
            users = users.filter(project_assignments__project_id=filters["project"])
        users = users.distinct().prefetch_related("roles")
        return {"success": True, "message": "Users retrieved.", "data": [_serialize_user(u, requester) for u in users]}

    @staticmethod
    def get_user(requester: User, user_id: Any) -> dict:
        auth = authorize(requester, Permission.MANAGE_USERS)
        if not auth["success"]:
            return auth
        user = User.objects.filter(id=user_id).first()
        if not user:
            return {"success": False, "message": "User not found.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "User retrieved.", "data": _serialize_user(user, requester)}

    @staticmethod
    @transaction.atomic
    def create_user(requester: User, data: dict, ip: Optional[str] = None) -> dict:
        auth = authorize(requester, Permission.MANAGE_USERS)
        if not auth["success"]:
            return auth

        email = data["email"]
        if User.objects.filter(email__iexact=email).exists():
            return {"success": False, "message": "A user with that email already exists.", "error_code": "VALIDATION_ERROR"}

        try:
            validate_password(data["password"])
        except DjangoValidationError as exc:
            return {"success": False, "message": " ".join(exc.messages), "error_code": "VALIDATION_ERROR"}

        roles = list(Role.objects.filter(id__in=data.get("role_ids", [])))
        user = User.objects.create_user(
            email=email,
            password=data["password"],
            first_name=data.get("first_name", ""),
            last_name=data.get("last_name", ""),
            phone=data.get("phone", ""),
            language=data.get("language", "en"),
            is_active=data.get("is_active", True),
        )
        user.created_by = requester if getattr(requester, "pk", None) else None
        user.save(update_fields=["created_by"])
        for role in roles:
            UserRole.objects.create(user=user, role=role, created_by=user.created_by)

        # Assign at invite time — a field worker invited without one cannot sign in
        # on a handset at all (W-SYS-025), so making it part of the same form is
        # the difference between provisioning somebody and half-provisioning them.
        if data.get("project_ids"):
            assigned = UserService.set_project_assignments(requester, user.id, data["project_ids"], ip=ip)
            if not assigned["success"]:
                return assigned

        AuditService.record(actor=requester, verb=AuditVerb.CREATE, entity_type="identity.User", entity_id=user.id, payload={k: v for k, v in data.items() if k != "password"}, ip=ip)
        return {"success": True, "message": "User created.", "http_status": 201, "data": _serialize_user(user, requester)}

    @staticmethod
    @transaction.atomic
    def update_user(requester: User, user_id: Any, data: dict, ip: Optional[str] = None) -> dict:
        auth = authorize(requester, Permission.MANAGE_USERS)
        if not auth["success"]:
            return auth
        user = User.objects.filter(id=user_id).first()
        if not user:
            return {"success": False, "message": "User not found.", "error_code": "NOT_FOUND"}

        # An archived user is gone from the list, so letting `is_active=True` through here
        # would resurrect an account nobody can see — reachable only by knowing its id.
        if user.archived_at and data.get("is_active"):
            return {"success": False, "message": "This user was deleted and cannot be reactivated.", "error_code": "VALIDATION_ERROR"}

        for field in ("first_name", "last_name", "phone", "language", "is_active"):
            if field in data:
                setattr(user, field, data[field])
        user.save()

        if "role_ids" in data:
            roles = list(Role.objects.filter(id__in=data["role_ids"]))
            user.user_roles.all().delete()
            for role in roles:
                UserRole.objects.create(user=user, role=role, created_by=requester if getattr(requester, "pk", None) else None)

        if "project_ids" in data:
            assigned = UserService.set_project_assignments(requester, user.id, data["project_ids"], ip=ip)
            if not assigned["success"]:
                return assigned

        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type="identity.User", entity_id=user.id, payload=data, ip=ip)
        return {"success": True, "message": "User updated.", "data": _serialize_user(user, requester)}

    @staticmethod
    def deactivate_user(requester: User, user_id: Any, ip: Optional[str] = None) -> dict:
        auth = authorize(requester, Permission.MANAGE_USERS)
        if not auth["success"]:
            return auth
        user = User.objects.filter(id=user_id).first()
        if not user:
            return {"success": False, "message": "User not found.", "error_code": "NOT_FOUND"}
        if getattr(requester, "pk", None) == user.pk:
            return {"success": False, "message": "You cannot deactivate your own account.", "error_code": "VALIDATION_ERROR"}
        user.is_active = False
        user.save(update_fields=["is_active", "updated_at"])
        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type="identity.User", entity_id=user.id, metadata={"action": "deactivate"}, ip=ip)
        return {"success": True, "message": "User deactivated.", "data": None}

    @staticmethod
    def archive_user(requester: User, user_id: Any, ip: Optional[str] = None) -> dict:
        """Remove a user from the platform without erasing what they did (W-SYS-002).

        The admin UI calls this "Delete", and for its purposes that is what it is: the
        account leaves the user list and can never sign in again. What it does *not* do
        is drop the row, because the row is load-bearing — `audit.AuditEvent.actor` is
        SET_NULL with an `actor_email` snapshot precisely so a departure cannot quietly
        rewrite history, and `created_by` FKs from every module point here. A hard delete
        would strip authorship from every record the person ever created, which is the
        opposite of what an append-only audit trail is for (W-SYS-041).

        `is_active` is cleared as well, so every existing check that gates on it — login,
        token refresh, `_authenticated` — refuses an archived account without knowing this
        field exists.
        """
        auth = authorize(requester, Permission.MANAGE_USERS)
        if not auth["success"]:
            return auth
        user = User.objects.filter(id=user_id).first()
        if not user:
            return {"success": False, "message": "User not found.", "error_code": "NOT_FOUND"}
        if getattr(requester, "pk", None) == user.pk:
            return {"success": False, "message": "You cannot delete your own account.", "error_code": "VALIDATION_ERROR"}
        if user.archived_at:
            return {"success": False, "message": "This user is already deleted.", "error_code": "VALIDATION_ERROR"}

        user.archived_at = timezone.now()
        user.is_active = False
        user.save(update_fields=["archived_at", "is_active", "updated_at"])
        AuditService.record(actor=requester, verb=AuditVerb.DELETE, entity_type="identity.User", entity_id=user.id, metadata={"action": "archive", "email": user.email}, ip=ip)
        return {"success": True, "message": "User deleted.", "data": None}

    @staticmethod
    def unlock_user(requester: User, user_id: Any, ip: Optional[str] = None) -> dict:
        auth = authorize(requester, Permission.MANAGE_USERS)
        if not auth["success"]:
            return auth
        user = User.objects.filter(id=user_id).first()
        if not user:
            return {"success": False, "message": "User not found.", "error_code": "NOT_FOUND"}
        user.failed_login_attempts = 0
        user.locked_until = None
        user.save(update_fields=["failed_login_attempts", "locked_until", "updated_at"])
        AuditService.record(actor=requester, verb=AuditVerb.UNLOCK, entity_type="identity.User", entity_id=user.id, ip=ip)
        return {"success": True, "message": "User unlocked.", "data": _serialize_user(user, requester)}

    @staticmethod
    def list_project_assignments(requester: User, user_id: Any) -> dict:
        """Which projects this user is assigned to (W-SYS-024)."""
        auth = authorize(requester, Permission.MANAGE_USERS)
        if not auth["success"]:
            return auth
        user = User.objects.filter(id=user_id).first()
        if not user:
            return {"success": False, "message": "User not found.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "Project assignments retrieved.", "data": assigned_projects(user)}

    @staticmethod
    @transaction.atomic
    def set_project_assignments(requester: User, user_id: Any, project_ids: Any, ip: Optional[str] = None) -> dict:
        """Replace a user's project assignments (W-SYS-024).

        Replace-in-place, mirroring how `update_user` handles `role_ids`. Gated
        and audited — unlike `assign_geo_scope`, which is neither, and which is
        part of why geo scoping has never been usable outside a Django shell.

        Removing every assignment is allowed and meaningful: it is how an
        administrator stands a field worker down, and it takes effect on the
        handset at the next login or token refresh (W-SYS-025).
        """
        auth = authorize(requester, Permission.MANAGE_USERS)
        if not auth["success"]:
            return auth
        user = User.objects.filter(id=user_id).first()
        if not user:
            return {"success": False, "message": "User not found.", "error_code": "NOT_FOUND"}

        try:
            wanted = {UUID(str(pid)) for pid in (project_ids or [])}
        except (ValueError, AttributeError, TypeError):
            return {"success": False, "message": "Project assignments must be project ids.", "error_code": "VALIDATION_ERROR"}

        # Reject ids that name no project, so a typo fails loudly here instead of
        # becoming a silent dead assignment nobody can see the effect of.
        if wanted:
            known = {UUID(str(p["id"])) for p in resolve_projects(wanted)}
            if known:
                unknown = wanted - known
                if unknown:
                    return {"success": False, "message": "One or more projects do not exist.", "error_code": "VALIDATION_ERROR"}

        ProjectAssignment.objects.filter(user=user).exclude(project_id__in=wanted).delete()
        existing = set(ProjectAssignment.objects.filter(user=user).values_list("project_id", flat=True))
        creator = requester if getattr(requester, "pk", None) else None
        for pid in wanted - existing:
            ProjectAssignment.objects.create(user=user, project_id=pid, created_by=creator)

        AuditService.record(
            actor=requester,
            verb=AuditVerb.UPDATE,
            entity_type="identity.User",
            entity_id=user.id,
            metadata={"action": "set_project_assignments", "project_ids": sorted(str(p) for p in wanted)},
            ip=ip,
        )
        return {"success": True, "message": "Project assignments updated.", "data": assigned_projects(user)}


# --------------------------------------------------------------------------- #
# Role administration (gated by manage_roles)
# --------------------------------------------------------------------------- #
class RoleService:
    @staticmethod
    def list_roles(requester: User, filters: Optional[dict] = None) -> dict:
        auth = authorize(requester, Permission.MANAGE_ROLES)
        if not auth["success"]:
            return auth
        from common.search import search_q

        roles = Role.objects.all()
        if (filters or {}).get("search"):
            roles = roles.filter(search_q(filters["search"], ["name", "description"]))
        return {"success": True, "message": "Roles retrieved.", "data": [_serialize_role(r) for r in roles]}

    @staticmethod
    def get_role(requester: User, role_id: Any) -> dict:
        auth = authorize(requester, Permission.MANAGE_ROLES)
        if not auth["success"]:
            return auth
        role = Role.objects.filter(id=role_id).first()
        if not role:
            return {"success": False, "message": "Role not found.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "Role retrieved.", "data": _serialize_role(role)}

    @staticmethod
    def create_role(requester: User, data: dict, ip: Optional[str] = None) -> dict:
        auth = authorize(requester, Permission.MANAGE_ROLES)
        if not auth["success"]:
            return auth
        if Role.objects.filter(name__iexact=data["name"]).exists():
            return {"success": False, "message": "A role with that name already exists.", "error_code": "VALIDATION_ERROR"}
        role = Role.objects.create(
            name=data["name"],
            description=data.get("description", ""),
            permissions=data.get("permissions", []),
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        AuditService.record(actor=requester, verb=AuditVerb.CREATE, entity_type="identity.Role", entity_id=role.id, payload=data, ip=ip)
        return {"success": True, "message": "Role created.", "http_status": 201, "data": _serialize_role(role)}

    @staticmethod
    def update_role(requester: User, role_id: Any, data: dict, ip: Optional[str] = None) -> dict:
        auth = authorize(requester, Permission.MANAGE_ROLES)
        if not auth["success"]:
            return auth
        role = Role.objects.filter(id=role_id).first()
        if not role:
            return {"success": False, "message": "Role not found.", "error_code": "NOT_FOUND"}

        if role.is_system and "name" in data and data["name"] != role.name:
            return {"success": False, "message": "System roles cannot be renamed.", "error_code": "FORBIDDEN"}

        new_permissions = data.get("permissions", role.permissions)
        # The Donor/Observer role must never gain PII access (W-SYS-004).
        if role.name == DONOR_ROLE_NAME and Permission.VIEW_PII in new_permissions:
            return {"success": False, "message": "The Donor/Observer role cannot be granted PII access.", "error_code": "FORBIDDEN"}

        if "name" in data:
            role.name = data["name"]
        if "description" in data:
            role.description = data["description"]
        if "permissions" in data:
            role.permissions = data["permissions"]
        role.save()
        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type="identity.Role", entity_id=role.id, payload=data, ip=ip)
        return {"success": True, "message": "Role updated.", "data": _serialize_role(role)}

    @staticmethod
    def delete_role(requester: User, role_id: Any, ip: Optional[str] = None) -> dict:
        auth = authorize(requester, Permission.MANAGE_ROLES)
        if not auth["success"]:
            return auth
        role = Role.objects.filter(id=role_id).first()
        if not role:
            return {"success": False, "message": "Role not found.", "error_code": "NOT_FOUND"}
        if role.is_system:
            return {"success": False, "message": "System roles cannot be deleted.", "error_code": "FORBIDDEN"}
        role_pk = role.id
        role.delete()
        AuditService.record(actor=requester, verb=AuditVerb.DELETE, entity_type="identity.Role", entity_id=role_pk, ip=ip)
        return {"success": True, "message": "Role deleted.", "data": None}

    @staticmethod
    def permission_catalogue(requester: User) -> dict:
        if requester is None or not getattr(requester, "is_authenticated", False):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        catalogue = [{"code": code, "label": label} for code, label in Permission.choices]
        return {"success": True, "message": "Permission catalogue.", "data": catalogue}
