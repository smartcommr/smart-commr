"""
Mobilization service layer — the module's public interface (W-BE-001).

Owns the Phase-7 tools:
  * ScreeningService  — MOB-02 web capture + list/summary/filters + detail; and
    the materializer that promotes an approved MOB-02 submission into a typed
    MobilizerScreening (linking/creating the Mobilizer person record, W-MOB02-040).
  * StakeholderService — MOB-05 register CRUD per community.
  * QuadrantService (W-BE-010) — derives the Influence×Interest quadrant on save,
    adapts the reason prompt per quadrant (W-MOB05-010), and recomputes the
    per-community matrix cache read by MOB-06 exports.

Services accept plain dicts, return {"success", "message", "data"/"error_code"},
check permissions via identity.services.authorize (W-SYS-002), and never touch
request objects. mobilization sits above projects/workflow in the import layers,
so it may call their services and hold string-ref FKs to their models — it never
imports their models directly.
"""

import logging
from typing import Any, Optional

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.db.models.functions import Trunc
from django.utils import timezone

from audit.services import AuditService, AuditVerb
from common import events
from common.db import assert_constraints
from common.validators import NG_PHONE_MESSAGE, validate_ng_phone_number
from identity.enums import Permission
from identity.services import authorize, can_see_project, project_forbidden, project_members, scope_queryset, scope_to_projects

from . import plan_schemas, scoring
from .enums import (
    DAY_OUTCOME_REASONS_LIST,
    DAY_STATUS_NOT_REPORTED,
    DAY_STATUS_UPCOMING,
    MOB13_DAY_OUTCOME_TOOL,
    MOB13_DAY_PLAN_TOOL,
    REASON_AUTO_APPLIED_DAY_OUTCOME,
    DayOutcomeStatus,
    DIPStatus,
    DIPTransport,
    ExperienceBand,
    ImpactLevel,
    IndicatorFact,
    Level,
    PlanStatus,
    Qualification,
    Quadrant,
    ResourceStatus,
    SignOffRole,
)
from .models import (
    ActionPlan,
    AdvocacyPlan,
    CommsPlan,
    DeploymentPlan,
    DIPDayPlan,
    DIPlan,
    DIPPlaceListing,
    Mobilizer,
    MobilizerScreening,
    NeedPrioritization,
    NeedsAssessment,
    ProblemAnalysisEntry,
    ProblemTree,
    ResourceItem,
    ResourceMappingEntry,
    ResourceMobilizationPlan,
    ScoringWeightSet,
    Stakeholder,
    StakeholderMatrix,
    SustainabilityPlan,
    TransitionRoadmap,
)

logger = logging.getLogger(__name__)

# Screening web capture and stakeholder register writes are field-data-capture
# actions, held by the same supervisor/monitor role as community mapping.
CAPTURE_PERMISSION = Permission.EDIT_COMMUNITY_MAPPING


def _authenticated(user: Any) -> bool:
    return user is not None and getattr(user, "is_authenticated", False) and getattr(user, "is_active", False)


def _as_list(value: Any) -> list:
    return [v for v in value if v] if isinstance(value, (list, tuple)) else []


# --------------------------------------------------------------------------- #
# QuadrantService (W-BE-010)
# --------------------------------------------------------------------------- #
class QuadrantService:
    # (influence, interest) → quadrant. High/High=Key Players … Low/Low=Monitor.
    _MATRIX = {
        (Level.HIGH, Level.HIGH): Quadrant.Q1_KEY_PLAYERS,
        (Level.HIGH, Level.LOW): Quadrant.Q2_KEEP_SATISFIED,
        (Level.LOW, Level.HIGH): Quadrant.Q3_KEEP_INFORMED,
        (Level.LOW, Level.LOW): Quadrant.Q4_MONITOR,
    }
    # Reason label adapts to the quadrant (W-MOB05-010).
    _REASON_PROMPT = {
        Quadrant.Q1_KEY_PLAYERS: "Why they are key",
        Quadrant.Q2_KEEP_SATISFIED: "Why influential",
        Quadrant.Q3_KEEP_INFORMED: "Why interested",
        Quadrant.Q4_MONITOR: "Observations",
    }

    @staticmethod
    def derive(influence: str, interest: str) -> str:
        """Pure quadrant derivation; unknown levels fall back to Monitor (Q4)."""
        return QuadrantService._MATRIX.get((influence, interest), Quadrant.Q4_MONITOR)

    @staticmethod
    def reason_prompt(quadrant: str) -> str:
        return QuadrantService._REASON_PROMPT.get(quadrant, "Reason")

    @staticmethod
    def _chip(s: Stakeholder) -> dict:
        return {
            "id": str(s.id),
            "name": s.name,
            "role": s.role_in_community or s.title_designation or "",
            "influence_level": s.influence_level,
            "interest_level": s.interest_level,
        }

    @staticmethod
    def recompute_matrix(community_id) -> StakeholderMatrix:
        """Rebuild and persist a community's quadrant buckets from its stakeholders."""
        buckets: dict[str, list] = {q.value: [] for q in Quadrant}
        stakeholders = list(Stakeholder.objects.filter(community_id=community_id).order_by("name"))
        for s in stakeholders:
            buckets.setdefault(s.quadrant, []).append(QuadrantService._chip(s))
        matrix, _ = StakeholderMatrix.objects.update_or_create(
            community_id=community_id,
            defaults={"data": buckets, "stakeholder_count": len(stakeholders)},
        )
        return matrix

    @staticmethod
    def matrix_payload(community_id) -> dict:
        """Cached buckets (recomputed if missing) + quadrant metadata for render/export."""
        matrix = StakeholderMatrix.objects.filter(community_id=community_id).first()
        if matrix is None:
            matrix = QuadrantService.recompute_matrix(community_id)
        return {
            "community": str(community_id),
            "stakeholder_count": matrix.stakeholder_count,
            "quadrants": [{"key": q.value, "label": q.label, "stakeholders": matrix.data.get(q.value, [])} for q in Quadrant],
        }

    @staticmethod
    def get_matrix(requester, community_id) -> dict:
        """Service entry for the matrix endpoint/exports — auth + geo scope, then the payload."""
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        if not _community_in_scope(requester, community_id):
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "Stakeholder matrix.", "data": QuadrantService.matrix_payload(community_id)}


# --------------------------------------------------------------------------- #
# Community scope helper (via projects.services — no cross-module model import)
# --------------------------------------------------------------------------- #
def _community_in_scope(requester, community_id) -> bool:
    """Is this community inside the caller's geo scope? (W-SYS-002)

    This delegates to `CommunityService.in_scope`, which is the check its name
    claims. It used to be `get_community(...)["success"]` — authentication plus
    existence, no scoping — which is the exact substitution `in_scope`'s own
    docstring warns about: "an existence check wearing a scope check's clothes".
    `monitoring` already used the right one; `mobilization` did not, in 22 places,
    including every plan and stakeholder write. A user scoped to one ward could
    read and write plans for every community on the instance.
    """
    from projects.services import CommunityService

    return CommunityService.in_scope(requester, community_id)


# --------------------------------------------------------------------------- #
# StakeholderService (MOB-05)
# --------------------------------------------------------------------------- #
class StakeholderService:
    @staticmethod
    def _serialize(s: Stakeholder) -> dict:
        return {
            "id": str(s.id),
            "community": str(s.community_id),
            "name": s.name,
            "sex": s.sex,
            "age_category": s.age_category,
            "title_designation": s.title_designation,
            "role_in_community": s.role_in_community,
            "contact": s.contact,
            "is_primary": s.is_primary,
            "is_secondary": s.is_secondary,
            "is_key": s.is_key,
            "influence_level": s.influence_level,
            "interest_level": s.interest_level,
            "quadrant": s.quadrant,
            "quadrant_label": Quadrant(s.quadrant).label if s.quadrant in Quadrant.values else "",
            "reason": s.reason,
            "reason_prompt": QuadrantService.reason_prompt(s.quadrant),
            "engagement_strategy": s.engagement_strategy,
            "notes": s.notes,
            "created_at": s.created_at.isoformat(),
            "from_mobile": s.source_submission_id is not None,
        }

    @staticmethod
    def list_stakeholders(requester, community_id, filters: Optional[dict] = None) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        if not _community_in_scope(requester, community_id):
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        filters = filters or {}
        qs = Stakeholder.objects.filter(community_id=community_id)
        if filters.get("quadrant"):
            qs = qs.filter(quadrant=filters["quadrant"])
        if filters.get("search"):
            qs = qs.filter(name__icontains=filters["search"])
        return {"success": True, "message": "Stakeholders retrieved.", "data": [StakeholderService._serialize(s) for s in qs]}

    @staticmethod
    def _apply(s: Stakeholder, data: dict) -> None:
        influence = data.get("influence_level", s.influence_level)
        interest = data.get("interest_level", s.interest_level)
        s.influence_level = influence
        s.interest_level = interest
        s.quadrant = QuadrantService.derive(influence, interest)
        for field in ("name", "sex", "age_category", "title_designation", "role_in_community", "contact", "is_primary", "is_secondary", "is_key", "reason", "notes"):
            if field in data:
                setattr(s, field, data[field])
        if "engagement_strategy" in data:
            s.engagement_strategy = _as_list(data["engagement_strategy"])

    @staticmethod
    @transaction.atomic
    def create_stakeholder(requester, community_id, data, ip=None) -> dict:
        auth = authorize(requester, CAPTURE_PERMISSION)
        if not auth["success"]:
            return auth
        if not _community_in_scope(requester, community_id):
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        try:
            with transaction.atomic():
                s = Stakeholder(community_id=community_id, created_by=requester if getattr(requester, "pk", None) else None)
                StakeholderService._apply(s, data)
                s.save()
                assert_constraints()
        except IntegrityError:
            return {"success": False, "message": "Invalid community reference.", "error_code": "VALIDATION_ERROR"}
        QuadrantService.recompute_matrix(community_id)
        AuditService.record(actor=requester, verb=AuditVerb.CREATE, entity_type="mobilization.Stakeholder", entity_id=s.id, payload={"community": str(community_id), "quadrant": s.quadrant}, ip=ip)
        return {"success": True, "message": "Stakeholder added.", "http_status": 201, "data": StakeholderService._serialize(s)}

    @staticmethod
    @transaction.atomic
    def update_stakeholder(requester, community_id, stakeholder_id, data, ip=None) -> dict:
        auth = authorize(requester, CAPTURE_PERMISSION)
        if not auth["success"]:
            return auth
        s = Stakeholder.objects.filter(id=stakeholder_id, community_id=community_id).first()
        if not s:
            return {"success": False, "message": "Stakeholder not found.", "error_code": "NOT_FOUND"}
        StakeholderService._apply(s, data)
        s.save()
        QuadrantService.recompute_matrix(community_id)
        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type="mobilization.Stakeholder", entity_id=s.id, payload={"quadrant": s.quadrant}, ip=ip)
        return {"success": True, "message": "Stakeholder updated.", "data": StakeholderService._serialize(s)}

    @staticmethod
    @transaction.atomic
    def delete_stakeholder(requester, community_id, stakeholder_id, ip=None) -> dict:
        auth = authorize(requester, CAPTURE_PERMISSION)
        if not auth["success"]:
            return auth
        s = Stakeholder.objects.filter(id=stakeholder_id, community_id=community_id).first()
        if not s:
            return {"success": False, "message": "Stakeholder not found.", "error_code": "NOT_FOUND"}
        sid = s.id
        s.delete()
        QuadrantService.recompute_matrix(community_id)
        AuditService.record(actor=requester, verb=AuditVerb.DELETE, entity_type="mobilization.Stakeholder", entity_id=sid, ip=ip)
        return {"success": True, "message": "Stakeholder removed.", "data": None}

    # -- CSV/XLSX register export (per community) --------------------------- #
    EXPORT_HEADERS = ["Name", "Sex", "Age category", "Title", "Role", "Contact", "Primary", "Secondary", "Key", "Influence", "Interest", "Quadrant", "Reason", "Engagement strategy", "Notes"]

    @staticmethod
    def export_count(requester, filters=None) -> int:
        cid = (filters or {}).get("community")
        if not cid or not _community_in_scope(requester, cid):
            return 0
        return Stakeholder.objects.filter(community_id=cid).count()

    @staticmethod
    def export_rows(requester, filters=None):
        from .enums import AgeCategory, EngagementStrategy, Level, Sex

        cid = (filters or {}).get("community")
        if not cid or not _community_in_scope(requester, cid):
            return StakeholderService.EXPORT_HEADERS, []
        lvl, sex_m, age_m, strat = dict(Level.choices), dict(Sex.choices), dict(AgeCategory.choices), dict(EngagementStrategy.choices)
        yn = lambda b: "Yes" if b else "No"  # noqa: E731
        rows = [
            {
                "Name": s.name,
                "Sex": sex_m.get(s.sex, s.sex),
                "Age category": age_m.get(s.age_category, s.age_category),
                "Title": s.title_designation,
                "Role": s.role_in_community,
                "Contact": s.contact,
                "Primary": yn(s.is_primary),
                "Secondary": yn(s.is_secondary),
                "Key": yn(s.is_key),
                "Influence": lvl.get(s.influence_level, s.influence_level),
                "Interest": lvl.get(s.interest_level, s.interest_level),
                "Quadrant": Quadrant(s.quadrant).label if s.quadrant in Quadrant.values else s.quadrant,
                "Reason": s.reason,
                "Engagement strategy": ", ".join(strat.get(c, c) for c in (s.engagement_strategy or [])),
                "Notes": s.notes,
            }
            for s in Stakeholder.objects.filter(community_id=cid)
        ]
        return StakeholderService.EXPORT_HEADERS, rows


# --------------------------------------------------------------------------- #
# ScreeningService (MOB-02)
# --------------------------------------------------------------------------- #
_EXPERIENCE_LABEL = dict(ExperienceBand.choices)
_QUALIFICATION_LABEL = dict(Qualification.choices)


class ScreeningService:
    SCALAR_FIELDS = ("name", "email", "phone", "date_of_birth", "residential_address", "settlement_name", "experience_band", "discipline")
    GEO_FIELDS = {"state": "state_id", "lga": "lga_id", "ward": "ward_id", "settlement": "settlement_id"}
    ARRAY_FIELDS = ("qualifications", "trainings", "languages", "core_skills", "it_skills", "applications")

    @staticmethod
    def _serialize(s: MobilizerScreening, *, detail: bool = False) -> dict:
        data = {
            "id": str(s.id),
            "mobilizer": str(s.mobilizer_id) if s.mobilizer_id else None,
            "project": str(s.project_id) if s.project_id else None,
            "name": s.name,
            "phone": s.phone,
            "email": s.email,
            "state": str(s.state_id) if s.state_id else None,
            "lga": str(s.lga_id) if s.lga_id else None,
            "ward": str(s.ward_id) if s.ward_id else None,
            "settlement_name": s.settlement_name,
            "experience_band": s.experience_band,
            "qualifications": s.qualifications,
            "discipline": s.discipline,
            "languages": s.languages,
            "created_at": s.created_at.isoformat(),
            "from_mobile": s.source_submission_id is not None,
        }
        if detail:
            data.update(
                {
                    "state_name": s.state.name_en if s.state_id else "",
                    "lga_name": s.lga.name_en if s.lga_id else "",
                    "ward_name": s.ward.name_en if s.ward_id else "",
                    "date_of_birth": s.date_of_birth.isoformat() if s.date_of_birth else None,
                    "residential_address": s.residential_address,
                    "settlement": str(s.settlement_id) if s.settlement_id else None,
                    "trainings": s.trainings,
                    "core_skills": s.core_skills,
                    "it_skills": s.it_skills,
                    "applications": s.applications,
                    "details": s.details,
                }
            )
        return data

    @staticmethod
    def _scoped_qs(requester, filters: dict):
        qs = MobilizerScreening.objects.all()
        if filters.get("project"):
            # "unassigned" is a first-class answer, not the absence of a filter: the
            # screenings captured before the project anchor existed are exactly the
            # ones somebody has to find in order to attribute them.
            qs = qs.filter(project__isnull=True) if filters["project"] == "unassigned" else qs.filter(project_id=filters["project"])
        if filters.get("state"):
            qs = qs.filter(state_id=filters["state"])
        if filters.get("lga"):
            qs = qs.filter(lga_id=filters["lga"])
        if filters.get("ward"):
            qs = qs.filter(ward_id=filters["ward"])
        if filters.get("experience_band"):
            qs = qs.filter(experience_band=filters["experience_band"])
        if filters.get("qualification"):
            qs = qs.filter(qualifications__contains=[filters["qualification"]])
        if filters.get("language"):
            qs = qs.filter(languages__contains=[filters["language"]])
        if filters.get("discipline"):
            qs = qs.filter(discipline=filters["discipline"])
        if filters.get("search"):
            term = filters["search"]
            from django.db.models import Q

            qs = qs.filter(Q(name__icontains=term) | Q(phone__icontains=term))
        # Project visibility (phase 53): a screening attributed to a project the
        # caller is not on is hidden; an unattributed one is the programme-wide
        # roster and stays visible, so somebody can still attribute it.
        qs = scope_to_projects(requester, qs, "project_id", include_unattributed=True)
        # Geo scope by the screening's own state/LGA/ward assignment.
        return scope_queryset(requester, qs, state_field="state_id", lga_field="lga_id", ward_field="ward_id")

    @staticmethod
    def _summary(rows: list) -> dict:
        from refdata.services import option_labels

        discipline_label = option_labels(["disciplines"]).get("disciplines", {})
        by_discipline: dict[str, int] = {}
        by_qualification: dict[str, int] = {}
        by_experience: dict[str, int] = {}
        by_lga: dict[str, int] = {}
        for s in rows:
            for code in s.qualifications or []:
                label = _QUALIFICATION_LABEL.get(code, code)
                by_qualification[label] = by_qualification.get(label, 0) + 1
            discipline = discipline_label.get(s.discipline, s.discipline or "Unspecified")
            by_discipline[discipline] = by_discipline.get(discipline, 0) + 1
            band = _EXPERIENCE_LABEL.get(s.experience_band, s.experience_band or "Unspecified")
            by_experience[band] = by_experience.get(band, 0) + 1
            lga = s.lga.name_en if s.lga_id else "Unspecified"
            by_lga[lga] = by_lga.get(lga, 0) + 1
        return {"total": len(rows), "by_qualification": by_qualification, "by_discipline": by_discipline, "by_experience": by_experience, "by_lga": by_lga}

    @staticmethod
    def list_screenings(requester, filters: Optional[dict] = None) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        rows = list(ScreeningService._scoped_qs(requester, filters or {}).select_related("lga"))
        return {
            "success": True,
            "message": "Screenings retrieved.",
            "data": {"results": [ScreeningService._serialize(s) for s in rows], "summary": ScreeningService._summary(rows)},
        }

    @staticmethod
    def get_screening(requester, screening_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        s = MobilizerScreening.objects.select_related("state", "lga", "ward").filter(id=screening_id).first()
        if not s:
            return {"success": False, "message": "Screening not found.", "error_code": "NOT_FOUND"}
        if s.project_id and not can_see_project(requester, s.project_id):
            return project_forbidden("You do not have permission to view this screening.")
        return {"success": True, "message": "Screening retrieved.", "data": ScreeningService._serialize(s, detail=True)}

    # -- CSV/XLSX list export (W-MOB02-020) via reporting.ExportService ------ #
    EXPORT_HEADERS = ["Name", "Phone", "Email", "State", "LGA", "Ward", "Settlement", "Experience", "Qualifications", "Discipline", "Languages"]

    @staticmethod
    def export_count(requester, filters=None) -> int:
        if not _authenticated(requester):
            return 0
        return ScreeningService._scoped_qs(requester, filters or {}).count()

    @staticmethod
    def export_rows(requester, filters=None):
        from .enums import Language, Qualification

        from refdata.services import option_labels

        qmap, lmap, exp = dict(Qualification.choices), dict(Language.choices), _EXPERIENCE_LABEL
        dmap = option_labels(["disciplines"]).get("disciplines", {})
        if not _authenticated(requester):
            return ScreeningService.EXPORT_HEADERS, []
        qs = ScreeningService._scoped_qs(requester, filters or {}).select_related("state", "lga", "ward")
        rows = [
            {
                "Name": s.name,
                "Phone": s.phone,
                "Email": s.email,
                "State": s.state.name_en if s.state_id else "",
                "LGA": s.lga.name_en if s.lga_id else "",
                "Ward": s.ward.name_en if s.ward_id else "",
                "Settlement": s.settlement_name,
                "Experience": exp.get(s.experience_band, s.experience_band),
                "Qualifications": ", ".join(qmap.get(c, c) for c in (s.qualifications or [])),
                "Discipline": dmap.get(s.discipline, s.discipline),
                "Languages": ", ".join(lmap.get(c, c) for c in (s.languages or [])),
            }
            for s in qs
        ]
        return ScreeningService.EXPORT_HEADERS, rows

    @staticmethod
    def _link_mobilizer(name: str, phone: str, email: str, creator) -> Optional[Mobilizer]:
        """Link to an existing person by phone, else create one (W-MOB02-040)."""
        phone = (phone or "").strip()
        if phone:
            existing = Mobilizer.objects.filter(phone=phone).first()
            if existing:
                return existing
        return Mobilizer.objects.create(name=name or "Unnamed", phone=phone, email=email or "", created_by=creator)

    @staticmethod
    def _assign(s: MobilizerScreening, data: dict) -> None:
        for field in ScreeningService.SCALAR_FIELDS:
            if field in data and data[field] is not None:
                setattr(s, field, data[field])
        for src, attr in ScreeningService.GEO_FIELDS.items():
            if src in data:
                setattr(s, attr, data[src])
        # Web capture may state the project; mobile has it set from the submission
        # anchor before this runs, so an absent key must leave it alone rather than
        # blank it on every subsequent edit.
        if "project" in data:
            s.project_id = data["project"]
        for field in ScreeningService.ARRAY_FIELDS:
            if field in data:
                setattr(s, field, _as_list(data[field]))
        if "details" in data and isinstance(data["details"], dict):
            s.details = data["details"]

    @staticmethod
    @transaction.atomic
    def create_screening(requester, data, ip=None) -> dict:
        """Web capture path (W-MOB02-030) — produces the same shape as materialization."""
        auth = authorize(requester, CAPTURE_PERMISSION)
        if not auth["success"]:
            return auth
        creator = requester if getattr(requester, "pk", None) else None
        try:
            # The savepoint + explicit constraint check is what makes the handler below
            # reachable: Django's FKs are DEFERRABLE INITIALLY DEFERRED (common/db.py).
            with transaction.atomic():
                s = MobilizerScreening(created_by=creator)
                ScreeningService._assign(s, data)
                s.mobilizer = ScreeningService._link_mobilizer(s.name, s.phone, s.email, creator)
                s.save()
                assert_constraints()
        except IntegrityError:
            return {"success": False, "message": "Invalid geo reference (state/LGA/ward/settlement).", "error_code": "VALIDATION_ERROR"}
        AuditService.record(actor=requester, verb=AuditVerb.CREATE, entity_type="mobilization.MobilizerScreening", entity_id=s.id, payload={"name": s.name}, ip=ip)
        return {"success": True, "message": "Screening recorded.", "http_status": 201, "data": ScreeningService._serialize(s, detail=True)}

    @staticmethod
    @transaction.atomic
    def update_screening(requester, screening_id, data, ip=None) -> dict:
        auth = authorize(requester, CAPTURE_PERMISSION)
        if not auth["success"]:
            return auth
        s = MobilizerScreening.objects.filter(id=screening_id).first()
        if not s:
            return {"success": False, "message": "Screening not found.", "error_code": "NOT_FOUND"}
        if s.project_id and not can_see_project(requester, s.project_id):
            return project_forbidden("You do not have permission to view this screening.")
        try:
            with transaction.atomic():
                ScreeningService._assign(s, data)
                s.save()
                assert_constraints()
        except IntegrityError:
            return {"success": False, "message": "Invalid geo reference.", "error_code": "VALIDATION_ERROR"}
        s.refresh_from_db()  # drop FK caches invalidated by the reassignment
        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type="mobilization.MobilizerScreening", entity_id=s.id, payload={"name": s.name}, ip=ip)
        return {"success": True, "message": "Screening updated.", "data": ScreeningService._serialize(s, detail=True)}

    @staticmethod
    @transaction.atomic
    def delete_screening(requester, screening_id, ip=None) -> dict:
        auth = authorize(requester, CAPTURE_PERMISSION)
        if not auth["success"]:
            return auth
        s = MobilizerScreening.objects.filter(id=screening_id).first()
        if not s:
            return {"success": False, "message": "Screening not found.", "error_code": "NOT_FOUND"}
        if s.project_id and not can_see_project(requester, s.project_id):
            return project_forbidden("You do not have permission to view this screening.")
        sid = s.id
        s.delete()
        AuditService.record(actor=requester, verb=AuditVerb.DELETE, entity_type="mobilization.MobilizerScreening", entity_id=sid, ip=ip)
        return {"success": True, "message": "Screening deleted.", "data": None}


# --------------------------------------------------------------------------- #
# ScoringService (W-BE-011) — thin public façade over the pure scoring module
# --------------------------------------------------------------------------- #
class ScoringService:
    """Public interface to the deterministic deficit scoring (mobilization.scoring)."""

    score = staticmethod(scoring.score)
    default_weights = staticmethod(scoring.default_weights)
    constants = staticmethod(scoring.scoring_constants)
    scores_match = staticmethod(scoring.scores_match)


# --------------------------------------------------------------------------- #
# WeightSetService (W-MOB09-040) — versioned, instance-editable scoring weights
# --------------------------------------------------------------------------- #
# Editing scoring config is a settings-level action, held by the same role as
# form publication (Programme Manager / super admin).
WEIGHTSET_PERMISSION = Permission.MANAGE_FORMS


class WeightSetService:
    @staticmethod
    def _serialize(ws: ScoringWeightSet) -> dict:
        return {"version": ws.version, "label": ws.label, "weights": ws.weights, "notes": ws.notes, "created_at": ws.created_at.isoformat()}

    @staticmethod
    def current() -> ScoringWeightSet:
        """Highest-version weight-set; seeds v1 from defaults if the table is empty."""
        ws = ScoringWeightSet.objects.order_by("-version").first()
        if ws is None:
            ws = ScoringWeightSet.objects.create(version=1, label="v1 (SRD defaults)", weights=scoring.default_weights())
        return ws

    @staticmethod
    def weights_for(version) -> Optional[dict]:
        ws = ScoringWeightSet.objects.filter(version=version).first()
        return ws.weights if ws else None

    @staticmethod
    def list_versions(requester) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        rows = [WeightSetService._serialize(ws) for ws in ScoringWeightSet.objects.all()]
        return {"success": True, "message": "Weight-sets retrieved.", "data": {"current_version": WeightSetService.current().version, "versions": rows}}

    @staticmethod
    def get_current(requester) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        return {"success": True, "message": "Current weight-set.", "data": WeightSetService._serialize(WeightSetService.current())}

    @staticmethod
    @transaction.atomic
    def create_version(requester, weights: dict, label: str = "", notes: str = "", ip=None) -> dict:
        """Publish a NEW weight-set version (old assessments keep their version)."""
        auth = authorize(requester, WEIGHTSET_PERMISSION)
        if not auth["success"]:
            return auth
        if not isinstance(weights, dict) or not weights:
            return {"success": False, "message": "A weights map is required.", "error_code": "VALIDATION_ERROR"}
        next_version = (ScoringWeightSet.objects.order_by("-version").values_list("version", flat=True).first() or 0) + 1
        ws = ScoringWeightSet.objects.create(version=next_version, label=label or f"v{next_version}", weights=weights, notes=notes, created_by=requester if getattr(requester, "pk", None) else None)
        AuditService.record(actor=requester, verb=AuditVerb.CREATE, entity_type="mobilization.ScoringWeightSet", entity_id=ws.id, payload={"version": next_version}, ip=ip)
        return {"success": True, "message": f"Weight-set v{next_version} published.", "http_status": 201, "data": WeightSetService._serialize(ws)}

    @staticmethod
    def preview(requester, sections: dict, weights: Optional[dict] = None) -> dict:
        """Live preview: score a sample assessment against a candidate weight-set (W-MOB09-040)."""
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        result = scoring.score(sections or {}, weights or WeightSetService.current().weights)
        return {"success": True, "message": "Scoring preview.", "data": result}

    @staticmethod
    def reference_payload() -> list:
        """Weight-sets + shared constants for the sync reference stream (W-BE-011)."""
        constants = scoring.scoring_constants()
        return [{"version": ws.version, "weights": ws.weights, "constants": constants} for ws in ScoringWeightSet.objects.all()]


# --------------------------------------------------------------------------- #
# NeedsAssessmentService (MOB-09)
# --------------------------------------------------------------------------- #
class NeedsAssessmentService:
    @staticmethod
    def _serialize(a: NeedsAssessment, *, detail: bool = False) -> dict:
        data = {
            "id": str(a.id),
            "community": str(a.community_id),
            "weightset_version": a.weightset_version,
            "normalized": a.normalized,
            "suggested_ranking": a.suggested_ranking,
            "final_ranking": a.final_ranking,
            "score_mismatch": a.score_mismatch,
            "created_at": a.created_at.isoformat(),
            "from_mobile": a.source_submission_id is not None,
        }
        if detail:
            data.update(
                {
                    "sections": a.sections,
                    "sector_scores": a.sector_scores,
                    "max_possible": a.max_possible,
                    "device_normalized": a.device_normalized,
                    "override_justification": a.override_justification,
                    "identified_needs": a.identified_needs,
                    "completed_by": {
                        "name": a.completed_by_name,
                        "org": a.completed_by_org,
                        "designation": a.completed_by_designation,
                        "date": a.completed_date.isoformat() if a.completed_date else None,
                    },
                }
            )
        return data

    @staticmethod
    def list_assessments(requester, community_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        if not _community_in_scope(requester, community_id):
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        rows = NeedsAssessment.objects.filter(community_id=community_id)
        return {"success": True, "message": "Needs assessments retrieved.", "data": [NeedsAssessmentService._serialize(a) for a in rows]}

    @staticmethod
    def get_assessment(requester, assessment_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        a = NeedsAssessment.objects.filter(id=assessment_id).first()
        if not a:
            return {"success": False, "message": "Needs assessment not found.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "Needs assessment retrieved.", "data": NeedsAssessmentService._serialize(a, detail=True)}

    @staticmethod
    @transaction.atomic
    def set_override(requester, assessment_id, final_ranking, justification: str = "", ip=None) -> dict:
        """Override the suggested ranking (W-MOB09-050). A changed ranking requires justification."""
        auth = authorize(requester, CAPTURE_PERMISSION)
        if not auth["success"]:
            return auth
        a = NeedsAssessment.objects.filter(id=assessment_id).first()
        if not a:
            return {"success": False, "message": "Needs assessment not found.", "error_code": "NOT_FOUND"}
        final_ranking = list(final_ranking or [])
        if set(final_ranking) != set(a.suggested_ranking):
            return {"success": False, "message": "Final ranking must contain exactly the same sectors as the suggested ranking.", "error_code": "VALIDATION_ERROR"}
        if final_ranking != a.suggested_ranking and not justification.strip():
            return {"success": False, "message": "A justification is required to override the suggested ranking.", "error_code": "VALIDATION_ERROR"}
        a.final_ranking = final_ranking
        a.override_justification = justification.strip()
        a.save(update_fields=["final_ranking", "override_justification", "updated_at"])
        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type="mobilization.NeedsAssessment", entity_id=a.id, payload={"override": final_ranking}, ip=ip)
        return {"success": True, "message": "Ranking updated.", "data": NeedsAssessmentService._serialize(a, detail=True)}


# --------------------------------------------------------------------------- #
# NeedPrioritizationService (MOB-10)
# --------------------------------------------------------------------------- #
_IMPACT_POINTS = {ImpactLevel.HIGH: 3, ImpactLevel.MEDIUM: 2, ImpactLevel.LOW: 1}


class NeedPrioritizationService:
    @staticmethod
    def rank(items: list, sector_normalized: Optional[dict] = None) -> list:
        """Score + rank need items (W-MOB10-010).

        score = impact(H3/M2/L1) + actionable(yes 1) + resources(available 1);
        ties broken by impact, then the source assessment's sector deficit score.
        """
        sector_normalized = sector_normalized or {}
        scored = []
        for item in items or []:
            impact = item.get("negative_impact")
            impact_points = _IMPACT_POINTS.get(impact, 0)
            actionable = 1 if item.get("actionable") == "yes" else 0
            resources = 1 if item.get("resources") == "available" else 0
            total = impact_points + actionable + resources
            # `canonical_sector` and not a bare lookup: the sector picker publishes
            # `livelihoods` where the scoring vocabulary says `livelihood`, so that
            # sector's deficit silently read 0.0 and its tie-break never applied.
            # Invisible until D4 was fixed, because until then every assessment link
            # was NULL and *every* sector scored 0.0 (mobile
            # docs/BACKEND_SCORING_FIXES.md, D3).
            sector_key = scoring.canonical_sector(item.get("sector"))
            scored.append({**item, "impact_points": impact_points, "score": total, "sector_score": sector_normalized.get(sector_key, 0.0) if sector_key else 0.0})
        scored.sort(key=lambda r: (-r["score"], -r["impact_points"], -r["sector_score"]))
        for rank, row in enumerate(scored, start=1):
            row["rank"] = rank
            row.pop("impact_points", None)
        return scored

    @staticmethod
    def _serialize(p: NeedPrioritization) -> dict:
        return {
            "id": str(p.id),
            "community": str(p.community_id),
            "assessment": str(p.assessment_id) if p.assessment_id else None,
            "items": p.items,
            "created_at": p.created_at.isoformat(),
            "from_mobile": p.source_submission_id is not None,
        }

    @staticmethod
    def list_prioritizations(requester, community_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        if not _community_in_scope(requester, community_id):
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        rows = NeedPrioritization.objects.filter(community_id=community_id)
        return {"success": True, "message": "Prioritizations retrieved.", "data": [NeedPrioritizationService._serialize(p) for p in rows]}


# --------------------------------------------------------------------------- #
# ResourceService (MOB-07)
# --------------------------------------------------------------------------- #
class ResourceService:
    EXPORT_HEADERS = ["community", "resource_type_name", "available", "status", "location", "owned_managed_by", "description", "utilization_plan"]

    @staticmethod
    def _item(i: ResourceItem) -> dict:
        return {
            "id": str(i.id),
            "resource_type_name": i.resource_type_name,
            "available": i.available,
            "description": i.description,
            "status": i.status,
            "location": i.location,
            "owned_managed_by": i.owned_managed_by,
            "utilization_plan": i.utilization_plan,
        }

    @staticmethod
    def list_resources(requester, community_id, filters: Optional[dict] = None) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        if not _community_in_scope(requester, community_id):
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        filters = filters or {}
        items = ResourceItem.objects.filter(entry__community_id=community_id)
        if filters.get("status"):
            items = items.filter(status=filters["status"])
        if filters.get("available") in ("true", "false"):
            items = items.filter(available=(filters["available"] == "true"))
        if filters.get("search"):
            from common.search import search_q

            items = items.filter(search_q(filters["search"], ["resource_type_name", "location", "owned_managed_by", "description"]))
        return {"success": True, "message": "Resources retrieved.", "data": [ResourceService._item(i) for i in items]}

    # -- CSV export (W-MOB07-010) via reporting.ExportService ---------------- #
    @staticmethod
    def _export_qs(requester, filters: Optional[dict] = None):
        filters = filters or {}
        qs = ResourceItem.objects.select_related("entry", "entry__community")
        if filters.get("community"):
            qs = qs.filter(entry__community_id=filters["community"])
        if filters.get("status"):
            qs = qs.filter(status=filters["status"])
        if filters.get("available") in ("true", "false"):
            qs = qs.filter(available=(filters["available"] == "true"))
        return scope_queryset(
            requester, qs, state_field="entry__community__state_id", lga_field="entry__community__lga_id", ward_field="entry__community__ward_id", project_field="entry__community__project_id"
        )

    @staticmethod
    def export_count(requester, filters: Optional[dict] = None) -> int:
        return ResourceService._export_qs(requester, filters).count()

    @staticmethod
    def export_rows(requester, filters: Optional[dict] = None):
        qs = ResourceService._export_qs(requester, filters)
        rows = [
            {
                "community": i.entry.community.settlement_name,
                "resource_type_name": i.resource_type_name,
                "available": "Yes" if i.available else "No",
                "status": i.status,
                "location": i.location,
                "owned_managed_by": i.owned_managed_by,
                "description": i.description,
                "utilization_plan": i.utilization_plan,
            }
            for i in qs
        ]
        return ResourceService.EXPORT_HEADERS, rows

    @staticmethod
    def resources_for_prefill(community_id) -> list:
        """Distinct resource items for Advocacy/Resource-Mobilization prefill (W-MOB07-020, Phase 10)."""
        seen, out = set(), []
        for i in ResourceItem.objects.filter(entry__community_id=community_id).order_by("resource_type_name"):
            key = i.resource_type_name.strip().lower()
            if key and key not in seen:
                seen.add(key)
                out.append({"resource_type_name": i.resource_type_name, "status": i.status, "owned_managed_by": i.owned_managed_by})
        return out


# --------------------------------------------------------------------------- #
# ProblemTreeService (MOB-11) + root-cause auto-offer (W-MOB11-020)
# --------------------------------------------------------------------------- #
class ProblemTreeService:
    MAX_DEPTH = 2

    @staticmethod
    def validate_tree(nodes) -> dict:
        """Reject trees deeper than 2 levels (a node's children may not have children)."""
        if not isinstance(nodes, list):
            return {"valid": False, "error": "Expected a list of nodes."}
        for node in nodes:
            if not isinstance(node, dict) or not str(node.get("text", "")).strip():
                return {"valid": False, "error": "Each node needs non-empty text."}
            children = node.get("children") or []
            if not isinstance(children, list):
                return {"valid": False, "error": "children must be a list."}
            for child in children:
                if not isinstance(child, dict) or not str(child.get("text", "")).strip():
                    return {"valid": False, "error": "Each sub-node needs non-empty text."}
                if child.get("children"):
                    return {"valid": False, "error": "Trees may be at most 2 levels deep."}
        return {"valid": True}

    @staticmethod
    def _normalize(nodes) -> list:
        """Coerce arbitrary input into a ≤2-level [{text, children:[{text}]}] shape (defensive)."""
        out = []
        for node in nodes or []:
            if isinstance(node, str):
                out.append({"text": node, "children": []})
            elif isinstance(node, dict) and str(node.get("text", "")).strip():
                children = [{"text": c["text"]} for c in (node.get("children") or []) if isinstance(c, dict) and str(c.get("text", "")).strip()]
                out.append({"text": node["text"], "children": children})
        return out

    @staticmethod
    def _serialize(t: ProblemTree) -> dict:
        return {
            "id": str(t.id),
            "community": str(t.community_id),
            "core_problem": t.core_problem,
            "causes": t.causes,
            "effects": t.effects,
            "created_at": t.created_at.isoformat(),
            "from_mobile": t.source_submission_id is not None,
        }

    @staticmethod
    def list_trees(requester, community_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        if not _community_in_scope(requester, community_id):
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "Problem trees retrieved.", "data": [ProblemTreeService._serialize(t) for t in ProblemTree.objects.filter(community_id=community_id)]}

    @staticmethod
    def get_tree(requester, tree_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        t = ProblemTree.objects.filter(id=tree_id).first()
        if not t:
            return {"success": False, "message": "Problem tree not found.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "Problem tree retrieved.", "data": ProblemTreeService._serialize(t)}

    @staticmethod
    def root_causes(requester, community_id) -> dict:
        """Distinct root causes from the community's (approved) problem trees, for
        auto-offer into Problem Analysis (W-MOB11-020). Trees only exist post-approval."""
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        if not _community_in_scope(requester, community_id):
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        seen, causes = set(), []
        for t in ProblemTree.objects.filter(community_id=community_id):
            for node in t.causes or []:
                for text in [node.get("text", "")] + [c.get("text", "") for c in (node.get("children") or [])]:
                    key = text.strip().lower()
                    if key and key not in seen:
                        seen.add(key)
                        causes.append(text)
        return {"success": True, "message": "Root causes.", "data": causes}


# --------------------------------------------------------------------------- #
# ProblemAnalysisService (MOB-12)
# --------------------------------------------------------------------------- #
class ProblemAnalysisService:
    @staticmethod
    def _serialize(e: ProblemAnalysisEntry) -> dict:
        return {
            "id": str(e.id),
            "community": str(e.community_id),
            "completed_by": e.completed_by,
            "rows": e.rows,
            "created_at": e.created_at.isoformat(),
            "from_mobile": e.source_submission_id is not None,
        }

    @staticmethod
    def list_analyses(requester, community_id, filters: Optional[dict] = None) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        if not _community_in_scope(requester, community_id):
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        filters = filters or {}
        entries = [ProblemAnalysisService._serialize(e) for e in ProblemAnalysisEntry.objects.filter(community_id=community_id)]
        # Row-level filters (category/priority) applied to the JSONB rows.
        category, priority = filters.get("category"), filters.get("priority")
        if category or priority:
            for entry in entries:
                entry["rows"] = [r for r in entry["rows"] if (not category or r.get("category") == category) and (not priority or r.get("priority_level") == priority)]
        return {"success": True, "message": "Problem analyses retrieved.", "data": entries}

    # -- CSV/XLSX export (flatten all rows for the community) ---------------- #
    EXPORT_HEADERS = ["Stakeholder", "Reported problem", "Root causes", "Consequences", "Category", "Priority", "Proposed action", "Responsible persons", "Timeline"]

    @staticmethod
    def export_count(requester, filters=None) -> int:
        cid = (filters or {}).get("community")
        if not cid or not _community_in_scope(requester, cid):
            return 0
        return sum(len(e.rows or []) for e in ProblemAnalysisEntry.objects.filter(community_id=cid))

    @staticmethod
    def export_rows(requester, filters=None):
        cid = (filters or {}).get("community")
        if not cid or not _community_in_scope(requester, cid):
            return ProblemAnalysisService.EXPORT_HEADERS, []
        rows = []
        for entry in ProblemAnalysisEntry.objects.filter(community_id=cid):
            for r in entry.rows or []:
                rows.append(
                    {
                        "Stakeholder": r.get("stakeholder_name", ""),
                        "Reported problem": r.get("reported_problem", ""),
                        "Root causes": r.get("root_causes", ""),
                        "Consequences": r.get("consequences", ""),
                        "Category": (r.get("category") or "").title(),
                        "Priority": (r.get("priority_level") or "").title(),
                        "Proposed action": r.get("proposed_action", ""),
                        "Responsible persons": r.get("responsible_persons", ""),
                        "Timeline": r.get("timeline", ""),
                    }
                )
        return ProblemAnalysisService.EXPORT_HEADERS, rows


# --------------------------------------------------------------------------- #
# Web-owned plan tools (MOB-08 / MOB-14 / MOB-15) + PrefillService (W-BE-012)
# --------------------------------------------------------------------------- #
PLAN_PERMISSION = Permission.EDIT_COMMUNITY_MAPPING


def _to_number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _month_range(start: str, end: str) -> str:
    """A MOB-18 row's two `YYYY-MM` columns as the one string MON-03's grid carries.

    The tracker keeps `timeline` as a single free-text column (it predates MOB-18's
    range by a phase), so the two halves have to meet somewhere. They meet here, and
    the value stays `YYYY-MM` rather than becoming a locale-formatted month name: it is
    displayed verbatim by the web grid *and* the handset, and a stored localized string
    would be wrong in the other locale.

    `2026-09 – 2026-10`, or one month when the range is a single month or only one half
    was given. Rendered in the order stored, never reordered: an end before its start is
    a data problem worth seeing, and MOB-18's `date_range` control already refuses one at
    capture, so a reversed pair means somebody typed it into the web grid on purpose.
    """
    a, b = (start or "").strip(), (end or "").strip()
    if a and b and a != b:
        return f"{a} – {b}"
    return a or b


class PlanService:
    """One editable grid per community per tool. Autosave persists a DRAFT;
    finalize requires the rows to pass their schema. Header columns differ per
    tool; `organization_name` is auto-filled from the org profile (MOB-08/14)."""

    _MODELS = {
        "action": ActionPlan,
        "resource_mobilization": ResourceMobilizationPlan,
        "advocacy": AdvocacyPlan,
        "deployment": DeploymentPlan,
        "comms": CommsPlan,
        "transition": TransitionRoadmap,
        "sustainability": SustainabilityPlan,
    }
    _HEADER = {
        "action": ("completed_by",),
        "resource_mobilization": ("activity_title", "activity_location", "activity_start", "activity_end"),
        "advocacy": (),
        "deployment": (),
        "comms": ("activity_title", "activity_start", "activity_end"),
        "transition": ("program_title",),
        "sustainability": ("project_title", "project_closure_date"),
    }
    _HAS_ORG = {"action", "resource_mobilization", "deployment", "comms", "transition", "sustainability"}
    _DATE_FIELDS = {"activity_start", "activity_end", "project_closure_date"}

    @staticmethod
    def _serialize(plan, kind: str) -> dict:
        data = {
            "kind": kind,
            "community": str(plan.community_id),
            "status": plan.status,
            "version": plan.version,
            "rows": plan.rows,
            "updated_at": plan.updated_at.isoformat() if plan.updated_at else None,
        }
        for field in PlanService._HEADER[kind]:
            value = getattr(plan, field)
            data[field] = value.isoformat() if hasattr(value, "isoformat") and value else (value or "")
        if kind in PlanService._HAS_ORG:
            data["organization_name"] = plan.organization_name
        if kind == "action":
            data["status_rollup"] = PlanService._action_rollup(plan.rows)
        if kind == "advocacy":
            data["progress"] = PlanService._advocacy_progress(plan.rows)
        if kind == "sustainability":
            data["readiness"] = PlanService._readiness_donut(plan.rows)
        return data

    @staticmethod
    def _readiness_donut(rows) -> dict:
        """Yes/Partly/No distribution across the ten sustainability areas (W-MOB19-010).

        The one status roll-up in this codebase that stays a fixed set, because
        `readiness_status` is `closed` (phase 32) rather than made total like the
        others. W-MOB19-010 names the three values, the donut assigns them meaning
        through colour — green, amber, red — and a fourth value has neither a colour nor
        a place on a Yes/Partly/No scale. The vocabulary is still relabel-and-reorder,
        so an admin can call it "Partially" if they want.
        """
        from refdata.services import code_tally

        return code_tally((row.get("readiness_status") for row in rows or []), "readiness_status")

    @staticmethod
    def _action_rollup(rows) -> dict:
        """The MOB-08 plan's own status chips, keyed by whatever the list holds."""
        from refdata.services import code_tally

        return code_tally((row.get("status") for row in rows or []), "plan_activity_status")

    @staticmethod
    def _advocacy_progress(rows) -> dict:
        from refdata.services import code_tally

        by_status = code_tally((row.get("progress_status") for row in rows or []), "progress_status")
        total = 0.0
        for row in rows or []:
            amount = _to_number(row.get("actual_contribution"))
            if amount:
                total += amount
        return {"by_status": by_status, "contributions_total": total}

    @staticmethod
    def transition_roadmap_rows_for_tracker(requester, community_id) -> list:
        """MOB-18 → MON-03 prefill (W-MON-002/003): the community's FINAL
        (approved) Transition Road Map rows, mapped to Transition-Tracker
        columns. Approved-only (only FINAL plans feed prefill). Consumed by the
        monitoring module through this service — never its models (W-BE-001)."""
        if not _community_in_scope(requester, community_id):
            return []
        plan = TransitionRoadmap.objects.filter(community_id=community_id, status=PlanStatus.FINAL).first()
        if not plan:
            return []
        mapped = []
        for row in plan.rows or []:
            if not (row.get("activity") or "").strip():
                continue
            mapped.append(
                {
                    # The plan row's stable identity, so the tracker sync matches on
                    # it rather than guessing from the activity text (W-MOB08-050).
                    "plan_row_id": row.get(plan_schemas.ROW_ID_KEY, ""),
                    "activity": row.get("activity", ""),
                    "activity_date": "",
                    "status": "planned",
                    "follow_up_action": "",
                    "responsible": row.get("responsible_persons_team", ""),
                    # Both halves, since MOB-18 captures a range (phase 33). Reading
                    # only `timeline_start` showed a Sep–Oct activity as "2026-09" on
                    # the handset, which is the plan's own dates quietly halved.
                    "timeline": _month_range(row.get("timeline_start", ""), row.get("timeline_end", "")),
                }
            )
        return mapped

    @staticmethod
    def action_plan_rows_for_tracker(requester, community_id) -> list:
        """MOB-08 → MON-01 prefill (W-MON-002): the community's FINAL (approved)
        Action Plan rows, mapped to Implementation-Tracker columns. Approved-only
        by construction (only FINAL plans feed prefill). Consumed by the
        monitoring module through this service — never its models (W-BE-001).

        The workbook names the source as a "Monitoring Plan template in the
        Mobilization component"; no distinct such tool exists, so MOB-08 Action
        Planning is the agreed source (pending eHA — see docs/monitoring-
        component-explained.md). Only columns with a genuine MOB-08 counterpart
        are seeded; MON-01 columns MOB-08 does not carry (activity_description,
        start/end dates, frequency_of_reporting) are left blank-but-editable, so
        the manager completes them (seeded fields stay editable, W-MON-002)."""
        if not _community_in_scope(requester, community_id):
            return []
        plan = ActionPlan.objects.filter(community_id=community_id, status=PlanStatus.FINAL).first()
        if not plan:
            return []
        mapped = []
        for row in plan.rows or []:
            if not (row.get("activity") or "").strip():
                continue
            mapped.append(
                {
                    # The plan row's stable identity, so the tracker sync matches on
                    # it rather than guessing from the activity text (W-MOB08-050).
                    "plan_row_id": row.get(plan_schemas.ROW_ID_KEY, ""),
                    "activity": row.get("activity", ""),
                    "activity_description": "",  # MOB-08 has no description column
                    "objective": row.get("objective", ""),
                    "start_date": "",  # MOB-08 carries a free-text timeline, not dates
                    "end_date": "",
                    "status": row.get("status") or "planned",
                    "frequency_of_reporting": "",  # M&E-plan field absent from MOB-08
                    "mov": row.get("mov", ""),
                    "responsible": row.get("responsible_person_team", ""),
                }
            )
        return mapped

    @staticmethod
    def communities_with_approved_plan(requester, kind: str) -> list:
        """Ids of the in-scope communities whose plan of `kind` is FINAL — what the
        tracker backfill walks (`sync_plan_trackers`)."""
        if kind not in PlanService._MODELS or not _authenticated(requester):
            return []
        final = PlanService._MODELS[kind].objects.filter(status=PlanStatus.FINAL)
        qs = scope_queryset(requester, final, state_field="community__state_id", lga_field="community__lga_id", ward_field="community__ward_id", project_field="community__project_id")
        return [str(c) for c in qs.values_list("community_id", flat=True)]

    @staticmethod
    def get_plan(requester, community_id, kind: str) -> dict:
        if kind not in PlanService._MODELS:
            return {"success": False, "message": "Unknown plan type.", "error_code": "NOT_FOUND"}
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        if not _community_in_scope(requester, community_id):
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        model = PlanService._MODELS[kind]
        plan = model.objects.filter(community_id=community_id).first()
        if plan is None:
            plan = model(community_id=community_id)
            if kind in PlanService._HAS_ORG:
                plan.organization_name = PlanService._org_name(requester)
            if kind == "sustainability":
                plan.rows = plan_schemas.seed_sustainability_rows()  # ten fixed areas seeded on create (MOB-19)
            plan.save()
        return {"success": True, "message": "Plan retrieved.", "data": PlanService._serialize(plan, kind)}

    @staticmethod
    def _org_name(requester) -> str:
        from organization.services import OrganizationService

        return OrganizationService.get_profile(requester)["data"].get("org_name", "") or ""

    @staticmethod
    @transaction.atomic
    def save_plan(requester, community_id, kind: str, data: dict, finalize: bool = False, reopen: bool = False, expected_version=None, ip=None) -> dict:
        """Save a plan grid (W-BE-016, FR-W-030).

        Three properties this method has to hold, each of which it did not:

        * **`finalize` is a one-way publish.** It used to be
          `status = FINAL if finalize else DRAFT`, and the web autosaves the whole
          grid every 10s with `finalize=False` — so touching a finalized plan
          un-published it within ten seconds, silently. Everything downstream
          filters on FINAL (MON-01 seeding, MOB-18 prefill,
          `reporting.facts.planned_activities`), so the plan simply went quiet.
          `False`/absent now means "not now", never "un-publish"; `reopen=True` is
          the only way out of FINAL. That also makes the already-deployed frontend
          harmless the moment this lands, with no coordinated deploy.
        * **A write that leaves the plan FINAL re-validates.** Otherwise
          "preserve the status" is its own hole: a FINAL plan — the one feeding
          every approved-only consumer — could be edited into an invalid state
          without ever passing the gate.
        * **The whole-grid write is guarded by a version token.** `rows` is
          replaced wholesale, so a stale editor's buffer erased anything added
          since it loaded — including a field worker's approved activity, which is
          exactly the write this has to protect. `expected_version` mismatch
          refuses with the current plan attached, the same shape
          `rows.apply_row_patch` uses for a stale row. `None` means unconditional
          and is for internal callers (seeds, the materializer); the HTTP boundary
          requires it.
        """
        if kind not in PlanService._MODELS:
            return {"success": False, "message": "Unknown plan type.", "error_code": "NOT_FOUND"}
        auth = authorize(requester, PLAN_PERMISSION)
        if not auth["success"]:
            return auth
        if not _community_in_scope(requester, community_id):
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        if finalize and reopen:
            return {"success": False, "message": "A plan cannot be finalized and reopened in the same save.", "error_code": "VALIDATION_ERROR"}

        model = PlanService._MODELS[kind]
        # `select_for_update` so a web save and an approval materializer serialize
        # against each other instead of racing inside two atomic blocks.
        plan = model.objects.select_for_update().filter(community_id=community_id).first()
        if plan is None:
            plan = model(community_id=community_id, created_by=requester if getattr(requester, "pk", None) else None)
        elif expected_version is not None and int(expected_version) != int(plan.version or 1):
            return {
                "success": False,
                "message": "This plan was changed by someone else. Review the current rows and re-apply your edits.",
                "error_code": "STALE_PLAN_VERSION",
                "data": PlanService._serialize(plan, kind),
            }

        rows = plan_schemas.ensure_row_ids(data.get("rows", plan.rows or []))[0]
        # MOB-19 fixed-grid invariant: the ten areas may not be added to or deleted.
        if kind == "sustainability":
            present = sorted(str(row.get("area", "")) for row in rows if isinstance(row, dict))
            if present != sorted(plan_schemas.SUSTAINABILITY_AREA_CODES):
                return {"success": False, "message": "The ten sustainability areas are fixed — rows cannot be added or removed.", "error_code": "VALIDATION_ERROR"}
        errors = plan_schemas.validate_rows(rows, plan_schemas.ROW_SCHEMAS[kind], kind=kind)
        stays_final = plan.status == PlanStatus.FINAL and not reopen
        if (finalize or stays_final) and errors:
            message = "Fix the highlighted cells before finalizing." if finalize else "This plan is finalized — fix the highlighted cells or reopen it for editing."
            return {"success": False, "message": message, "error_code": "VALIDATION_ERROR", "data": {"errors": errors}}

        plan.rows = rows
        if finalize:
            plan.status = PlanStatus.FINAL
        elif reopen:
            plan.status = PlanStatus.DRAFT
        for field in PlanService._HEADER[kind]:
            if field in data:
                plan.__dict__[field] = data[field] or (None if field in PlanService._DATE_FIELDS else "")
        if kind in PlanService._HAS_ORG and not plan.organization_name:
            plan.organization_name = PlanService._org_name(requester)
        plan.version = int(plan.version or 1) + 1
        plan.save()
        AuditService.record(
            actor=requester,
            verb=AuditVerb.UPDATE,
            entity_type=f"mobilization.{model.__name__}",
            entity_id=plan.id,
            payload={"status": plan.status, "version": plan.version, "rows": len(rows), "reopened": bool(reopen)},
            ip=ip,
        )
        if kind in _TRACKED_PLANS and plan.status == PlanStatus.FINAL:
            _announce_plan_approved(plan, kind, requester)
        result = PlanService._serialize(plan, kind)
        result["errors"] = errors  # advisory on draft saves
        return {"success": True, "message": "Plan saved.", "data": result}

    # -- Export helpers (Excel/CSV via reporting.ExportService + PDF) -------- #
    @staticmethod
    def _label_maps(kind: str = "") -> dict:
        """column -> {code: label} for the export cells, read from refdata.

        These were `dict(SomeTextChoices.choices)` — a second copy of each vocabulary,
        which is how an option an admin added exported as a raw slug while the same
        code rendered properly everywhere else. refdata owns the codes
        (`PLAN_OPTION_LISTS`), so it owns the labels too, and an admin's relabel now
        reaches the spreadsheet.

        `area` stays a code constant: MOB-19's ten areas are the key of a fixed grid,
        not an editable vocabulary (`sustainability_areas` is a `closed` list).
        """
        from refdata.services import option_labels

        bindings = plan_schemas.PLAN_OPTION_LISTS.get(kind) or {}
        if not bindings:
            # No kind given (or a kind with no bound columns): only the fixed one.
            return {"area": dict(plan_schemas.SUSTAINABILITY_AREAS)}
        labels = option_labels(set(bindings.values()))
        maps = {column: labels.get(list_code, {}) for column, list_code in bindings.items()}
        maps["area"] = dict(plan_schemas.SUSTAINABILITY_AREAS)
        return maps

    @staticmethod
    def _cell(key: str, value, label_maps: dict) -> str:
        """Human-readable cell: map enum codes to labels, join multi-selects, leave free text."""
        if isinstance(value, list):
            mapping = label_maps.get(key, {})
            return ", ".join(str(mapping.get(v, v)) for v in value)
        if key in label_maps:
            return str(label_maps[key].get(value, value or ""))
        return "" if value is None else str(value)

    @staticmethod
    def _table_rows(plan, kind: str):
        columns = plan_schemas.PLAN_COLUMNS[kind]
        headers = [label for _, label in columns]
        label_maps = PlanService._label_maps(kind)
        rows = [{label: PlanService._cell(key, row.get(key), label_maps) for key, label in columns} for row in (plan.rows or [])]
        return headers, rows

    @staticmethod
    def _resolve_plan(requester, community_id, kind: str):
        if not _community_in_scope(requester, community_id):
            return None
        return PlanService._MODELS[kind].objects.filter(community_id=community_id).first()

    @staticmethod
    def export_count(requester, filters, kind: str) -> int:
        plan = PlanService._resolve_plan(requester, (filters or {}).get("community"), kind)
        return len(plan.rows or []) if plan else 0

    @staticmethod
    def export_rows(requester, filters, kind: str):
        plan = PlanService._resolve_plan(requester, (filters or {}).get("community"), kind)
        if not plan:
            return [label for _, label in plan_schemas.PLAN_COLUMNS[kind]], []
        return PlanService._table_rows(plan, kind)

    @staticmethod
    def plan_export_context(requester, community_id, kind: str) -> dict:
        """Full context for the PDF renderer: title, header fields, grid table, status."""
        if kind not in PlanService._MODELS:
            return {"success": False, "message": "Unknown plan type.", "error_code": "NOT_FOUND"}
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        plan = PlanService._resolve_plan(requester, community_id, kind)
        if plan is None:
            return {"success": False, "message": "No plan to export for this community.", "error_code": "NOT_FOUND"}
        columns = plan_schemas.PLAN_COLUMNS[kind]
        headers = [label for _, label in columns]
        label_maps = PlanService._label_maps(kind)
        # Ordered cell lists (aligned to headers) so the PDF template iterates without dict lookups.
        rows = [[PlanService._cell(key, row.get(key), label_maps) for key, _ in columns] for row in (plan.rows or [])]
        header_fields = []
        for field in PlanService._HEADER[kind]:
            value = getattr(plan, field)
            header_fields.append((field.replace("_", " ").title(), value.isoformat() if hasattr(value, "isoformat") and value else (value or "—")))
        if kind in PlanService._HAS_ORG:
            header_fields.insert(0, ("Organization", plan.organization_name or "—"))
        return {
            "success": True,
            "data": {"title": plan_schemas.PLAN_TITLES[kind], "status": plan.status, "headers": headers, "rows": rows, "header_fields": header_fields},
        }


class PrefillService:
    """MOB-14 → MOB-15 auto-population (W-BE-012, W-MOB15-010): distinct
    objectives/stakeholders from the community's FINAL resource-mobilization plan,
    plus resource names from approved MOB-07 (the review/finalize gate applies)."""

    @staticmethod
    def advocacy_prefill(requester, community_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        if not _community_in_scope(requester, community_id):
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}

        objectives, stakeholders = [], []
        plan = ResourceMobilizationPlan.objects.filter(community_id=community_id, status=PlanStatus.FINAL).first()
        if plan:
            objectives = _distinct(row.get("objectives", "") for row in plan.rows or [])
            stakeholders = _distinct(row.get("stakeholder", "") for row in plan.rows or [])
        resources = [r["resource_type_name"] for r in ResourceService.resources_for_prefill(community_id)]
        return {"success": True, "message": "Advocacy prefill.", "data": {"objectives": objectives, "stakeholders": stakeholders, "resources": resources}}

    @staticmethod
    def transition_prefill(requester, community_id) -> dict:
        """MOB-08 → MOB-18 (W-BE-012, W-MOB08-020): distinct activities from the
        community's FINAL (approved) Action Plan feed the Transition Road Map."""
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        if not _community_in_scope(requester, community_id):
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        activities = []
        plan = ActionPlan.objects.filter(community_id=community_id, status=PlanStatus.FINAL).first()
        if plan:
            activities = _distinct(row.get("activity", "") for row in plan.rows or [])
        return {"success": True, "message": "Transition prefill.", "data": {"activities": activities}}


def _distinct(values) -> list:
    seen, out = set(), []
    for value in values:
        text = (value or "").strip()
        if text and text.lower() not in seen:
            seen.add(text.lower())
            out.append(text)
    return out


# --------------------------------------------------------------------------- #
# MOB-13 — DIP planner (W-MOB13-010..040)
# --------------------------------------------------------------------------- #
# Draft edits/submit are a field-planning action (same role as capture/mapping);
# approval/sign-off reuses the review permission. No new catalogue entries.
DIP_EDIT_PERMISSION = Permission.EDIT_COMMUNITY_MAPPING
DIP_APPROVE_PERMISSION = Permission.REVIEW_SUBMISSIONS

# Legal approval-flow edges (W-MOB13-020). Terminal states have no outgoing edge.
DIP_TRANSITIONS = {
    DIPStatus.DRAFT: {DIPStatus.SUBMITTED},
    DIPStatus.SUBMITTED: {DIPStatus.APPROVED},
    DIPStatus.APPROVED: set(),
}

# Header fields editable via create/update.
_DIP_HEADER_FIELDS = ("round_type", "year", "team_code", "settlement_head")
_DIP_GEO_FIELDS = ("state", "lga", "ward")

# Typed columns copied verbatim from a validated day payload.
_DAY_STR_FIELDS = (
    "settlement_name",
    "distance_from_meeting_point",
    "estimated_travel_time",
    "transport",
    "settlement_profile",
    "start_point",
    "via_midpoint",
    "end_point",
    "team_meeting_point",
    "social_event",
)
_DAY_INT_FIELDS = ("households_planned", "vaccine_doses_required", "vials_given", "safety_boxes")
_PLACE_STR_FIELDS = ("settlement", "market_type", "planned_visit_timing")
_PLACE_BOOL_FIELDS = ("school_islamic", "school_quranic", "school_nursery", "school_primary")


def _dip_in_scope(requester, dip_id):
    """Return the DIP if it exists and is within the caller's geo/project scope."""
    qs = scope_queryset(requester, DIPlan.objects.filter(id=dip_id), state_field="state_id", lga_field="lga_id", ward_field="ward_id", project_field="project_id")
    return qs.first()


def _non_negative_int(value):
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if n >= 0 else None


class DIPService:
    """Detailed Implementation Plan micro-planner (MOB-13). Web-owned: header +
    day plans + place listings, with a draft→submitted→approved sign-off flow.
    Only approved DIPs reach the mobile 'My Schedule' inbox (see inbox_payload)."""

    # -- Serialization ------------------------------------------------------- #
    @staticmethod
    def _day(day: DIPDayPlan) -> dict:
        return {
            "id": str(day.id),
            "day_date": day.day_date.isoformat() if day.day_date else None,
            "settlement_name": day.settlement_name,
            "distance_from_meeting_point": day.distance_from_meeting_point,
            "estimated_travel_time": day.estimated_travel_time,
            "transport": day.transport,
            "settlement_profile": day.settlement_profile,
            "scattered_households": day.scattered_households,
            "scattered_household_heads": day.scattered_household_heads or [],
            "high_risk": day.high_risk,
            "start_point": day.start_point,
            "via_midpoint": day.via_midpoint,
            "end_point": day.end_point,
            "important_places": day.important_places or [],
            "team_meeting_point": day.team_meeting_point,
            "social_event": day.social_event,
            "households_planned": day.households_planned,
            "vaccine_doses_required": day.vaccine_doses_required,
            "vials_given": day.vials_given,
            "safety_boxes": day.safety_boxes,
            # Where the day was authored (W-MOB13-050). The planner reads `source` to
            # show a field-captured day read-only — it was reviewed in the queue, and
            # editing it here would silently overwrite an approved capture.
            "source": "field" if day.from_field else "web",
            "source_submission_id": str(day.source_submission_id) if day.source_submission_id else None,
            # Whose day this is (W-MOB13-070). Every day belongs to one field user:
            # the planner assigns a web day, a field day belongs to its filer. The
            # handset shows a day only to its owner, so this is what makes a day
            # visible to anyone at all. Null only on a web day saved before the rule.
            "assigned_to": DIPService._user_ref(day.owner),
            # The same person under the name the handset already reads (sync contract
            # §7.15; mobile builds ≤ 1.1.0+113 filter My Schedule on it). Kept as an
            # alias of `assigned_to` rather than field-days-only, because a web day
            # that said `null` here would show on every handset in the team.
            "captured_by": DIPService._user_ref(day.owner),
            # What became of the day (W-MOB13-060). `outcome` is what was recorded;
            # `implementation_status` folds the date in so every surface — planner,
            # schedule, dashboard, export — derives "not reported" and "upcoming" once.
            "outcome": DIPService._outcome_dict(day),
            "implementation_status": DIPService._derived_day_status(day),
        }

    @staticmethod
    def _outcome_dict(day: DIPDayPlan) -> dict:
        """The recorded outcome, with the version a writer must present to change it.
        Also the `current_row` a stale delta is answered with, so the two are one shape."""
        return {
            "status": day.outcome_status or "",
            "reason_code": day.outcome_reason_code or "",
            "comment": day.outcome_comment or "",
            "by": DIPService._user_ref(day.outcome_by),
            "at": day.outcome_at.isoformat() if day.outcome_at else None,
            "outcome_version": day.outcome_version,
        }

    @staticmethod
    def _derived_day_status(day: DIPDayPlan, today=None) -> str:
        """The recorded status, else `not_reported` once the date has passed, else
        `upcoming`. "Today" is the instance's local date (Africa/Lagos): a UTC date
        would call the first hour of a campaign day "yesterday"."""
        if day.outcome_status:
            return day.outcome_status
        today = today or timezone.localdate()
        if day.day_date and day.day_date < today:
            return DAY_STATUS_NOT_REPORTED
        return DAY_STATUS_UPCOMING

    @staticmethod
    def _user_ref(user) -> Optional[dict]:
        if user is None:
            return None
        name = (getattr(user, "get_full_name", lambda: "")() or "").strip() or getattr(user, "username", "") or getattr(user, "email", "")
        return {"id": str(user.pk), "name": name}

    @staticmethod
    def _place(place: DIPPlaceListing) -> dict:
        return {
            "id": str(place.id),
            "day": str(place.day_id) if place.day_id else None,
            "settlement": place.settlement,
            "school_islamic": place.school_islamic,
            "school_quranic": place.school_quranic,
            "school_nursery": place.school_nursery,
            "school_primary": place.school_primary,
            "market_type": place.market_type,
            "planned_visit_timing": place.planned_visit_timing,
            "number_target": place.number_target,
        }

    @staticmethod
    def _serialize(dip: DIPlan, *, detail: bool = False, signed_urls: bool = True) -> dict:
        data = {
            "id": str(dip.id),
            "project": str(dip.project_id),
            "round_type": dip.round_type,
            "year": dip.year,
            "state": str(dip.state_id) if dip.state_id else None,
            "lga": str(dip.lga_id) if dip.lga_id else None,
            "ward": str(dip.ward_id) if dip.ward_id else None,
            "team_code": dip.team_code,
            "settlement_head": dip.settlement_head,
            "status": dip.status,
            "sign_offs": dip.sign_offs or [],
            "submitted_at": dip.submitted_at.isoformat() if dip.submitted_at else None,
            "approved_at": dip.approved_at.isoformat() if dip.approved_at else None,
            "updated_at": dip.updated_at.isoformat() if dip.updated_at else None,
            # Day count travels with the summary so the list can show it without
            # shipping every day row; annotated in list_dips to avoid an N+1.
            "day_count": dip.day_count if hasattr(dip, "day_count") else dip.days.count(),
        }
        if detail:
            data["days"] = [DIPService._day(d) for d in dip.days.all()]
            data["places"] = [DIPService._place(p) for p in dip.places.all()]
            data["catchment_map_media_id"] = str(dip.catchment_map_media_id) if dip.catchment_map_media_id else None
            # `signed_urls=False` for the mobile inbox: a presigned URL is clamped to
            # ≤15 minutes (P-ADR-008), so one cached on a handset that is about to go
            # offline for three days is dead before it is ever opened — and minting it
            # costs a presign per DIP on every pull of the hottest mobile endpoint.
            # The media id still travels, which is what the device actually needs: it
            # can ask for a fresh URL the moment somebody wants to look at the map.
            if signed_urls:
                data["catchment_map_url"] = DIPService._map_url(dip)
        return data

    @staticmethod
    def _map_url(dip: DIPlan):
        if not dip.catchment_map_media_id:
            return None
        from media_svc.services import MediaService

        return MediaService.resolve_download_urls([dip.catchment_map_media_id]).get(str(dip.catchment_map_media_id))

    # -- Reads --------------------------------------------------------------- #
    @staticmethod
    def list_dips(requester, filters: Optional[dict] = None) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        filters = filters or {}
        qs = DIPlan.objects.annotate(day_count=Count("days"))
        if filters.get("project"):
            qs = qs.filter(project_id=filters["project"])
        if filters.get("status"):
            qs = qs.filter(status=filters["status"])
        # Phase 52: the list's search bar — team code, settlement head, and the
        # LGA / ward names a planner actually remembers a DIP by.
        if filters.get("search"):
            from common.search import search_q

            qs = qs.filter(search_q(filters["search"], ["team_code", "settlement_head", "lga__name_en", "ward__name_en", "state__name_en"]))
        for key in ("round_type", "year"):
            if filters.get(key):
                qs = qs.filter(**{key: filters[key]})
        for key in ("state", "lga", "ward"):
            if filters.get(key):
                qs = qs.filter(**{f"{key}_id": filters[key]})
        qs = scope_queryset(requester, qs, state_field="state_id", lga_field="lga_id", ward_field="ward_id", project_field="project_id")
        return {"success": True, "message": "DIPs retrieved.", "data": [DIPService._serialize(d) for d in qs]}

    @staticmethod
    def get_dip(requester, dip_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        dip = _dip_in_scope(requester, dip_id)
        if not dip:
            return {"success": False, "message": "DIP not found.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "DIP retrieved.", "data": DIPService._serialize(dip, detail=True)}

    # -- Export context (render-ready: geo names + enum labels, no UUIDs) ---- #
    @staticmethod
    def dip_export_context(requester, dip_id) -> dict:
        """Render-ready DIP for the Excel export (W-MOB13). Resolves geo FK names
        and maps enum codes to labels so the reporting layer builds the workbook
        without touching refdata/mobilization models. Mirrors PlanService
        .plan_export_context. Any status the caller can see is exportable."""
        from .enums import DIPRoundType, DIPStatus, DIPTransport, MarketType, SignOffRole

        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        dip = _dip_in_scope(requester, dip_id)
        if not dip:
            return {"success": False, "message": "DIP not found.", "error_code": "NOT_FOUND"}

        transport_labels = dict(DIPTransport.choices)
        market_labels = dict(MarketType.choices)
        role_labels = dict(SignOffRole.choices)
        outcome_labels = dict(DayOutcomeStatus.choices)
        outcome_labels.update({DAY_STATUS_NOT_REPORTED: "Not reported", DAY_STATUS_UPCOMING: "Upcoming"})
        from refdata.services import option_labels

        reason_labels = option_labels([DAY_OUTCOME_REASONS_LIST]).get(DAY_OUTCOME_REASONS_LIST, {})

        def _yesno(value) -> str:
            return "Yes" if value else "No"

        def _places_text(items) -> str:
            parts = []
            for item in items or []:
                if isinstance(item, dict):
                    label = str(item.get("type", "")).strip()
                    details = str(item.get("details", "")).strip()
                    parts.append(f"{label}: {details}" if details else label)
                else:
                    parts.append(str(item))
            return "; ".join(p for p in parts if p)

        # Order days deterministically and index them for the place-listing labels.
        days = list(dip.days.all())
        day_label_by_id = {}
        day_rows = []
        for index, day in enumerate(days, start=1):
            date_str = day.day_date.isoformat() if day.day_date else ""
            day_label_by_id[str(day.id)] = f"Day {index}" + (f" ({date_str})" if date_str else "")
            heads = ", ".join(day.scattered_household_heads or [])
            day_rows.append(
                {
                    "date": date_str,
                    "settlement_name": day.settlement_name,
                    # The sheet keeps distance + time in ONE cell; re-joined here so the
                    # export stays a faithful mirror of the official form (W-MOB13).
                    "distance_time_from_takeoff": " · ".join(p for p in (day.distance_from_meeting_point, day.estimated_travel_time) if p),
                    "transport": transport_labels.get(day.transport, day.transport or ""),
                    "settlement_profile": day.settlement_profile,
                    "scattered_households": _yesno(day.scattered_households) + (f" — {heads}" if heads else ""),
                    "high_risk": _yesno(day.high_risk),
                    "start_point": day.start_point,
                    "via_midpoint": day.via_midpoint,
                    "end_point": day.end_point,
                    "important_places": _places_text(day.important_places),
                    "team_meeting_point": day.team_meeting_point,
                    "social_event": day.social_event,
                    "households_planned": day.households_planned,
                    "vaccine_doses_required": day.vaccine_doses_required,
                    "vials_given": day.vials_given,
                    "safety_boxes": day.safety_boxes,
                    # Implementation outcome (W-MOB13-060) — rendered as its own block
                    # after the form's rows, so the verbatim sheet stays verbatim.
                    "implementation_status": outcome_labels.get(DIPService._derived_day_status(day), ""),
                    "outcome_reason": reason_labels.get(day.outcome_reason_code, day.outcome_reason_code or ""),
                    "outcome_comment": day.outcome_comment or "",
                    "outcome_recorded": " · ".join(
                        p for p in ((DIPService._user_ref(day.outcome_by) or {}).get("name", ""), day.outcome_at.strftime("%Y-%m-%d %H:%M") if day.outcome_at else "") if p
                    ),
                }
            )

        places = [
            {
                "day_label": day_label_by_id.get(str(place.day_id), ""),
                "settlement": place.settlement,
                "school_islamic": place.school_islamic,
                "school_quranic": place.school_quranic,
                "school_nursery": place.school_nursery,
                "school_primary": place.school_primary,
                "market_type": market_labels.get(place.market_type, place.market_type or ""),
                "planned_visit_timing": place.planned_visit_timing,
                "number_target": place.number_target,
            }
            for place in dip.places.all()
        ]

        sign_offs = [
            {
                "role": role_labels.get(s.get("role"), s.get("role", "")),
                "role_code": s.get("role", ""),
                "user_name": s.get("user_name", ""),
                "at": s.get("at", ""),
            }
            for s in (dip.sign_offs or [])
        ]

        data = {
            "round_label": dict(DIPRoundType.choices).get(dip.round_type, dip.round_type or ""),
            "year": dip.year,
            "state_name": dip.state.name_en if dip.state_id else "",
            "lga_name": dip.lga.name_en if dip.lga_id else "",
            "ward_name": dip.ward.name_en if dip.ward_id else "",
            "team_code": dip.team_code,
            "settlement_head": dip.settlement_head,
            "status_label": dict(DIPStatus.choices).get(dip.status, dip.status or ""),
            "days": day_rows,
            "places": places,
            "sign_offs": sign_offs,
            "catchment_map_attached": bool(dip.catchment_map_media_id),
        }
        return {"success": True, "message": "DIP export context.", "data": data}

    # -- Writes -------------------------------------------------------------- #
    @staticmethod
    @transaction.atomic
    def create_dip(requester, data: dict, ip=None) -> dict:
        auth = authorize(requester, DIP_EDIT_PERMISSION)
        if not auth["success"]:
            return auth
        from projects.services import ProjectService

        if not ProjectService.get_project(requester, data.get("project"))["success"]:
            return {"success": False, "message": "Project not found.", "error_code": "NOT_FOUND"}
        dip = DIPlan(project_id=data["project"], created_by=requester if getattr(requester, "pk", None) else None)
        for field in _DIP_HEADER_FIELDS:
            if field in data:
                setattr(dip, field, data[field])
        for field in _DIP_GEO_FIELDS:
            if data.get(field):
                setattr(dip, f"{field}_id", data[field])
        dip.save()
        AuditService.record(actor=requester, verb=AuditVerb.CREATE, entity_type="mobilization.DIPlan", entity_id=dip.id, payload=data, ip=ip)
        return {"success": True, "message": "DIP created.", "data": DIPService._serialize(dip, detail=True), "http_status": 201}

    @staticmethod
    @transaction.atomic
    def update_dip(requester, dip_id, data: dict, ip=None) -> dict:
        auth = authorize(requester, DIP_EDIT_PERMISSION)
        if not auth["success"]:
            return auth
        dip = _dip_in_scope(requester, dip_id)
        if not dip:
            return {"success": False, "message": "DIP not found.", "error_code": "NOT_FOUND"}
        if dip.status != DIPStatus.DRAFT:
            return {"success": False, "message": "Only draft DIPs can be edited.", "error_code": "VALIDATION_ERROR"}
        for field in _DIP_HEADER_FIELDS:
            if field in data:
                setattr(dip, field, data[field])
        for field in _DIP_GEO_FIELDS:
            if field in data:
                setattr(dip, f"{field}_id", data[field] or None)
        if "catchment_map_media_id" in data:
            dip.catchment_map_media_id = data["catchment_map_media_id"] or None
        dip.save()
        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type="mobilization.DIPlan", entity_id=dip.id, payload=data, ip=ip)
        return {"success": True, "message": "DIP updated.", "data": DIPService._serialize(dip, detail=True)}

    @staticmethod
    @transaction.atomic
    def delete_dip(requester, dip_id, ip=None) -> dict:
        auth = authorize(requester, DIP_EDIT_PERMISSION)
        if not auth["success"]:
            return auth
        dip = _dip_in_scope(requester, dip_id)
        if not dip:
            return {"success": False, "message": "DIP not found.", "error_code": "NOT_FOUND"}
        if dip.status == DIPStatus.APPROVED:
            return {"success": False, "message": "Approved DIPs cannot be deleted.", "error_code": "VALIDATION_ERROR"}
        dip.delete()
        AuditService.record(actor=requester, verb=AuditVerb.DELETE, entity_type="mobilization.DIPlan", entity_id=dip_id, ip=ip)
        return {"success": True, "message": "DIP deleted.", "data": None}

    # -- Day plans (replace-all) -------------------------------------------- #
    @staticmethod
    def assignees(requester, dip_id) -> dict:
        """The people a day on this plan can be assigned to (W-MOB13-070): the active
        members of the plan's project. The same list `_validate_days` checks a posted
        id against, so what the planner is offered is exactly what will be accepted."""
        auth = authorize(requester, DIP_EDIT_PERMISSION)
        if not auth["success"]:
            return auth
        dip = _dip_in_scope(requester, dip_id)
        if not dip:
            return {"success": False, "message": "DIP not found.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "Assignees retrieved.", "data": [{"id": m["id"], "name": m["name"]} for m in project_members(dip.project_id)]}

    @staticmethod
    def _validate_days(days: list, dip: Optional[DIPlan] = None) -> list:
        """Per-day validation (W-MOB13-010): date required; counts must be ≥ 0; and,
        with a plan to check against, every day names a field user on that plan's
        project (W-MOB13-070) and no person gets the same date twice."""
        errors = []
        members = {m["id"] for m in project_members(dip.project_id)} if dip is not None else None
        seen: set[tuple] = set()
        for index, day in enumerate(days):
            if not isinstance(day, dict):
                errors.append({"row": index, "field": "", "message": "Day must be an object."})
                continue
            if not day.get("day_date"):
                errors.append({"row": index, "field": "day_date", "message": "A date is required for each day."})
            for field in _DAY_INT_FIELDS:
                if field in day and day.get(field) not in (None, "") and _non_negative_int(day.get(field)) is None:
                    errors.append({"row": index, "field": field, "message": "Must be a whole number ≥ 0."})
            if members is None:
                continue
            owner = str(day.get("assigned_to") or "").strip()
            if not owner:
                errors.append({"row": index, "field": "assigned_to", "message": "Choose the field user this day is for."})
            elif owner not in members:
                errors.append({"row": index, "field": "assigned_to", "message": "That person is not assigned to this plan's project."})
            elif (str(day.get("day_date")), owner) in seen:
                errors.append({"row": index, "field": "assigned_to", "message": "This person already has a day on this date."})
            else:
                seen.add((str(day.get("day_date")), owner))
        return errors

    @staticmethod
    @transaction.atomic
    def save_days(requester, dip_id, days: list, ip=None) -> dict:
        auth = authorize(requester, DIP_EDIT_PERMISSION)
        if not auth["success"]:
            return auth
        dip = _dip_in_scope(requester, dip_id)
        if not dip:
            return {"success": False, "message": "DIP not found.", "error_code": "NOT_FOUND"}
        if dip.status != DIPStatus.DRAFT:
            return {"success": False, "message": "Only draft DIPs can be edited.", "error_code": "VALIDATION_ERROR"}
        # A field-captured day (W-MOB13-050) is not the planner's to replace: it was
        # approved in the review queue and its row is the materializer's. The client
        # posts back every day it was shown, so those entries are dropped here rather
        # than re-created as web copies — and only the planner's own rows are cleared.
        days = [day for day in days if not (isinstance(day, dict) and day.get("source_submission_id"))]
        errors = DIPService._validate_days(days, dip)
        if errors:
            return {"success": False, "message": "Fix the highlighted day fields.", "error_code": "VALIDATION_ERROR", "data": {"errors": errors}}
        dip.days.filter(source_submission_id__isnull=True).delete()  # idempotent replace of the web-authored rows
        for day in days:
            DIPService._create_day(dip, day, requester)
        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type="mobilization.DIPlan", entity_id=dip.id, payload={"days": len(days)}, ip=ip)
        return {"success": True, "message": "Day plans saved.", "data": DIPService._serialize(dip, detail=True)}

    @staticmethod
    def _create_day(dip: DIPlan, day: dict, requester) -> None:
        row = DIPDayPlan(dip=dip, created_by=requester if getattr(requester, "pk", None) else None)
        row.day_date = day.get("day_date")
        row.assigned_to_id = day.get("assigned_to") or None
        for field in _DAY_STR_FIELDS:
            setattr(row, field, day.get(field, "") or "")
        row.scattered_households = bool(day.get("scattered_households", False))
        row.scattered_household_heads = _as_list(day.get("scattered_household_heads"))
        row.high_risk = bool(day.get("high_risk", False))
        row.important_places = _as_list(day.get("important_places"))
        for field in _DAY_INT_FIELDS:
            row.__dict__[field] = _non_negative_int(day.get(field)) or 0
        row.save()

    # -- Place listings (replace-all) --------------------------------------- #
    @staticmethod
    @transaction.atomic
    def save_places(requester, dip_id, places: list, ip=None) -> dict:
        auth = authorize(requester, DIP_EDIT_PERMISSION)
        if not auth["success"]:
            return auth
        dip = _dip_in_scope(requester, dip_id)
        if not dip:
            return {"success": False, "message": "DIP not found.", "error_code": "NOT_FOUND"}
        if dip.status != DIPStatus.DRAFT:
            return {"success": False, "message": "Only draft DIPs can be edited.", "error_code": "VALIDATION_ERROR"}
        # Map day client ids/dates to the DIP's own day rows so place.day FK resolves.
        day_by_id = {str(d.id): d for d in dip.days.all()}
        dip.places.all().delete()
        for place in places or []:
            if not isinstance(place, dict):
                continue
            row = DIPPlaceListing(dip=dip, created_by=requester if getattr(requester, "pk", None) else None)
            day_ref = place.get("day")
            row.day = day_by_id.get(str(day_ref)) if day_ref else None
            for field in _PLACE_STR_FIELDS:
                setattr(row, field, place.get(field, "") or "")
            for field in _PLACE_BOOL_FIELDS:
                setattr(row, field, bool(place.get(field, False)))
            row.number_target = _non_negative_int(place.get("number_target")) or 0
            row.save()
        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type="mobilization.DIPlan", entity_id=dip.id, payload={"places": len(places or [])}, ip=ip)
        return {"success": True, "message": "Place listings saved.", "data": DIPService._serialize(dip, detail=True)}

    # -- Approval flow (W-MOB13-020) ---------------------------------------- #
    @staticmethod
    def _transition(dip: DIPlan, target: str) -> bool:
        return target in DIP_TRANSITIONS.get(dip.status, set())

    @staticmethod
    @transaction.atomic
    def submit(requester, dip_id, ip=None) -> dict:
        auth = authorize(requester, DIP_EDIT_PERMISSION)
        if not auth["success"]:
            return auth
        dip = _dip_in_scope(requester, dip_id)
        if not dip:
            return {"success": False, "message": "DIP not found.", "error_code": "NOT_FOUND"}
        if not DIPService._transition(dip, DIPStatus.SUBMITTED):
            return {"success": False, "message": f"Cannot submit a {dip.status} DIP.", "error_code": "INVALID_TRANSITION"}
        days = list(dip.days.all())
        if not days:
            return {"success": False, "message": "Add at least one day before submitting.", "error_code": "VALIDATION_ERROR"}
        # A day nobody owns is a day no handset shows (W-MOB13-070). Only a draft
        # saved before the rule can still have one; it is caught here rather than
        # left to become an approved plan with an invisible day.
        unowned = [d for d in days if d.owner is None]
        if unowned:
            return {"success": False, "message": f"{len(unowned)} day(s) have no field user assigned. Open each day and choose who it is for.", "error_code": "VALIDATION_ERROR"}
        dip.status = DIPStatus.SUBMITTED
        dip.submitted_by = requester if getattr(requester, "pk", None) else None
        dip.submitted_at = timezone.now()
        dip.save(update_fields=["status", "submitted_by", "submitted_at", "updated_at"])
        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type="mobilization.DIPlan", entity_id=dip.id, metadata={"to": DIPStatus.SUBMITTED}, ip=ip)
        return {"success": True, "message": "DIP submitted for approval.", "data": DIPService._serialize(dip, detail=True)}

    @staticmethod
    @transaction.atomic
    def approve(requester, dip_id, role: str, ip=None) -> dict:
        """Record an approval sign-off (W-MOB13-020). A submitted DIP moves to
        approved on the first sign-off; further sign-offs (other roles) append to
        the audited record. Sign-offs are data (role, user, ts), never images."""
        auth = authorize(requester, DIP_APPROVE_PERMISSION)
        if not auth["success"]:
            return auth
        if role not in SignOffRole.values:
            return {"success": False, "message": "Unknown sign-off role.", "error_code": "VALIDATION_ERROR"}
        dip = _dip_in_scope(requester, dip_id)
        if not dip:
            return {"success": False, "message": "DIP not found.", "error_code": "NOT_FOUND"}
        if dip.status == DIPStatus.DRAFT:
            return {"success": False, "message": "Submit the DIP before approving.", "error_code": "INVALID_TRANSITION"}
        now = timezone.now()
        dip.sign_offs = (dip.sign_offs or []) + [
            {
                "role": role,
                "user": str(requester.pk) if getattr(requester, "pk", None) else None,
                "user_name": getattr(requester, "full_name", "") or getattr(requester, "email", "") or "",
                "at": now.isoformat(),
            }
        ]
        if DIPService._transition(dip, DIPStatus.APPROVED):
            dip.status = DIPStatus.APPROVED
            dip.approved_at = now
        dip.save(update_fields=["sign_offs", "status", "approved_at", "updated_at"])
        meta = {"to": DIPStatus.APPROVED, "role": role, "signed_off_at": now.isoformat()}
        AuditService.record(actor=requester, verb=AuditVerb.REVIEW, entity_type="mobilization.DIPlan", entity_id=dip.id, metadata=meta, ip=ip)
        return {"success": True, "message": "Sign-off recorded.", "data": DIPService._serialize(dip, detail=True)}

    # -- Mobile 'My Schedule' inbox payload (W-MOB13-030) -------------------- #
    # -- Day outcome, web path (W-MOB13-060) --------------------------------- #
    @staticmethod
    @transaction.atomic
    def record_day_outcome(requester, dip_id, day_id, data: dict, ip=None) -> dict:
        """A supervisor records or corrects a day's outcome from the planner. Same
        rules as the handset's delta (`_apply_day_outcome`), including the version
        check — the planner refetches on `STALE_ROW_VERSION` like the tracker grid."""
        auth = authorize(requester, DIP_EDIT_PERMISSION)
        if not auth["success"]:
            return auth
        dip = _dip_in_scope(requester, dip_id)
        if not dip:
            return {"success": False, "message": "DIP not found.", "error_code": "NOT_FOUND"}
        day = DIPDayPlan.objects.select_for_update().filter(id=day_id, dip=dip).first()
        if not day:
            return {"success": False, "message": "Day not found on this plan.", "error_code": "NOT_FOUND"}
        result = _apply_day_outcome(day, data, requester, source="web", ip=ip)
        if result["success"]:
            result["data"] = DIPService._day(day)
        return result

    @staticmethod
    @transaction.atomic
    def assign_day(requester, dip_id, day_id, user_id, ip=None) -> dict:
        """Hand one day to a field user, whatever the plan's status (W-MOB13-070).

        `save_days` is the planner's bulk editor and is DRAFT-only on purpose: the
        day list of a signed-off plan is not the planner's to rewrite. But *who
        carries a day out* is not the plan — it is the roster — and it has to stay
        correctable, because a day with nobody on it is a day no handset shows.

        Why it has to exist at all: migration `0018` added `assigned_to` and
        deliberately left every pre-rule web day null ("their owner was never
        recorded and is not ours to guess"), expecting the planner to supply one on
        the next save. A plan only reaches the handsets once it is APPROVED, and an
        approved plan's days cannot be re-saved — so those nulls were permanent, and
        every handset in the plan's scope was showing them to a worker they did not
        belong to. Mobile now hides an unassigned day from everybody, which makes
        this the only way to get those days back to the person who walks them.

        Shaped like `record_day_outcome`: one day, permission- and scope-gated,
        audited, and it bumps the plan's `updated_at` so both inbox streams carry
        the change on the next pull.
        """
        auth = authorize(requester, DIP_EDIT_PERMISSION)
        if not auth["success"]:
            return auth
        dip = _dip_in_scope(requester, dip_id)
        if not dip:
            return {"success": False, "message": "DIP not found.", "error_code": "NOT_FOUND"}
        day = DIPDayPlan.objects.select_for_update().filter(id=day_id, dip=dip).first()
        if not day:
            return {"success": False, "message": "Day not found on this plan.", "error_code": "NOT_FOUND"}
        # A field-captured day belongs to whoever filed it (W-MOB13-050); reassigning
        # it would rewrite who made an approved capture, which is not a roster edit.
        if day.source_submission_id is not None:
            return {
                "success": False,
                "message": "This day was captured in the field — it belongs to the person who filed it.",
                "error_code": "VALIDATION_ERROR",
            }
        owner = str(user_id or "").strip()
        # The same list `assignees` offers and `_validate_days` checks, so the three
        # cannot disagree about who a day may be given to.
        if owner not in {m["id"] for m in project_members(dip.project_id)}:
            return {
                "success": False,
                "message": "That person is not assigned to this plan's project.",
                "error_code": "VALIDATION_ERROR",
                "data": {"errors": [{"row": 0, "field": "assigned_to", "message": "That person is not assigned to this plan's project."}]},
            }
        # One day per person per date, as the bulk editor enforces — otherwise this
        # endpoint could build a plan `save_days` would then refuse to save.
        clash = DIPDayPlan.objects.filter(dip=dip, day_date=day.day_date, assigned_to_id=owner).exclude(id=day.id).exists()
        if clash:
            return {
                "success": False,
                "message": "This person already has a day on this date.",
                "error_code": "VALIDATION_ERROR",
                "data": {"errors": [{"row": 0, "field": "assigned_to", "message": "This person already has a day on this date."}]},
            }
        previous = str(day.assigned_to_id) if day.assigned_to_id else None
        if previous == owner:
            return {"success": True, "message": "Day already assigned to that person.", "data": DIPService._day(day)}
        day.assigned_to_id = owner
        day.save(update_fields=["assigned_to", "updated_at"])
        dip.save(update_fields=["updated_at"])  # the delta key of `dip_schedule` and `dip_plans`
        AuditService.record(
            actor=requester,
            verb=AuditVerb.UPDATE,
            entity_type="mobilization.DIPDayPlan",
            entity_id=day.id,
            metadata={"dip": str(dip.id), "day_date": str(day.day_date), "assigned_to": owner, "previous": previous, "status": dip.status},
            ip=ip,
        )
        day.refresh_from_db()
        return {"success": True, "message": "Day assigned.", "data": DIPService._day(day)}

    @staticmethod
    def inbox_payload(requester, since_ts=None, since_id: str = "", limit: Optional[int] = None) -> list:
        """Approved DIP schedules in the requesting device-user's geo/project scope,
        as inbox items (only APPROVED — unapproved plans never leave the web).

        `limit` pages the stream. The caller needs it to compute a safe shared
        cursor, and it stops a ward with a long DIP history returning all of it on
        every pull; syncapi passes its own page size.
        """
        from common.cursors import delta_q

        qs = DIPlan.objects.filter(status=DIPStatus.APPROVED)
        qs = scope_queryset(requester, qs, state_field="state_id", lga_field="lga_id", ward_field="ward_id", project_field="project_id")
        qs = qs.filter(delta_q(since_ts, since_id)).order_by("updated_at", "id")
        if limit is not None:
            qs = qs[:limit]
        # One query for the days and one for the places across the whole page, and the
        # day count annotated rather than counted per DIP. `_serialize(detail=True)`
        # walks `dip.days` and `dip.places` and falls back to `dip.days.count()`, which
        # on the unprefetched path is three queries per plan on the endpoint every
        # handset hits on every sync.
        qs = qs.prefetch_related("days__created_by", "days__assigned_to", "places").annotate(day_count=Count("days", distinct=True))
        items = []
        for dip in qs:
            data = DIPService._serialize(dip, detail=True, signed_urls=False)
            data["kind"] = "dip_schedule"
            data["updated_at"] = dip.updated_at.isoformat() if dip.updated_at else None
            items.append(data)
        return items

    @staticmethod
    def plans_inbox_payload(requester, since_ts=None, since_id: str = "", limit: Optional[int] = None) -> list:
        """DIP **headers** in the device-user's scope, every status, as `dip_plans`
        inbox items (W-MOB13-050, M-MOB13-020).

        This is the pick list for the field day plan: a team files its days against
        the round its supervisor opened, and it does so *before* the plan is approved
        — a plan cannot be approved with no days, and the days are what the team is
        filing. So unlike `inbox_payload`, status is carried, not filtered on. What
        never travels is the plan's content: no days, no places, no map. A header is
        a round, a place and a team code, which is exactly what "unapproved plans
        never leave the web" was protecting against leaking and none of it.

        Same delta cursor as the other inbox streams, keyed on the plan's `updated_at`,
        which a materialized field day bumps — so a handset that picked a header
        learns its day count moved without a second stream.
        """
        from common.cursors import delta_q

        qs = DIPlan.objects.all()
        qs = scope_queryset(requester, qs, state_field="state_id", lga_field="lga_id", ward_field="ward_id", project_field="project_id")
        qs = qs.filter(delta_q(since_ts, since_id)).order_by("updated_at", "id")
        if limit is not None:
            qs = qs[:limit]
        qs = qs.select_related("state", "lga", "ward").annotate(day_count=Count("days", distinct=True))
        return [DIPService._plan_header(dip) for dip in qs]

    @staticmethod
    def _plan_header(dip: DIPlan) -> dict:
        return {
            "kind": "dip_plan",
            "id": str(dip.id),
            "project": str(dip.project_id) if dip.project_id else None,
            "round_type": dip.round_type,
            "year": dip.year,
            "team_code": dip.team_code,
            "settlement_head": dip.settlement_head,
            "status": dip.status,
            # Names, not ids: the handset shows a header, it never filters on geo —
            # scope was applied server-side — and the reference stream does not
            # promise to hold every ward a plan can name.
            "state": dip.state.name_en if dip.state_id else "",
            "lga": dip.lga.name_en if dip.lga_id else "",
            "ward": dip.ward.name_en if dip.ward_id else "",
            "day_count": dip.day_count if hasattr(dip, "day_count") else dip.days.count(),
            "updated_at": dip.updated_at.isoformat() if dip.updated_at else None,
        }

    # -- Execution seam (W-MOB13-040) — read down by monitoring -------------- #
    # REP-06/07 capture executes against a day plan, so monitoring needs the day's
    # identifiers (to prefill a tally header) and its plan targets (for
    # plan-vs-actual). These are the public read seam; monitoring never touches
    # DIPDayPlan itself (W-BE-001).
    @staticmethod
    def _day_context(day: DIPDayPlan) -> dict:
        dip = day.dip
        owner = day.owner
        return {
            "dip_day": str(day.id),
            "dip": str(dip.id),
            "project": str(dip.project_id) if dip.project_id else None,
            "approved": dip.status == DIPStatus.APPROVED,
            "day_date": day.day_date.isoformat() if day.day_date else None,
            "identifiers": {
                "state": dip.state.name_en if dip.state_id else "",
                "lga": dip.lga.name_en if dip.lga_id else "",
                "ward": dip.ward.name_en if dip.ward_id else "",
                "settlement": day.settlement_name,
                "team_code": dip.team_code,
                "settlement_head": dip.settlement_head,
            },
            "targets": {
                "households_planned": day.households_planned,
                "vaccine_doses_required": day.vaccine_doses_required,
                "vials_given": day.vials_given,
                "safety_boxes": day.safety_boxes,
            },
            # W-MOB13-060: monitoring's plan-vs-actual reads the outcome through this
            # seam, so the dashboard's "days achieved" and the planner agree by construction.
            "outcome": DIPService._outcome_dict(day),
            "implementation_status": DIPService._derived_day_status(day),
            # Phase 47: the field user this day is for (`DIPDayPlan.owner`). The tally
            # materializer stamps it on the tally so the report can answer "one worker".
            "owner": str(owner.pk) if owner else None,
            "owner_name": (owner.get_full_name() if owner else "") or "",
        }

    @staticmethod
    def day_context(day_id) -> Optional[dict]:
        """Identifiers + plan targets for one DIP day, or None if it doesn't exist.

        Internal composition helper (the `id_map_for_device` precedent): NOT
        scope-filtered, for callers that have already authorized — the tally
        materializer, which runs inside an approved submission's transaction.
        """
        day = DIPDayPlan.objects.select_related("dip", "dip__state", "dip__lga", "dip__ward", "assigned_to", "created_by").filter(id=day_id).first()
        return DIPService._day_context(day) if day else None

    @staticmethod
    def day_org_units(day_ids) -> dict:
        """`{day_id: {level, code, name, path…}}` — the geo hierarchy behind each DIP day.

        The DHIS2 seam needs a *code*, not a display name: an aggregate published
        nationally is keyed by org unit, and the middleware crosswalks our codes to
        DHIS2 org-unit UIDs (I-ADR-008). `_day_context` deliberately returns names
        for the human surfaces, so this is a second, narrow read seam rather than a
        change to that payload.

        Internal composition helper like `day_context`: the caller has authorized and
        scoped already (integration reads it through monitoring's aggregate service).
        """
        ids = [str(d) for d in day_ids if d]
        if not ids:
            return {}
        out = {}
        for day in DIPDayPlan.objects.select_related("dip", "dip__state", "dip__lga", "dip__ward").filter(id__in=ids):
            dip = day.dip
            # Deepest known level wins — a ward-level plan publishes at ward, a
            # plan that only names an LGA publishes at LGA. Nothing is invented.
            node = dip.ward or dip.lga or dip.state
            out[str(day.id)] = {
                "level": "ward" if dip.ward_id else ("lga" if dip.lga_id else ("state" if dip.state_id else "")),
                "code": node.code if node else "",
                "name": node.name_en if node else "",
                "state_code": dip.state.code if dip.state_id else "",
                "lga_code": dip.lga.code if dip.lga_id else "",
                "ward_code": dip.ward.code if dip.ward_id else "",
                "settlement": day.settlement_name,
            }
        return out

    @staticmethod
    def execution_day(requester, day_id) -> dict:
        """One DIP day in the caller's geo/project scope, for the campaign-execution
        review surfaces (W-REP-007). Any status the caller can see is readable —
        the review gate applies to the *tally*, not to reading its day plan."""
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        qs = DIPDayPlan.objects.select_related("dip", "dip__state", "dip__lga", "dip__ward", "assigned_to", "created_by").filter(id=day_id)
        qs = scope_queryset(requester, qs, state_field="dip__state_id", lga_field="dip__lga_id", ward_field="dip__ward_id", project_field="dip__project_id")
        day = qs.first()
        if not day:
            return {"success": False, "message": "DIP day plan not found.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "DIP day plan.", "data": DIPService._day_context(day)}

    @staticmethod
    def execution_days_for_project(requester, project_id) -> list:
        """Approved-DIP day plans in scope for a project, newest day first — the
        plan side of the campaign plan-vs-actual panel. Unapproved plans have no
        execution (mobile never receives them), so they never appear."""
        if not _authenticated(requester):
            return []
        qs = DIPDayPlan.objects.select_related("dip", "dip__state", "dip__lga", "dip__ward", "assigned_to", "created_by").filter(dip__project_id=project_id, dip__status=DIPStatus.APPROVED)
        qs = scope_queryset(requester, qs, state_field="dip__state_id", lga_field="dip__lga_id", ward_field="dip__ward_id", project_field="dip__project_id")
        return [DIPService._day_context(day) for day in qs.order_by("-day_date", "created_at")]


# --------------------------------------------------------------------------- #
# Dashboard roll-ups (W-DASH-010/020/040)
# --------------------------------------------------------------------------- #
class MobilizationDashboardService:
    """
    Aggregate roll-ups for the project dashboard (W-DASH-010/020).

    Approved-only by construction: the mobile-captured tools (screening,
    stakeholders, resources, needs, prioritization) materialize into these tables
    only after review approval — so a row's existence *is* its approval; there is
    no unreviewed pool to leak here (unmaterialized submissions stay in the workflow
    queue). The status-bearing web tools count their approved analogue — FINAL plans
    (W-DASH-040) and APPROVED DIPs. The manager-only operational toggle
    (`include_unreviewed`) additionally surfaces DRAFT/SUBMITTED web records.

    reporting.DashboardService is the access gate (VIEW_DASHBOARDS, plus
    REVIEW_SUBMISSIONS for the toggle); these methods only geo/project-scope. All
    queries reach geo via the row's own FK path — no projects.models import.
    """

    _PLAN_KINDS = tuple(PlanService._MODELS.keys())
    _INTERVALS = ("day", "week", "month")

    # -- scoped, optionally date-windowed querysets ------------------------- #
    @staticmethod
    def _apply_dates(qs, dates):
        """Window a queryset by created_at date range (interactive 'zoom'), inclusive."""
        if not dates:
            return qs
        date_from, date_to = dates
        if date_from:
            qs = qs.filter(created_at__date__gte=date_from)
        if date_to:
            qs = qs.filter(created_at__date__lte=date_to)
        return qs

    @staticmethod
    def _community_scoped(requester, qs, prefix="community"):
        return scope_queryset(
            requester,
            qs,
            state_field=f"{prefix}__state_id",
            lga_field=f"{prefix}__lga_id",
            ward_field=f"{prefix}__ward_id",
            project_field=f"{prefix}__project_id",
        )

    @staticmethod
    def _stakeholder_qs(requester, project_id, dates=None):
        qs = Stakeholder.objects.filter(community__project_id=project_id)
        return MobilizationDashboardService._apply_dates(MobilizationDashboardService._community_scoped(requester, qs), dates)

    @staticmethod
    def _resource_item_qs(requester, project_id, dates=None):
        qs = ResourceItem.objects.filter(entry__community__project_id=project_id)
        return MobilizationDashboardService._apply_dates(MobilizationDashboardService._community_scoped(requester, qs, prefix="entry__community"), dates)

    @staticmethod
    def _screening_qs(requester, dates=None):
        # MobilizerScreening carries its own geo FKs and is NOT project-scoped
        # (competency screening is a programme-wide roster); geo scope still applies.
        qs = scope_queryset(requester, MobilizerScreening.objects.all(), state_field="state_id", lga_field="lga_id", ward_field="ward_id")
        return MobilizationDashboardService._apply_dates(qs, dates)

    @staticmethod
    def _dip_qs(requester, project_id, dates=None):
        qs = DIPlan.objects.filter(project_id=project_id)
        qs = scope_queryset(requester, qs, state_field="state_id", lga_field="lga_id", ward_field="ward_id", project_field="project_id")
        return MobilizationDashboardService._apply_dates(qs, dates)

    @staticmethod
    def _plan_qs(requester, kind, project_id, dates=None):
        model = PlanService._MODELS[kind]
        return MobilizationDashboardService._apply_dates(MobilizationDashboardService._community_scoped(requester, model.objects.filter(community__project_id=project_id)), dates)

    @staticmethod
    def _assessment_qs(requester, model, project_id, dates=None):
        return MobilizationDashboardService._apply_dates(MobilizationDashboardService._community_scoped(requester, model.objects.filter(community__project_id=project_id)), dates)

    # -- summary ------------------------------------------------------------- #
    @staticmethod
    def project_summary(requester, project_id, *, include_unreviewed: bool = False, dates=None) -> dict:
        """Mobilization-owned aggregate widgets for a project (see class docstring). `dates` windows every widget by created_at."""
        assessed = MobilizationDashboardService._assessment_qs(requester, NeedsAssessment, project_id, dates).values("community_id").distinct().count()
        prioritized = MobilizationDashboardService._assessment_qs(requester, NeedPrioritization, project_id, dates).values("community_id").distinct().count()

        quadrants = {q: 0 for q in Quadrant.values}
        for row in MobilizationDashboardService._stakeholder_qs(requester, project_id, dates).values("quadrant").annotate(n=Count("id")):
            quadrants[row["quadrant"]] = row["n"]

        resources_qs = MobilizationDashboardService._resource_item_qs(requester, project_id, dates)
        resources = {
            "functional": resources_qs.filter(status=ResourceStatus.FUNCTIONAL).count(),
            "non_functional": resources_qs.filter(status=ResourceStatus.NON_FUNCTIONAL).count(),
        }

        plans = {}
        for kind in MobilizationDashboardService._PLAN_KINDS:
            plan_qs = MobilizationDashboardService._plan_qs(requester, kind, project_id, dates)
            entry = {"final": plan_qs.filter(status=PlanStatus.FINAL).count()}
            if include_unreviewed:
                entry["draft"] = plan_qs.filter(status=PlanStatus.DRAFT).count()
            plans[kind] = entry

        dip_qs = MobilizationDashboardService._dip_qs(requester, project_id, dates)
        dip = {"approved": dip_qs.filter(status=DIPStatus.APPROVED).count()}
        if include_unreviewed:
            dip["submitted"] = dip_qs.filter(status=DIPStatus.SUBMITTED).count()
            dip["draft"] = dip_qs.filter(status=DIPStatus.DRAFT).count()

        return {
            "success": True,
            "message": "Mobilization summary retrieved.",
            "data": {
                "communities": {"assessed": assessed, "prioritized": prioritized},
                "stakeholders_by_quadrant": quadrants,
                "screening_total": MobilizationDashboardService._screening_qs(requester, dates).count(),
                "resources": resources,
                "plans_by_status": plans,
                "dip_by_status": dip,
            },
        }

    # -- one community's roll-up (W-DASH-020) -------------------------------- #
    @staticmethod
    def community_summary(requester, community_id) -> Optional[dict]:
        """The community hub's "At a glance" chips for a single community.

        Approved-only on exactly the terms the class docstring sets out: the
        mobile-captured tools (stakeholders, resources, needs, prioritization,
        problem tools) exist in these tables only once reviewed, so a row's
        existence *is* its approval; the status-bearing web tools count their
        approved analogue, which is why plans are counted FINAL-only.

        `PlanService.export_count` cannot answer the plan question — it counts a
        plan's *rows* whatever its status, so a community whose seven plans are
        all drafts would report them as finalized.

        Returns None when the community is out of the caller's scope, so the
        caller answers NOT_FOUND rather than a roll-up of honest-looking zeroes.
        """
        if not _community_in_scope(requester, community_id):
            return None

        scoped = MobilizationDashboardService._community_scoped
        stakeholder_qs = scoped(requester, Stakeholder.objects.filter(community_id=community_id))
        quadrants = {q: 0 for q in Quadrant.values}
        for row in stakeholder_qs.values("quadrant").annotate(n=Count("id")):
            quadrants[row["quadrant"]] = row["n"]

        resource_qs = scoped(requester, ResourceItem.objects.filter(entry__community_id=community_id), prefix="entry__community")
        plan_final = 0
        for kind in MobilizationDashboardService._PLAN_KINDS:
            model = PlanService._MODELS[kind]
            if scoped(requester, model.objects.filter(community_id=community_id)).filter(status=PlanStatus.FINAL).exists():
                plan_final += 1

        return {
            "community": str(community_id),
            "stakeholders": {"total": stakeholder_qs.count(), "by_quadrant": quadrants},
            "resources": {
                "total": resource_qs.count(),
                "functional": resource_qs.filter(status=ResourceStatus.FUNCTIONAL).count(),
                "non_functional": resource_qs.filter(status=ResourceStatus.NON_FUNCTIONAL).count(),
            },
            "needs": {
                "assessed": scoped(requester, NeedsAssessment.objects.filter(community_id=community_id)).exists(),
                "prioritized": scoped(requester, NeedPrioritization.objects.filter(community_id=community_id)).exists(),
            },
            "problems": {
                "trees": scoped(requester, ProblemTree.objects.filter(community_id=community_id)).count(),
                "analyses": scoped(requester, ProblemAnalysisEntry.objects.filter(community_id=community_id)).count(),
            },
            "plans": {"final": plan_final, "total": len(MobilizationDashboardService._PLAN_KINDS)},
        }

    # -- time series (per-period counts for the activity chart) ------------- #
    @staticmethod
    def _bucket(qs, interval):
        """created_at → [{"period": "YYYY-MM-DD", "count": n}] truncated to interval."""
        rows = qs.annotate(period=Trunc("created_at", interval)).values("period").annotate(n=Count("id")).order_by("period")
        return [{"period": r["period"].date().isoformat() if r["period"] else None, "count": r["n"]} for r in rows if r["period"]]

    @staticmethod
    def timeseries(requester, project_id, *, interval: str = "month", dates=None) -> dict:
        """
        Per-period creation counts for the approved-only activity chart. Series:
        stakeholders, needs assessments, plans finalized, DIP approved, screenings.
        (Communities are composed in by reporting.DashboardService from projects.)
        """
        interval = interval if interval in MobilizationDashboardService._INTERVALS else "month"
        b = MobilizationDashboardService._bucket
        # Plans are one OneToOne model per family; bucket each finalized set and merge by period.
        plans_final: dict[str, int] = {}
        for kind in MobilizationDashboardService._PLAN_KINDS:
            for row in b(MobilizationDashboardService._plan_qs(requester, kind, project_id, dates).filter(status=PlanStatus.FINAL), interval):
                plans_final[row["period"]] = plans_final.get(row["period"], 0) + row["count"]

        series = {
            "stakeholders": b(MobilizationDashboardService._stakeholder_qs(requester, project_id, dates), interval),
            "needs": b(MobilizationDashboardService._assessment_qs(requester, NeedsAssessment, project_id, dates), interval),
            "plans_final": [{"period": p, "count": c} for p, c in sorted(plans_final.items())],
            "dip_approved": b(MobilizationDashboardService._dip_qs(requester, project_id, dates).filter(status=DIPStatus.APPROVED), interval),
            "screenings": b(MobilizationDashboardService._screening_qs(requester, dates), interval),
        }
        return {"success": True, "message": "Time series retrieved.", "data": {"interval": interval, "series": series}}

    # -- provenance (W-NFR-006) --------------------------------------------- #
    @staticmethod
    def _prov(entity_label, qs) -> dict:
        ids = [str(pk) for pk in qs.values_list("id", flat=True)]
        return {"entity_type": entity_label, "count": len(ids), "record_ids": ids}

    @staticmethod
    def provenance(requester, project_id, widget, *, include_unreviewed: bool = False, dates=None) -> dict:
        """
        Contributing approved record ids for one dashboard widget (dotted leaf key,
        matching project_summary's shape). `dates` mirrors the summary window so the
        drilled ids match the widget value. Unreviewed buckets (.draft/.submitted)
        require the caller to have already cleared the manager gate.
        """
        parts = widget.split(".")
        section = parts[0]
        result = None

        if section == "communities" and len(parts) == 2 and parts[1] in ("assessed", "prioritized"):
            model = NeedsAssessment if parts[1] == "assessed" else NeedPrioritization
            result = MobilizationDashboardService._prov(model._meta.label, MobilizationDashboardService._assessment_qs(requester, model, project_id, dates))
        elif section == "stakeholders" and len(parts) == 2 and parts[1] in Quadrant.values:
            qs = MobilizationDashboardService._stakeholder_qs(requester, project_id, dates).filter(quadrant=parts[1])
            result = MobilizationDashboardService._prov(Stakeholder._meta.label, qs)
        elif section == "screening" and parts[1:] == ["total"]:
            result = MobilizationDashboardService._prov(MobilizerScreening._meta.label, MobilizationDashboardService._screening_qs(requester, dates))
        elif section == "resources" and len(parts) == 2 and parts[1] in (ResourceStatus.FUNCTIONAL, ResourceStatus.NON_FUNCTIONAL):
            qs = MobilizationDashboardService._resource_item_qs(requester, project_id, dates).filter(status=parts[1])
            result = MobilizationDashboardService._prov(ResourceItem._meta.label, qs)
        elif section == "plans" and len(parts) == 3 and parts[1] in MobilizationDashboardService._PLAN_KINDS and parts[2] in PlanStatus.values:
            if parts[2] == PlanStatus.DRAFT and not include_unreviewed:
                return {"success": False, "message": "Operational provenance is available to managers only.", "error_code": "FORBIDDEN"}
            model = PlanService._MODELS[parts[1]]
            qs = MobilizationDashboardService._plan_qs(requester, parts[1], project_id, dates).filter(status=parts[2])
            result = MobilizationDashboardService._prov(model._meta.label, qs)
        elif section == "dip" and len(parts) == 2 and parts[1] in DIPStatus.values:
            if parts[1] != DIPStatus.APPROVED and not include_unreviewed:
                return {"success": False, "message": "Operational provenance is available to managers only.", "error_code": "FORBIDDEN"}
            qs = MobilizationDashboardService._dip_qs(requester, project_id, dates).filter(status=parts[1])
            result = MobilizationDashboardService._prov(DIPlan._meta.label, qs)

        if result is None:
            return {"success": False, "message": f"Unknown dashboard widget '{widget}'.", "error_code": "NOT_FOUND"}
        result["widget"] = widget
        return {"success": True, "message": "Provenance retrieved.", "data": result}


# --------------------------------------------------------------------------- #
# Materializers — approved submission → typed rows (registered in apps.ready())
# --------------------------------------------------------------------------- #
def materialize_screening(submission) -> None:
    """Promote an approved MOB-02 submission into a MobilizerScreening (idempotent)."""
    payload = submission.payload or {}
    creator = submission.created_by
    screening = MobilizerScreening.objects.filter(source_submission_id=submission.id).first() or MobilizerScreening(source_submission_id=submission.id, created_by=creator)
    # The project comes from the submission's anchor, not the payload: the handset
    # already tells us which project it is syncing under, so scoping a screening costs
    # no change to mob02's schema and none to the sync contract.
    screening.project_id = submission.project_id
    ScreeningService._assign(screening, payload)
    if not screening.mobilizer_id:
        screening.mobilizer = ScreeningService._link_mobilizer(screening.name, screening.phone, screening.email, creator)
    try:
        with transaction.atomic():
            screening.save()
            assert_constraints()
    except IntegrityError:
        # A bad geo reference in a mobile payload must not block approval; keep
        # the identity/query columns and drop the unresolved geo FKs. Without the
        # savepoint above this never ran — the violation surfaced at COMMIT and took
        # the reviewer's whole approval with it (common/db.py).
        screening.state_id = screening.lga_id = screening.ward_id = screening.settlement_id = None
        screening.save()
        logger.warning("Screening %s materialised without geo (unresolved reference)", submission.id)


def materialize_stakeholder(submission) -> None:
    """Promote an approved MOB-05 submission into a Stakeholder, deriving its quadrant."""
    payload = submission.payload or {}
    community_id = submission.community_id or payload.get("community")
    if not community_id:
        logger.warning("Stakeholder submission %s has no community — skipped", submission.id)
        return
    stakeholder = Stakeholder.objects.filter(source_submission_id=submission.id).first() or Stakeholder(source_submission_id=submission.id, community_id=community_id, created_by=submission.created_by)
    stakeholder.community_id = community_id
    StakeholderService._apply(stakeholder, payload)
    stakeholder.save()
    QuadrantService.recompute_matrix(community_id)


def _parse_date(value):
    if not value:
        return None
    from datetime import date

    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def materialize_needs_assessment(submission) -> None:
    """Promote an approved MOB-09 submission; server recomputes scores and FLAGS
    (never overwrites) a mismatch against the device-computed scores (M-NFR-007)."""
    payload = submission.payload or {}
    community_id = submission.community_id or payload.get("community")
    if not community_id:
        logger.warning("Needs-assessment submission %s has no community — skipped", submission.id)
        return
    sections = payload.get("sections") or payload

    # Score under the SAME weight-set version the device used, so a match check is fair.
    current = WeightSetService.current()
    version = payload.get("weightset_version") or current.version
    weights = WeightSetService.weights_for(version) or current.weights
    result = scoring.score(sections, weights)

    device_normalized = payload.get("normalized") or payload.get("device_normalized") or {}
    mismatch = bool(device_normalized) and not scoring.scores_match(result["normalized"], device_normalized)

    final_ranking = payload.get("final_ranking") or result["suggested_ranking"]
    completed = payload.get("completed_by") or {}

    assessment = NeedsAssessment.objects.filter(source_submission_id=submission.id).first() or NeedsAssessment(source_submission_id=submission.id, created_by=submission.created_by)
    assessment.community_id = community_id
    assessment.sections = sections
    assessment.weightset_version = version
    assessment.sector_scores = result["sector_scores"]
    assessment.normalized = result["normalized"]
    assessment.max_possible = result["max_possible"]
    assessment.suggested_ranking = result["suggested_ranking"]
    assessment.final_ranking = final_ranking
    assessment.override_justification = payload.get("override_justification", "")
    assessment.identified_needs = payload.get("identified_needs") or {}
    assessment.device_normalized = device_normalized
    assessment.score_mismatch = mismatch
    assessment.completed_by_name = completed.get("name", "")
    assessment.completed_by_org = completed.get("org", "")
    assessment.completed_by_designation = completed.get("designation", "")
    assessment.completed_date = _parse_date(completed.get("date"))
    assessment.save()
    if mismatch:
        logger.warning("Needs-assessment %s: device/server score mismatch flagged (weightset v%s)", submission.id, version)


def _resolve_assessment_ref(ref, submission):
    """The MOB-09 assessment a MOB-10 record points at, by whichever id it used.

    Three spellings reach here and only one of them used to resolve:

    * `NeedsAssessment.id` — what the web sends, because the web is looking at the
      assessment row itself;
    * the source **submission's `client_uuid`** — what a handset sends, and the
      only identifier it *can* send. `NeedsAssessment` is created by this very
      materializer, so its id does not exist when the device captures the
      prioritization, and no pull stream carries it afterwards. Being able to
      prioritize an assessment that has never left the device is the whole of
      FR-M-011's alternate flow;
    * the submission's server id — what a device would hold after the sync
      response's `id_map` remap.

    Matching only the first meant **every mobile-captured prioritization was
    stored detached** from its assessment: `sector_normalized` fell back to `{}`,
    so the sector deficit tie-break in `rank()` read 0.0 for every need, and the
    web could not join the two. It failed silently — the reference was present and
    truthy, so there was no missing-reference branch to notice. Confirmed against a
    real offline-captured chain on 2026-07-30 (mobile
    `docs/BACKEND_SCORING_FIXES.md`, D4).

    An unresolvable reference is logged rather than swallowed, because the next
    version of this bug should be visible.
    """
    if not ref:
        return None

    # A malformed reference must not take down an approval: `filter(id=...)` on a
    # UUID column raises for anything that is not one.
    try:
        found = (
            NeedsAssessment.objects.filter(id=ref).first()
            or NeedsAssessment.objects.filter(source_submission__client_uuid=ref).first()
            or NeedsAssessment.objects.filter(source_submission_id=ref).first()
        )
    except (ValidationError, ValueError, TypeError):
        found = None

    if found is None:
        logger.warning(
            "Prioritization submission %s references assessment %s, which resolves "
            "to nothing — the ranking will have no sector scores to break ties on",
            submission.id,
            ref,
        )
    return found


def materialize_prioritization(submission) -> None:
    """Promote an approved MOB-10 submission; recompute the ranking server-side."""
    payload = submission.payload or {}
    community_id = submission.community_id or payload.get("community")
    if not community_id:
        logger.warning("Prioritization submission %s has no community — skipped", submission.id)
        return
    assessment = _resolve_assessment_ref(payload.get("assessment"), submission)
    sector_normalized = assessment.normalized if assessment else {}
    ranked = NeedPrioritizationService.rank(payload.get("items") or payload.get("need_items") or [], sector_normalized)

    prioritization = NeedPrioritization.objects.filter(source_submission_id=submission.id).first() or NeedPrioritization(source_submission_id=submission.id, created_by=submission.created_by)
    prioritization.community_id = community_id
    prioritization.assessment = assessment
    prioritization.items = ranked
    prioritization.save()


def _community_of(submission):
    return submission.community_id or (submission.payload or {}).get("community")


_ACTIVITY_COLUMNS = tuple(key for key, _ in plan_schemas.PLAN_COLUMNS["action"])


_ROADMAP_COLUMNS = tuple(key for key, _ in plan_schemas.PLAN_COLUMNS["transition"])


def _append_field_activity(submission, *, model, tool: str, entity_type: str, row_values) -> None:
    """Append an approved field-captured activity to a community's web-owned plan grid.

    Shared by MOB-08 → Action Plan (W-MOB08-040) and MOB-18 → Transition Road Map
    (W-MOB18-020). The two differ only in which plan they write and how the payload
    maps to its columns; every property below is the same for both, and each is the
    answer to a question that was got wrong once.

    **The plan's status is not disturbed.** A FINAL plan gains a row and stays FINAL.
    That is not a compromise: this row passed `captured → under_review → approved`,
    which is a stronger gate than a manager clicking Finalize. Flipping to DRAFT
    because one field worker added one activity would cut the whole community out of
    the tracker seeding and the prefill that read that plan — a far worse bug than any
    it would prevent.

    If the community has no plan yet, one is created as a DRAFT, with a consequence
    worth stating rather than hiding: the activity then does **not** reach the tracker
    until a manager finalizes. That is the review gate working (architecture §7.5).

    Idempotency has no unique constraint to lean on, because plan rows are JSONB. It
    matches on `provenance.submission` — the `source_submission_id` idiom expressed
    inside the document instead of as a column — under `select_for_update`.
    """
    payload = submission.payload or {}
    community_id = _community_of(submission)
    if not community_id:
        logger.warning("Field activity %s (%s) has no community — skipped", submission.id, tool)
        return

    plan = model.objects.select_for_update().filter(community_id=community_id).first()
    if plan is None:
        plan = model(community_id=community_id, created_by=submission.created_by)

    rows = [dict(r) if isinstance(r, dict) else r for r in (plan.rows or [])]
    existing = next(
        (i for i, row in enumerate(rows) if isinstance(row, dict) and (row.get("provenance") or {}).get("submission") == str(submission.id)),
        None,
    )

    row = row_values(payload)
    row["provenance"] = {
        "source": "mobile",
        "tool": tool,
        "submission": str(submission.id),
        "client_uuid": str(submission.client_uuid),
        "device_id": submission.device_id,
        "captured_at": submission.captured_at.isoformat() if submission.captured_at else None,
    }
    if existing is None:
        rows.append(row)
    else:
        row[plan_schemas.ROW_ID_KEY] = rows[existing].get(plan_schemas.ROW_ID_KEY, "")
        rows[existing] = row

    plan.rows = plan_schemas.ensure_row_ids(rows)[0]
    # Bumping the version is the interlock: a web editor holding a stale buffer now
    # gets a 409 instead of silently erasing this row on its next autosave.
    plan.version = int(plan.version or 1) + 1
    plan.save()
    AuditService.record(
        actor=submission.reviewed_by or submission.created_by,
        verb=AuditVerb.UPDATE,
        entity_type=entity_type,
        entity_id=plan.id,
        payload={"field_activity": str(submission.id), "status": plan.status, "version": plan.version, "rows": len(plan.rows)},
    )
    kind = next((k for k in _TRACKED_PLANS if PlanService._MODELS[k] is model), None)
    if kind and plan.status == PlanStatus.FINAL:
        _announce_plan_approved(plan, kind, submission.reviewed_by or submission.created_by)


#: The plans a living tracker is seeded from: MOB-08 → MON-01, MOB-18 → MON-03.
_TRACKED_PLANS = ("action", "transition")


def _announce_plan_approved(plan, kind: str, actor) -> None:
    """Tell the higher layers an approved (FINAL) plan changed (`common/events.py`).

    The handset's Activity Report lists a community's plan activities from its
    MON-01/MON-03 tracker rows, and those only existed after a manager created the
    tracker on the web and pressed "Sync" after every later approval. Nothing prompted
    either, so a field user picking "Action plan" on REP-05 saw an empty list for a
    community whose plan was approved. `monitoring` may not be imported from here
    (W-BE-001), so the fact is published and it creates or syncs the tracker itself.

    Fired on every save that leaves the plan FINAL — the Finalize click, an edit to a
    finalized plan, and a field activity approved onto one — never for a draft, so the
    review gate still decides what reaches the tracker (architecture §7.5). `actor` is
    the person whose approval this is, whose scope the plan is read under; it rides the
    payload as an object because the bus is in-process and nothing serializes it.
    """
    events.publish("plan.approved", {"kind": kind, "community": str(plan.community_id), "plan": str(plan.id), "actor": actor})


def materialize_action_plan_activity(submission) -> None:
    """MOB-08's field activity → the community's Action Plan (W-MOB08-040)."""

    def row_values(payload):
        row = {key: payload.get(key, "") for key in _ACTIVITY_COLUMNS}
        row["status"] = payload.get("status") or "planned"
        return row

    _append_field_activity(
        submission,
        model=ActionPlan,
        tool="mob08_activity",
        entity_type="mobilization.ActionPlan",
        row_values=row_values,
    )


def materialize_transition_roadmap_activity(submission) -> None:
    """MOB-18's field activity → the community's Transition Road Map (W-MOB18-020).

    **The timeline arrives as one object and lands as two columns.** The capture asks
    for a month range in a single `date_range` control, because a range whose end
    precedes its start is one bad answer rather than two and only a control holding
    both halves can refuse it. The plan row has carried `timeline_start` and
    `timeline_end` since MOB-18 shipped, and the web grid renders them as two `month`
    inputs. This split is the only place the two shapes meet, and it belongs here
    rather than in the document: a published document is a contract with the renderer,
    not a description of the table it eventually reaches.

    No `status`. A roadmap row has no status column — MON-03 seeds every row
    `planned` itself — so unlike MOB-08 there is nothing for a field worker to answer.
    """

    def row_values(payload):
        timeline = payload.get("timeline") or {}
        row = {key: payload.get(key, "") for key in _ROADMAP_COLUMNS}
        row["timeline_start"] = (timeline.get("start") or "") if isinstance(timeline, dict) else ""
        row["timeline_end"] = (timeline.get("end") or "") if isinstance(timeline, dict) else ""
        return row

    _append_field_activity(
        submission,
        model=TransitionRoadmap,
        tool="mob18_activity",
        entity_type="mobilization.TransitionRoadmap",
        row_values=row_values,
    )


def materialize_resources(submission) -> None:
    """Promote an approved MOB-07 submission into a ResourceMappingEntry + items."""
    payload = submission.payload or {}
    community_id = _community_of(submission)
    if not community_id:
        logger.warning("Resource submission %s has no community — skipped", submission.id)
        return
    entry = ResourceMappingEntry.objects.filter(source_submission_id=submission.id).first() or ResourceMappingEntry(source_submission_id=submission.id, created_by=submission.created_by)
    entry.community_id = community_id
    entry.completed_by = payload.get("completed_by", "")
    entry.save()
    entry.items.all().delete()  # idempotent rebuild of child rows
    for row in payload.get("resources") or []:
        ResourceItem.objects.create(
            entry=entry,
            resource_type_name=row.get("resource_type_name", ""),
            available=bool(row.get("available", True)) if not isinstance(row.get("available"), str) else row.get("available") == "yes",
            description=row.get("description", ""),
            status=row.get("status", ""),
            location=row.get("location", ""),
            owned_managed_by=row.get("owned_managed_by", ""),
            utilization_plan=row.get("utilization_plan", ""),
            created_by=submission.created_by,
        )


def materialize_problem_tree(submission) -> None:
    """Promote an approved MOB-11 submission into a ProblemTree (trees normalized to ≤2 levels)."""
    payload = submission.payload or {}
    community_id = _community_of(submission)
    if not community_id:
        logger.warning("Problem-tree submission %s has no community — skipped", submission.id)
        return
    tree = ProblemTree.objects.filter(source_submission_id=submission.id).first() or ProblemTree(source_submission_id=submission.id, created_by=submission.created_by)
    tree.community_id = community_id
    tree.core_problem = payload.get("core_problem", "")
    tree.causes = ProblemTreeService._normalize(payload.get("root_causes") or payload.get("causes"))
    tree.effects = ProblemTreeService._normalize(payload.get("effects"))
    tree.save()


def materialize_problem_analysis(submission) -> None:
    """Promote an approved MOB-12 submission into a ProblemAnalysisEntry."""
    payload = submission.payload or {}
    community_id = _community_of(submission)
    if not community_id:
        logger.warning("Problem-analysis submission %s has no community — skipped", submission.id)
        return
    entry = ProblemAnalysisEntry.objects.filter(source_submission_id=submission.id).first() or ProblemAnalysisEntry(source_submission_id=submission.id, created_by=submission.created_by)
    entry.community_id = community_id
    entry.completed_by = payload.get("completed_by", "")
    entry.rows = payload.get("problems") or payload.get("rows") or []
    entry.save()


def stakeholder_labels(ids) -> dict:
    """{id: name} for stakeholders a submission references. Registered with
    `forms_engine.display`, which sits below this module and cannot import it."""
    wanted = list(dict.fromkeys(str(i) for i in (ids or []) if i))
    if not wanted:
        return {}
    return {str(row.id): row.name for row in Stakeholder.objects.filter(id__in=wanted).only("id", "name")}


def dip_day_labels(ids) -> dict:
    """{id: label} for DIP days a REP-06/07 submission was captured against —
    the settlement and the date, which is how a reviewer identifies one."""
    wanted = list(dict.fromkeys(str(i) for i in (ids or []) if i))
    if not wanted:
        return {}
    labels = {}
    for row in DIPDayPlan.objects.filter(id__in=wanted).only("id", "settlement_name", "day_date"):
        stamp = row.day_date.isoformat() if row.day_date else ""
        settlement = row.settlement_name or ""
        labels[str(row.id)] = " · ".join(part for part in (settlement, stamp) if part) or str(row.id)
    return labels


def dip_labels(ids) -> dict:
    """{id: label} for the DIP headers a `mob13_day_plan` submission was filed
    against — round, year, team and ward, which is how a reviewer tells one plan
    from the next (there may be a dozen open for one LGA in a campaign week)."""
    wanted = list(dict.fromkeys(str(i) for i in (ids or []) if i))
    if not wanted:
        return {}
    labels = {}
    for dip in DIPlan.objects.filter(id__in=wanted).select_related("ward", "lga"):
        parts = [f"{dip.get_round_type_display()} {dip.year}", dip.team_code, dip.ward.name_en if dip.ward_id else (dip.lga.name_en if dip.lga_id else "")]
        labels[str(dip.id)] = " · ".join(part for part in parts if part) or str(dip.id)
    return labels


def register_mobilization_display_resolvers() -> None:
    """Teach forms_engine how to name this module's referenced entities (from ready())."""
    from forms_engine.display import register_entity_resolver

    register_entity_resolver("stakeholder", stakeholder_labels)
    register_entity_resolver("dip_day", dip_day_labels)
    register_entity_resolver("dip", dip_labels)


# --------------------------------------------------------------------------- #
# MOB-02 cross-field checks (W-MOB02-030)
# --------------------------------------------------------------------------- #
CODE_SCREENING_PHONE_INVALID = "SCREENING_PHONE_INVALID"


def check_screening(payload: dict) -> list[dict]:
    """A screening's phone must be an 11-digit Nigerian number — digits only.

    The published mob02 schema has carried `NG_PHONE_PATTERN` since v2, so a
    current handset is already stopped at capture. This exists for the records
    that schema cannot reach: **v1 captures**. A published schema is never
    mutated (a change is a new version), in-flight submissions keep the version
    they were validated against (P-QA-5), and v1's `phone` had only
    `minLength: 1` — so a record sitting in an old device's outbox can still
    arrive with letters in it, and nothing on the ingest path would have
    objected.

    That matters more here than it looks, because `phone` is the dedupe key:
    `_link_mobilizer` matches a re-screening to an existing mobilizer by it. A
    number with letters in it cannot match anything, so it silently creates a
    second mobilizer for the same person — which is the kind of duplicate nobody
    finds until a payment sheet is short.

    Registered through `register_validator`, so the rule is enforced per record
    at ingest whatever version it was captured under, and the reason reaches the
    worker in plain language (FR-M-050). Same shape as MON-04's attendee-phone
    check, which validates through the same function.
    """
    payload = payload or {}
    phone = str(payload.get("phone") or "").strip()
    if not phone:
        return []  # required-ness is the schema's job, not this one's
    try:
        validate_ng_phone_number(phone)
    except ValidationError:
        return [{"code": CODE_SCREENING_PHONE_INVALID, "path": "phone", "message": NG_PHONE_MESSAGE}]
    return []


CODE_STAKEHOLDER_CONTACT_INVALID = "STAKEHOLDER_CONTACT_INVALID"
CODE_INFLUENCER_CONTACT_INVALID = "INFLUENCER_CONTACT_INVALID"


def _bad_phone(value) -> bool:
    """Given, and not an 11-digit Nigerian number."""
    text = str(value or "").strip()
    if not text:
        return False  # optional: absence is not an error
    try:
        validate_ng_phone_number(text)
    except ValidationError:
        return True
    return False


def check_stakeholder(payload: dict) -> list[dict]:
    """A stakeholder's contact is a phone number, if it is anything (W-MOB05-020).

    The field is optional, so an empty one passes. What it may not be is a phone
    number with letters in it: the rendering contract declares this field
    `type="phone", keyboard="phone"`, and every value on the instance is a bare
    11-digit number — the SRD's "optional email" clause described something
    nothing ever offered, and was dropped on 2026-08-21.

    Enforced here rather than by a schema `pattern` because the pattern would need
    a new mob05 version, and this rule applies to the versions already published
    just as much as to the next one. Same approach as `check_screening`.
    """
    if _bad_phone((payload or {}).get("contact")):
        return [{"code": CODE_STAKEHOLDER_CONTACT_INVALID, "path": "contact", "message": NG_PHONE_MESSAGE}]
    return []


def check_community_mapping(payload: dict) -> list[dict]:
    """An influencer's contact is a phone number too (W-MOB04-010).

    Same field, same rendering-contract declaration, same data — reported per row
    so the device can put the message on the card it belongs to, the convention
    MON-04 and REP-06/07 already use.
    """
    violations: list[dict] = []
    for i, row in enumerate((payload or {}).get("influencers") or []):
        row = row or {}
        if _bad_phone(row.get("contact")):
            name = str(row.get("name") or f"influencer {i + 1}").strip()
            violations.append(
                {
                    "code": CODE_INFLUENCER_CONTACT_INVALID,
                    "path": f"influencers/{i}/contact",
                    "message": f"Enter a valid 11-digit Nigerian phone number for {name} (e.g. 08012345678).",
                }
            )
    return violations


# --------------------------------------------------------------------------- #
# MOB-13 field leg — a day plan captured on the handset (W-MOB13-050, M-MOB13-020)
#
# The web planner stays the owner of the plan: its header (round, geo, team), its
# approval and its sign-offs. What moved to the field is the one thing the team
# knows better than the supervisor — where they will be on each day and what they
# need to get there. A `mob13_day_plan` submission is ONE day against ONE header,
# goes through the generic review queue like every other capture, and on approval
# becomes a `DIPDayPlan` row beside the planner's own. The row then rides the
# `dip_schedule` inbox stream like any other day once the plan is approved, so the
# team's tally and non-compliance tiles unlock against a day the team itself filed.
# --------------------------------------------------------------------------- #
CODE_DIP_NOT_FOUND = "DIP_NOT_FOUND"
CODE_DIP_DAY_DATE_TAKEN = "DIP_DAY_DATE_TAKEN"
CODE_HEADS_WITHOUT_SCATTERED = "HEADS_WITHOUT_SCATTERED"


def _yes(value: Any) -> bool:
    """A `yes_no` answer arrives as the option code, or a bool from a strict client."""
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("yes", "true", "y")


def check_day_plan(payload: dict) -> list[dict]:
    """Cross-field rule the schema cannot state: household heads are listed only
    when the settlement was said to be scattered (the render hides the list
    otherwise, so a stale value here is a client that did not clear a hidden field)."""
    payload = payload or {}
    heads = [h for h in (payload.get("scattered_household_heads") or []) if isinstance(h, dict) and (h.get("head_name") or "").strip()]
    if heads and not _yes(payload.get("scattered_households")):
        return [{"code": CODE_HEADS_WITHOUT_SCATTERED, "path": "scattered_household_heads", "message": "Household heads are listed only when the settlement is scattered."}]
    return []


def resolve_day_plan_anchors(payload: dict) -> dict:
    """The project is the plan's, not something the device restates (same reasoning
    as REP-06/07's resolver in monitoring: a blank project is a record nobody's
    scoped queue can see)."""
    dip = DIPlan.objects.filter(id=(payload or {}).get("dip")).only("project_id").first()
    return {"project": str(dip.project_id)} if dip and dip.project_id else {}


def ingest_day_plan(submission) -> dict:
    """Refuse, at push time, a day the plan cannot take.

    An ingest handler rather than a materializer check for the reason monitoring's
    attendance anchor gives: a materializer runs after approval and cannot refuse,
    so a bad reference would be filed against nothing or dropped silently. Here the
    worker sees the reason while they still hold the handset. Three refusals:

    * the header does not exist — deleted on the web between pull and push;
    * the header is outside the capturer's own scope — the pick list is scoped on
      pull, so this is a stale cache or a forged id, and either way not theirs;
    * this capturer already filed a day on that date for this plan. Only *their
      own*: under one header every field user has their own day plans, so one
      date legitimately carries several days — one per person — beside whatever
      the planner authored for the team. What one person cannot do is file the
      same date twice; a change is a new capture superseding the old (§7.6).

    Registers **no surface owner**: the record is reviewed in the generic queue.
    """
    payload = submission.payload or {}
    dip_id = payload.get("dip")
    dip = DIPlan.objects.filter(id=dip_id).first() if dip_id else None
    if not dip:
        return {
            "success": False,
            "error_code": "VALIDATION_ERROR",
            "message": "This plan is no longer on the server — pull again and pick the current one.",
            "data": {"errors": [{"code": CODE_DIP_NOT_FOUND, "path": "dip", "message": "Plan not found."}]},
        }
    if _dip_in_scope(submission.created_by, dip.id) is None:
        return {
            "success": False,
            "error_code": "FORBIDDEN",
            "message": "This plan is outside your assignment.",
            "data": {"errors": [{"code": CODE_DIP_NOT_FOUND, "path": "dip", "message": "Plan outside your scope."}]},
        }
    capturer_id = getattr(submission.created_by, "pk", None)
    taken = dip.days.filter(day_date=payload.get("day_date"), source_submission_id__isnull=False, created_by_id=capturer_id).exclude(source_submission_id=submission.id)
    if capturer_id and taken.exists():
        return {
            "success": False,
            "error_code": "VALIDATION_ERROR",
            "message": f"You already filed a day plan for {payload.get('day_date')} on this plan. Open that record to change it, or pick another date.",
            "data": {"errors": [{"code": CODE_DIP_DAY_DATE_TAKEN, "path": "day_date", "message": "You already have a day on this date."}]},
        }
    return {"success": True}


def materialize_day_plan(submission) -> None:
    """Promote an approved `mob13_day_plan` submission into a `DIPDayPlan` on its
    header (idempotent on `source_submission_id`), and bump the plan so both inbox
    streams mention it on the next pull.

    Never refuses: approved work is not dropped here. A header deleted between
    capture and approval is the one case with nowhere to file, and it is logged the
    way REP-06/07 log an unknown day. The duplicate-date guard lives at ingest; a
    race that slips two approvals through for one date leaves two rows for the
    planner to see rather than one approval silently lost.
    """
    payload = submission.payload or {}
    dip = DIPlan.objects.filter(id=payload.get("dip")).first()
    if not dip:
        logger.warning("MOB-13 day plan %s references an unknown DIP %s — not materialized", submission.id, payload.get("dip"))
        return
    row = DIPDayPlan.objects.filter(source_submission_id=submission.id).first() or DIPDayPlan(source_submission_id=submission.id, created_by=submission.created_by)
    row.dip = dip
    # A field day is its filer's (W-MOB13-070) — the payload cannot say otherwise.
    row.assigned_to = submission.created_by if getattr(submission.created_by, "pk", None) else None
    row.day_date = payload.get("day_date")
    for field in _DAY_STR_FIELDS:
        setattr(row, field, payload.get(field, "") or "")
    row.scattered_households = _yes(payload.get("scattered_households"))
    # The form captures heads as cards (`{head_name}`) so they can be added one at
    # a time; the column is the planner's plain list of names.
    row.scattered_household_heads = [(h.get("head_name") or "").strip() for h in (payload.get("scattered_household_heads") or []) if isinstance(h, dict) and (h.get("head_name") or "").strip()]
    row.high_risk = _yes(payload.get("high_risk"))
    row.important_places = [p for p in (payload.get("important_places") or []) if isinstance(p, dict) and p.get("type")]
    for field in _DAY_INT_FIELDS:
        row.__dict__[field] = _non_negative_int(payload.get(field)) or 0
    row.save()
    # `updated_at` is the delta key of both `dip_schedule` and `dip_plans`; a plan
    # whose days changed under it has to move on the cursor or no handset hears.
    dip.save(update_fields=["updated_at"])
    AuditService.record(
        actor=submission.created_by,
        verb=AuditVerb.CREATE,
        entity_type="mobilization.DIPDayPlan",
        entity_id=row.id,
        metadata={"dip": str(dip.id), "day_date": str(row.day_date), "source": "field", "submission": str(submission.id)},
    )


# --------------------------------------------------------------------------- #
# MOB-13 day outcome (W-MOB13-060, M-MOB13-030) — "was this day achieved?"
#
# Recorded by the team from the handset after the day, correctable on the web. The
# handset write is the living-tracker row-delta pattern reused whole: a system-mode
# tool `mob13_day_outcome` carries {dip_day, outcome_version, status, reason_code,
# comment}, is applied inside the sync batch and auto-approved, and a stale
# `outcome_version` is refused with the current row so the device re-applies on top
# (M-MON01-030's flow, for a day). No review queue: a supervisor corrects instead.
# One core, `_apply_day_outcome`, serves both paths so the rules exist once.
# --------------------------------------------------------------------------- #
CODE_DAY_NOT_REACHED = "DAY_NOT_REACHED"
CODE_DIP_NOT_APPROVED = "DIP_NOT_APPROVED"
CODE_REASON_REQUIRED = "REASON_REQUIRED"


def _outcome_refusal(code: str, path: str, message: str, *, error_code: str = "VALIDATION_ERROR") -> dict:
    return {"success": False, "message": message, "error_code": error_code, "data": {"errors": [{"code": code, "path": path, "message": message}]}}


def _apply_day_outcome(day: DIPDayPlan, data: dict, actor, *, source: str, ip=None) -> dict:
    """Record a day's outcome — the one place the rules live (handset delta and web
    PATCH both land here). Mutates nothing on any failure path.

    Rules: the plan must be approved (an outcome on a draft is a plan nobody signed);
    the day must have arrived (`day_date <= today`, local date — a UTC date would
    refuse a worker recording just after midnight WAT); the presented
    `outcome_version` must match (else `STALE_ROW_VERSION` with the current row);
    a reason is required unless the day was achieved; the reason must be a live
    `day_outcome_reasons` code (W-SYS-013). On success the version bumps and the
    plan's `updated_at` moves, so both inbox streams mention the change.
    """
    from refdata.services import unknown_option_codes

    data = data or {}
    dip = day.dip
    if dip.status != DIPStatus.APPROVED:
        return _outcome_refusal(CODE_DIP_NOT_APPROVED, "dip_day", "This plan has not been approved yet — an outcome is recorded against a signed-off plan.")
    if day.day_date and day.day_date > timezone.localdate():
        return _outcome_refusal(CODE_DAY_NOT_REACHED, "dip_day", f"This day is planned for {day.day_date.isoformat()} — record its outcome on or after that day.")
    try:
        presented = int(data.get("outcome_version"))
    except (TypeError, ValueError):
        return _outcome_refusal("VALIDATION_ERROR", "outcome_version", "outcome_version must be a whole number.")
    if presented != day.outcome_version:
        return {
            "success": False,
            "message": "This day's outcome was changed by someone else — the current record is shown; apply your change again.",
            "error_code": "STALE_ROW_VERSION",
            "data": {"current_row": DIPService._outcome_dict(day)},
        }
    status = str(data.get("status") or "").strip()
    if status not in DayOutcomeStatus.values:
        return _outcome_refusal("VALIDATION_ERROR", "status", "status must be achieved, partially_achieved or not_achieved.")
    reason = str(data.get("reason_code") or "").strip()
    comment = str(data.get("comment") or "").strip()
    if status != DayOutcomeStatus.ACHIEVED and not reason:
        return _outcome_refusal(CODE_REASON_REQUIRED, "reason_code", "Say why the day was not fully achieved — pick a reason.")
    unknown = unknown_option_codes({"reason_code": DAY_OUTCOME_REASONS_LIST}, {"reason_code": reason})
    if unknown:
        listed = ", ".join(f'"{c}"' for c in unknown["reason_code"])
        return {
            "success": False,
            "message": f"{listed} is not a day outcome reason on this instance.",
            "error_code": "VALIDATION_ERROR",
            "data": {
                "errors": [
                    {
                        "code": "UNKNOWN_OPTION_CODE",
                        "path": "reason_code",
                        "message": f"{listed} is not an option for reason_code.",
                        "detail": f"option list '{DAY_OUTCOME_REASONS_LIST}' has no such code",
                    }
                ]
            },
        }
    if status == DayOutcomeStatus.ACHIEVED:
        reason = ""
    day.outcome_status = status
    day.outcome_reason_code = reason
    day.outcome_comment = comment
    day.outcome_by = actor if getattr(actor, "pk", None) else None
    day.outcome_at = timezone.now()
    day.outcome_version = presented + 1
    day.save(update_fields=["outcome_status", "outcome_reason_code", "outcome_comment", "outcome_by", "outcome_at", "outcome_version", "updated_at"])
    dip.save(update_fields=["updated_at"])  # the delta key of `dip_schedule` and `dip_plans`
    AuditService.record(
        actor=actor,
        verb=AuditVerb.UPDATE,
        entity_type="mobilization.DIPDayPlan",
        entity_id=day.id,
        metadata={"dip": str(dip.id), "day_date": str(day.day_date), "outcome": status, "reason_code": reason, "source": source, "outcome_version": day.outcome_version},
        ip=ip,
    )
    return {"success": True, "message": "Day outcome recorded.", "data": DIPService._outcome_dict(day)}


def apply_day_outcome_delta(submission) -> dict:
    """Delta handler for `mob13_day_outcome` on the sync batch (registered with
    workflow's `register_delta_handler`, as MON-01's is).

    Scope is the gate, as for a tracker row: this write bypasses the review queue and
    lands on a signed-off plan, so a device may mark only a day it could have been
    handed — the same `_dip_in_scope` the schedule stream filters on. Any user in the
    plan's scope may mark any of its days (team days have no owner; `outcome_by`
    records who). A `FORBIDDEN` or `NOT_FOUND` here rolls the carrier back entirely.
    """
    payload = submission.payload or {}
    day = DIPDayPlan.objects.select_for_update().select_related("dip").filter(id=payload.get("dip_day")).first()
    if not day:
        return {"success": False, "message": "Day plan not found.", "error_code": "NOT_FOUND"}
    if _dip_in_scope(submission.created_by, day.dip_id) is None:
        return {"success": False, "message": "This plan is outside your assigned area.", "error_code": "FORBIDDEN"}
    result = _apply_day_outcome(day, payload, submission.created_by, source="sync")
    if result["success"]:
        result["reason_code"] = REASON_AUTO_APPLIED_DAY_OUTCOME
    return result


def resolve_day_outcome_anchors(payload: dict) -> dict:
    """The carrier's project is the plan's — `_refuse_out_of_scope` skips a blank
    project, so without this a device assigned elsewhere could mark a day here."""
    day = DIPDayPlan.objects.filter(id=(payload or {}).get("dip_day")).select_related("dip").only("dip__project_id").first()
    return {"project": str(day.dip.project_id)} if day and day.dip.project_id else {}


def register_mobilization_materializers() -> None:
    """Wire the mobile-captured tools into the review→materialize hook (called from apps.ready())."""
    from projects.services import materialize_community
    from workflow.services import register_anchor_resolver, register_delta_handler, register_ingest_handler, register_materializer, register_validator

    # mob04 lives in projects (Community is its model) but projects sits below
    # workflow in the layers, so the registration happens here — mobilization
    # legally imports both and simply wires them together.
    register_materializer("mob04_community", materialize_community)
    register_materializer("mob02_screening", materialize_screening)
    register_materializer("mob05_stakeholder", materialize_stakeholder)
    register_materializer("mob07_resource", materialize_resources)
    register_materializer("mob09_needs", materialize_needs_assessment)
    register_materializer("mob10_prioritization", materialize_prioritization)
    register_materializer("mob11_problem_tree", materialize_problem_tree)
    register_materializer("mob12_problem_analysis", materialize_problem_analysis)
    register_materializer("mob08_activity", materialize_action_plan_activity)
    register_materializer("mob18_activity", materialize_transition_roadmap_activity)

    # Cross-field checks the schema cannot express, or cannot reach: mob02 v1 has
    # no phone pattern and a v1 capture can still arrive (see `check_screening`).
    register_validator("mob02_screening", check_screening)
    register_validator("mob05_stakeholder", check_stakeholder)
    register_validator("mob04_community", check_community_mapping)

    # MOB-13's field leg (W-MOB13-050): a day filed against a web DIP header.
    register_materializer(MOB13_DAY_PLAN_TOOL, materialize_day_plan)
    register_validator(MOB13_DAY_PLAN_TOOL, check_day_plan)
    register_anchor_resolver(MOB13_DAY_PLAN_TOOL, resolve_day_plan_anchors)
    register_ingest_handler(MOB13_DAY_PLAN_TOOL, ingest_day_plan)
    # MOB-13 day outcome (W-MOB13-060): a row-delta-style write, applied in the batch.
    register_delta_handler(MOB13_DAY_OUTCOME_TOOL, apply_day_outcome_delta)
    register_anchor_resolver(MOB13_DAY_OUTCOME_TOOL, resolve_day_outcome_anchors)


# --------------------------------------------------------------------------- #
# Phase 52 — plan grids from a spreadsheet (MOB-08/14/15/16/17/18/19)
# --------------------------------------------------------------------------- #
_PLAN_IMPORT_LIMIT = 500


class PlanImportService:
    """A plan grid's rows from a filled-in template (phase 52).

    The template is generated from the grid's own definition — `PLAN_COLUMNS` for the
    headers (the labels the grid shows), `ROW_SCHEMAS` for which columns hold several
    values, `PLAN_OPTION_LISTS` for the dropdowns — so a column eHA adds to a plan
    reaches its template with no second edit.

    Imported rows are **appended** to the plan through `PlanService.save_plan`, with
    the plan's current version: the same validation, row ids, audit record and
    version guard as a save from the grid. MOB-19's ten areas are fixed, so its
    import *updates* the row whose area it names instead. A finalized plan is refused
    — reopen it first, exactly as the grid requires.
    """

    @staticmethod
    def _choices(kind: str) -> dict:
        """column -> {code: label} for every coded column of this plan."""
        from refdata.services import option_labels

        bindings = plan_schemas.PLAN_OPTION_LISTS.get(kind) or {}
        labels = option_labels(set(bindings.values())) if bindings else {}
        choices = {column: labels.get(list_code, {}) for column, list_code in bindings.items()}
        if kind == "sustainability":
            choices["area"] = dict(plan_schemas.SUSTAINABILITY_AREAS)
        return choices

    @staticmethod
    def _multi(kind: str) -> set:
        props = (plan_schemas.ROW_SCHEMAS[kind].get("properties") or {})
        return {key for key, spec in props.items() if spec.get("type") == "array"}

    @staticmethod
    def build_template(requester, community_id, kind: str) -> dict:
        if kind not in PlanService._MODELS:
            return {"success": False, "message": "Unknown plan type.", "error_code": "NOT_FOUND"}
        auth = authorize(requester, PLAN_PERMISSION)
        if not auth["success"]:
            return auth
        if not _community_in_scope(requester, community_id):
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        from common.xlsx_import import build_workbook

        columns = plan_schemas.PLAN_COLUMNS[kind]
        headers = [label for _, label in columns]
        choices = PlanImportService._choices(kind)
        multi = PlanImportService._multi(kind)
        required = set(plan_schemas.ROW_SCHEMAS[kind].get("required") or [])
        references = []
        for key, label in columns:
            if key not in choices:
                continue
            references.append(
                {
                    "title": label[:31],
                    "headers": ["label", "code"],
                    "rows": [[text, code] for code, text in choices[key].items()],
                    # A multi-value column cannot be a one-pick dropdown; its sheet is a list to copy from.
                    "dropdown_column": None if key in multi else label,
                }
            )
        notes = [f"{plan_schemas.PLAN_TITLES[kind]} — one row per line of the plan."]
        if required:
            notes.append("Required: " + ", ".join(label for key, label in columns if key in required) + ".")
        if multi:
            notes.append("Columns that take several values (" + ", ".join(label for key, label in columns if key in multi) + ") take them separated by ';' — use the labels on their sheet.")
        if kind == "sustainability":
            notes.append("The ten sustainability areas are fixed: each row updates the area it names, and an area left out is left as it is.")
        else:
            notes.append("Rows are added after the plan's existing rows; nothing already in the plan is changed.")
        notes.append("Upload, run 'Validate', then 'Import'. Nothing is written until every row is valid. A finalized plan must be reopened first.")
        data = build_workbook(sheet_title=plan_schemas.PLAN_TITLES[kind][:31], columns=headers, references=references, widths={h: 26 for h in headers}, notes=notes)
        return {
            "success": True,
            "message": "Template.",
            "data": {"bytes": data, "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "filename": f"{kind.replace('_', '-')}-plan-import.xlsx"},
        }

    @staticmethod
    def _coerce(kind: str, raw_rows: list) -> tuple[list, list]:
        """Spreadsheet rows → plan rows, plus `{row, error}` problems found on the way."""
        from common.xlsx_import import match_choice

        columns = plan_schemas.PLAN_COLUMNS[kind]
        by_header = {}
        for key, label in columns:
            by_header[label.casefold()] = key
            by_header[key.casefold()] = key
        choices = PlanImportService._choices(kind)
        multi = PlanImportService._multi(kind)
        props = plan_schemas.ROW_SCHEMAS[kind].get("properties") or {}
        rows, errors = [], []
        for index, raw in enumerate(raw_rows, start=1):
            row: dict = {}
            for header, value in raw.items():
                key = by_header.get(str(header or "").strip().casefold())
                if not key:
                    continue
                text = (value or "").strip()
                if key in multi:
                    parts = [part.strip() for part in text.replace("\n", ";").split(";")]
                    parts = [part for part in parts if part]
                    if key in choices:
                        codes = []
                        for part in parts:
                            code, ok = match_choice(part, choices[key])
                            if not ok:
                                errors.append({"row": index, "error": f"{dict(columns)[key]}: '{part}' is not one of the listed values."})
                            elif code not in codes:
                                codes.append(code)
                        row[key] = codes
                    else:
                        row[key] = parts
                elif key in choices:
                    code, ok = match_choice(text, choices[key])
                    if not ok:
                        errors.append({"row": index, "error": f"{dict(columns)[key]}: '{text}' is not one of the listed values."})
                    row[key] = code or ""
                else:
                    kinds = props.get(key, {}).get("type")
                    if text and isinstance(kinds, list) and "number" in kinds:
                        try:
                            number = float(text.replace(",", ""))
                            row[key] = int(number) if number.is_integer() else number
                            continue
                        except ValueError:
                            pass
                    row[key] = text
            rows.append(row)
        return rows, errors

    @staticmethod
    def import_rows(requester, community_id, kind: str, raw_rows: list, commit: bool, ip=None, source: Optional[dict] = None) -> dict:
        if kind not in PlanService._MODELS:
            return {"success": False, "message": "Unknown plan type.", "error_code": "NOT_FOUND"}
        auth = authorize(requester, PLAN_PERMISSION)
        if not auth["success"]:
            return auth
        if not _community_in_scope(requester, community_id):
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        if len(raw_rows) > _PLAN_IMPORT_LIMIT:
            return {"success": False, "message": f"A file can carry at most {_PLAN_IMPORT_LIMIT} rows.", "error_code": "VALIDATION_ERROR"}

        current = PlanService.get_plan(requester, community_id, kind)
        if not current["success"]:
            return current
        plan = current["data"]
        if plan["status"] == PlanStatus.FINAL:
            return {"success": False, "message": "This plan is finalized. Reopen it for editing before importing rows into it.", "error_code": "VALIDATION_ERROR"}

        rows, errors = PlanImportService._coerce(kind, raw_rows)
        if kind == "sustainability":
            existing = {str(r.get("area")): r for r in plan["rows"] or []}
            merged, touched = [dict(r) for r in plan["rows"] or []], set()
            for index, row in enumerate(rows, start=1):
                area = row.get("area")
                if not area:
                    errors.append({"row": index, "error": "Sustainability area is required."})
                    continue
                if area in touched:
                    errors.append({"row": index, "error": f"'{dict(plan_schemas.SUSTAINABILITY_AREAS).get(area, area)}' appears twice in this file."})
                    continue
                touched.add(area)
                target = next((r for r in merged if str(r.get("area")) == area), None)
                if target is None or area not in existing:
                    errors.append({"row": index, "error": "That sustainability area is not on this plan."})
                    continue
                target.update({k: v for k, v in row.items() if k != "area" and v not in ("", [], None)})
            new_rows = merged
            schema_errors = plan_schemas.validate_rows([r for r in merged if str(r.get("area")) in touched], plan_schemas.ROW_SCHEMAS[kind], kind=kind) if not errors else []
            for err in schema_errors:
                errors.append({"row": err["row"] + 1, "error": f"{err['column'] or 'row'}: {err['message']}"})
        else:
            for err in plan_schemas.validate_rows(rows, plan_schemas.ROW_SCHEMAS[kind], kind=kind):
                label = dict(plan_schemas.PLAN_COLUMNS[kind]).get(err["column"], err["column"] or "row")
                errors.append({"row": err["row"] + 1, "error": f"{label}: {err['message']}"})
            new_rows = list(plan["rows"] or []) + rows

        errors.sort(key=lambda e: e["row"])
        valid = len(rows) - len({e["row"] for e in errors})
        report = {"target": kind, "total": len(rows), "valid": valid, "error_count": len(errors), "errors": errors[:200], "committed": False}
        if not commit or errors:
            message = "Validation report (nothing written)." if not commit else "Import blocked by errors (nothing written)."
            return {"success": True, "message": message, "data": report}

        saved = PlanService.save_plan(requester, community_id, kind, {"rows": new_rows}, expected_version=plan["version"], ip=ip)
        if not saved["success"]:
            return saved
        report.update({"committed": True, "created": len(rows)})
        AuditService.record(
            actor=requester,
            verb=AuditVerb.UPDATE,
            entity_type=f"mobilization.{PlanService._MODELS[kind].__name__}",
            entity_id=saved["data"].get("community", ""),
            metadata={"import": kind, "rows": len(rows), **(source or {})},
            ip=ip,
        )
        noun = "areas updated" if kind == "sustainability" else "rows added"
        return {"success": True, "message": f"{len(rows)} {noun}.", "data": report}


# --------------------------------------------------------------------------- #
# Phase 52 — DIP days from a spreadsheet (MOB-13)
# --------------------------------------------------------------------------- #
DIP_DAY_IMPORT_COLUMNS = [
    ("day_date", "Date"),
    ("assigned_to", "Field user (email)"),
    ("settlement_name", "Settlement"),
    ("distance_from_meeting_point", "Distance from meeting point"),
    ("estimated_travel_time", "Estimated travel time"),
    ("transport", "Transport"),
    ("settlement_profile", "Settlement profile"),
    ("scattered_households", "Scattered households (Yes/No)"),
    ("scattered_household_heads", "Scattered household heads (; separated)"),
    ("high_risk", "High risk (Yes/No)"),
    ("start_point", "Start point"),
    ("via_midpoint", "Via / midpoint"),
    ("end_point", "End point"),
    ("important_places", "Important places (; separated)"),
    ("team_meeting_point", "Team meeting point"),
    ("social_event", "Social event"),
    ("households_planned", "Households planned"),
    ("vaccine_doses_required", "Vaccine doses required"),
    ("vials_given", "Vials given"),
    ("safety_boxes", "Safety boxes"),
]
_YES = {"yes", "y", "true", "1"}
_NO = {"no", "n", "false", "0", ""}


class DIPDayImportService:
    """A DIP's day plans from a filled-in template (phase 52).

    Rows are **added** to a draft plan; days already on it — the planner's and the
    field's — are left alone. Each day obeys the planner's rules (`_validate_days`):
    a date, a field user on the plan's project (named by email in the sheet), and no
    one booked twice on one date, counted across the days already on the plan.
    """

    @staticmethod
    def build_template(requester, dip_id) -> dict:
        auth = authorize(requester, DIP_EDIT_PERMISSION)
        if not auth["success"]:
            return auth
        dip = _dip_in_scope(requester, dip_id)
        if not dip:
            return {"success": False, "message": "DIP not found.", "error_code": "NOT_FOUND"}
        from common.xlsx_import import build_workbook

        headers = [label for _, label in DIP_DAY_IMPORT_COLUMNS]
        members = project_members(dip.project_id)
        references = [
            {"title": "field users", "headers": ["email", "name"], "rows": [[m["email"], m["name"]] for m in members], "dropdown_column": "Field user (email)"},
            {"title": "transport", "headers": ["label", "code"], "rows": [[label, code] for code, label in DIPTransport.choices], "dropdown_column": "Transport"},
            {"title": "yes-no", "headers": ["value"], "rows": [["Yes"], ["No"]], "dropdown_column": "Scattered households (Yes/No)"},
            {"title": "yes-no ", "headers": ["value"], "rows": [["Yes"], ["No"]], "dropdown_column": "High risk (Yes/No)"},
        ]
        notes = [
            "One row per day. Date and field user are required; the field user must be assigned to this plan's project.",
            "Dates as YYYY-MM-DD (or an Excel date). A person can have only one day per date, counting days already on the plan.",
            "Rows are added to the plan's existing days. Only a draft plan can take an import.",
        ]
        data = build_workbook(sheet_title="days", columns=headers, references=references, widths={h: 24 for h in headers}, notes=notes)
        content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return {"success": True, "message": "Template.", "data": {"bytes": data, "content_type": content_type, "filename": "dip-days-import.xlsx"}}

    @staticmethod
    def import_rows(requester, dip_id, raw_rows: list, commit: bool, ip=None, source: Optional[dict] = None) -> dict:
        import datetime as _dt

        from common.xlsx_import import int_cell, match_choice

        auth = authorize(requester, DIP_EDIT_PERMISSION)
        if not auth["success"]:
            return auth
        dip = _dip_in_scope(requester, dip_id)
        if not dip:
            return {"success": False, "message": "DIP not found.", "error_code": "NOT_FOUND"}
        if dip.status != DIPStatus.DRAFT:
            return {"success": False, "message": "Only a draft DIP can take an import.", "error_code": "VALIDATION_ERROR"}
        if len(raw_rows) > _PLAN_IMPORT_LIMIT:
            return {"success": False, "message": f"A file can carry at most {_PLAN_IMPORT_LIMIT} days.", "error_code": "VALIDATION_ERROR"}

        by_header = {}
        for key, label in DIP_DAY_IMPORT_COLUMNS:
            by_header[label.casefold()] = key
            by_header[key.casefold()] = key
        members = {m["email"].casefold(): m["id"] for m in project_members(dip.project_id) if m.get("email")}
        transport = dict(DIPTransport.choices)

        errors, days = [], []
        for index, raw in enumerate(raw_rows, start=1):
            cells = {by_header[str(h).strip().casefold()]: (v or "").strip() for h, v in raw.items() if str(h or "").strip().casefold() in by_header}
            day: dict = {}
            text = cells.get("day_date", "")
            try:
                day["day_date"] = _dt.date.fromisoformat(text[:10]).isoformat() if text else ""
            except ValueError:
                errors.append({"row": index, "error": f"Date '{text}' is not a date (use YYYY-MM-DD)."})
                day["day_date"] = ""
            email = cells.get("assigned_to", "")
            day["assigned_to"] = members.get(email.casefold(), "") if email else ""
            if email and not day["assigned_to"]:
                errors.append({"row": index, "error": f"'{email}' is not a field user on this plan's project."})
            for field in _DAY_STR_FIELDS:
                if field == "transport":
                    code, ok = match_choice(cells.get(field, ""), transport)
                    if not ok:
                        errors.append({"row": index, "error": f"Transport '{cells.get(field)}' is not one of the listed values."})
                    day[field] = code or ""
                else:
                    day[field] = cells.get(field, "")
            for field in ("scattered_households", "high_risk"):
                value = cells.get(field, "").casefold()
                if value not in _YES and value not in _NO:
                    errors.append({"row": index, "error": f"{dict(DIP_DAY_IMPORT_COLUMNS)[field]} must be Yes or No."})
                day[field] = value in _YES
            for field in ("scattered_household_heads", "important_places"):
                day[field] = [part.strip() for part in cells.get(field, "").replace("\n", ";").split(";") if part.strip()]
            for field in _DAY_INT_FIELDS:
                number, ok = int_cell(cells.get(field, ""))
                if not ok:
                    errors.append({"row": index, "error": f"{dict(DIP_DAY_IMPORT_COLUMNS)[field]} must be a whole number of 0 or more."})
                day[field] = number or 0
            days.append(day)

        existing = [{"day_date": d.day_date.isoformat() if d.day_date else "", "assigned_to": str(d.owner.id) if d.owner else ""} for d in dip.days.all()]
        offset = len(existing)
        for err in DIPService._validate_days(existing + days, dip):
            if err["row"] < offset:
                continue  # a problem with a day already on the plan is not this file's
            label = dict(DIP_DAY_IMPORT_COLUMNS).get(err["field"], err["field"] or "day")
            message = err["message"]
            if err["field"] == "assigned_to" and not days[err["row"] - offset].get("assigned_to") and any(e["row"] == err["row"] - offset + 1 for e in errors):
                continue  # already reported as an unknown email
            errors.append({"row": err["row"] - offset + 1, "error": f"{label}: {message}"})

        errors.sort(key=lambda e: e["row"])
        valid = len(days) - len({e["row"] for e in errors})
        report = {"target": "dip_days", "total": len(days), "valid": valid, "error_count": len(errors), "errors": errors[:200], "committed": False}
        if not commit or errors:
            message = "Validation report (nothing written)." if not commit else "Import blocked by errors (nothing written)."
            return {"success": True, "message": message, "data": report}

        with transaction.atomic():
            for day in days:
                DIPService._create_day(dip, day, requester)
        report.update({"committed": True, "created": len(days)})
        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type="mobilization.DIPlan", entity_id=dip.id, payload={"imported_days": len(days)}, metadata={**(source or {})}, ip=ip)
        return {"success": True, "message": f"{len(days)} days added.", "data": report}


# --------------------------------------------------------------------------- #
# refdata reference-count: screenings and DIPs pin geo too (deactivate-not-delete)
# --------------------------------------------------------------------------- #
def register_geo_reference_checkers() -> None:
    """Tell refdata which geo rows a screening or a DIP header points at (W-SYS-011).

    Both hold PROTECT FKs, so without this a delete of such a row would pass the
    reference count and then be refused by the database instead.
    """
    from refdata.services import register_reference_checker

    for model_name, field in (("State", "state_id"), ("LGA", "lga_id"), ("Ward", "ward_id"), ("Settlement", "settlement_id")):
        register_reference_checker(model_name, lambda obj, f=field: MobilizerScreening.objects.filter(**{f: obj.id}).count())
    for model_name, field in (("State", "state_id"), ("LGA", "lga_id"), ("Ward", "ward_id")):
        register_reference_checker(model_name, lambda obj, f=field: DIPlan.objects.filter(**{f: obj.id}).count())


# --------------------------------------------------------------------------- #
# CoMM-R indicator framework — approved facts (phase 58)
# --------------------------------------------------------------------------- #
#: MOB-15 rows that record an engagement which actually happened.
ENGAGED_PROGRESS = ("ongoing", "completed")


class MobilizationIndicatorService:
    """What mobilization contributes to the CoMM-R indicator push (phase 58).

    Each fact is `{fact, community_id, date, category, value}` in this module's own
    vocabulary (`IndicatorFact`); `reporting.IndicatorService` maps facts onto the
    framework's indicator codes, buckets the dates into periods and keys them on geo.

    Approved-only, per tool (§7.5): MOB-05/09/10 rows exist only because a submission
    was approved; web plans count only once FINAL. Internal composition helper — the
    caller authorizes and scopes; `community_ids=None` means every community.
    """

    @staticmethod
    def approved_facts(date_from, date_to, community_ids=None) -> list[dict]:
        def scoped(qs):
            return qs if community_ids is None else qs.filter(community_id__in=list(community_ids))

        def in_window(day) -> bool:
            return day is not None and date_from <= day <= date_to

        facts: list[dict] = []

        def add(fact, community_id, day, value=1, category=""):
            if value:
                facts.append({"fact": fact, "community_id": str(community_id), "date": day, "category": category, "value": value})

        # MOB-10 — one item per identified need.
        for p in scoped(NeedPrioritization.objects.filter(created_at__date__gte=date_from, created_at__date__lte=date_to)).only("community_id", "created_at", "items"):
            add(IndicatorFact.NEEDS_IDENTIFIED, p.community_id, timezone.localdate(p.created_at), len(p.items or []))

        # MOB-09 — the community-profile questions, one fact per community answering yes.
        dated = Q(completed_date__gte=date_from, completed_date__lte=date_to) | Q(completed_date__isnull=True, created_at__date__gte=date_from, created_at__date__lte=date_to)
        for a in scoped(NeedsAssessment.objects.filter(dated)).only("community_id", "completed_date", "created_at", "sections"):
            day = a.completed_date or timezone.localdate(a.created_at)
            if not in_window(day):
                continue
            s = a.sections or {}
            if _yes(s.get("hf_available")) and s.get("hf_functional") == "functional":
                add(IndicatorFact.HF_FUNCTIONAL, a.community_id, day)
            if _yes(s.get("health_workers_available")):
                add(IndicatorFact.HEALTH_WORKERS, a.community_id, day)
            if _yes(s.get("safe_water_available")):
                for source in dict.fromkeys(s.get("water_sources") or []):
                    add(IndicatorFact.WATER_SOURCE, a.community_id, day, category=str(source))
            statuses = list(dict.fromkeys(s.get("school_status") or []))
            if _yes(s.get("schools_available")) and "functional" in statuses:
                add(IndicatorFact.SCHOOLS_FUNCTIONAL, a.community_id, day)
            for status in statuses:
                add(IndicatorFact.SCHOOL_STATUS, a.community_id, day, category=str(status))
            if _yes(s.get("teachers_available")):
                add(IndicatorFact.TEACHERS, a.community_id, day)
            if (s.get("vulnerable_households") or 0) > 0:
                add(IndicatorFact.VULNERABLE_HOUSEHOLDS, a.community_id, day)
            # `safety_security` asks whether safety is *adequate*, so its "no" is the issue.
            unsafe = "safety_security" in s and not _yes(s.get("safety_security"))
            if _yes(s.get("child_protection_concerns")) or _yes(s.get("gbv_present")) or unsafe:
                add(IndicatorFact.PROTECTION_ISSUES, a.community_id, day)

        # MOB-05 — stakeholders, by sex.
        rows = scoped(Stakeholder.objects.filter(created_at__date__gte=date_from, created_at__date__lte=date_to)).values("community_id", "created_at", "sex")
        for st in rows:
            add(IndicatorFact.STAKEHOLDER, st["community_id"], timezone.localdate(st["created_at"]), category=st["sex"] or "unknown")

        # MOB-08 — a FINAL action plan. No finalized-at stamp exists; the last write is it.
        for plan in scoped(ActionPlan.objects.filter(status=PlanStatus.FINAL, updated_at__date__gte=date_from, updated_at__date__lte=date_to)).only("community_id", "updated_at"):
            add(IndicatorFact.ACTION_PLAN, plan.community_id, timezone.localdate(plan.updated_at))

        # MOB-15 — engagements, dated by when they took place.
        for plan in scoped(AdvocacyPlan.objects.filter(status=PlanStatus.FINAL)).only("community_id", "rows"):
            for row in plan.rows or []:
                day = _parse_date(row.get("date_of_engagement")) if isinstance(row, dict) else None
                if not in_window(day):
                    continue
                add(IndicatorFact.ADVOCACY_TOUCHPOINT, plan.community_id, day)
                if row.get("progress_status") in ENGAGED_PROGRESS:
                    add(IndicatorFact.STAKEHOLDER_ENGAGED, plan.community_id, day)

        # MOB-17 — one campaign per objective row of a FINAL plan, dated by the plan's start.
        for plan in scoped(CommsPlan.objects.filter(status=PlanStatus.FINAL, activity_start__gte=date_from, activity_start__lte=date_to)).only("community_id", "activity_start", "rows"):
            add(IndicatorFact.AWARENESS_CAMPAIGN, plan.community_id, plan.activity_start, len(plan.rows or []))

        return facts
