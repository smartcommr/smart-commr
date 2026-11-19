"""
Organization service layer — the module's public interface (W-BE-001).

Owns the single Organization row (MOB-03 Government Recognition + compliance
progress) and the versioned ToR (MOB-01). Reads are available to any
authenticated session (mobile gets a read-only profile, W-MOB03-040); profile
writes require `manage_organization`, ToR edits require `manage_tor`.
"""

import logging
from typing import Any, Optional

from django.conf import settings
from django.db import transaction

from audit.services import AuditService, AuditVerb
from identity.enums import Permission
from identity.services import authorize
from media_svc.services import MediaService

from .enums import ComplianceElement, EmploymentType
from .models import Organization, ToRDocument

logger = logging.getLogger(__name__)

TOTAL_ELEMENTS = len(ComplianceElement.values)  # 18

# Seeded on a fresh ToR (MOB-01, W-MOB01 field spec).
STANDARD_RESPONSIBILITIES = [
    "House-to-House Mobilization",
    "Tracking Missed Children",
    "Inter-Personal Communication",
    "Routine Immunization",
    "Community Engagement",
    "Disease Surveillance",
]


def _authenticated(user: Any) -> bool:
    return user is not None and getattr(user, "is_authenticated", False) and getattr(user, "is_active", False)


class CompletionService:
    """Government Recognition compliance % over the 18 elements (W-BE-014)."""

    @staticmethod
    def compute(org: Optional[Organization]) -> dict:
        compliance = org.compliance if org else {}
        elements = []
        supplied = 0
        for element in ComplianceElement:
            entry = compliance.get(element.value, {})
            is_supplied = bool(entry.get("supplied"))
            supplied += int(is_supplied)
            elements.append(
                {
                    "key": element.value,
                    "label": element.label,
                    "supplied": is_supplied,
                    "mov_media_ids": entry.get("mov_media_ids", []),
                }
            )
        return {
            "supplied": supplied,
            "total": TOTAL_ELEMENTS,
            "percent": round(supplied / TOTAL_ELEMENTS * 100) if TOTAL_ELEMENTS else 0,
            "elements": elements,
        }


class OrganizationService:
    @staticmethod
    def _current() -> Optional[Organization]:
        return Organization.objects.first()

    @staticmethod
    def _serialize(org: Optional[Organization]) -> dict:
        logo_url = None
        if org and org.logo_media_id:
            logo_url = MediaService.resolve_download_urls([org.logo_media_id]).get(str(org.logo_media_id))
        return {
            "org_name": org.org_name if org else "",
            "logo_media_id": str(org.logo_media_id) if (org and org.logo_media_id) else None,
            "logo_url": logo_url,
            "profile": org.profile if org else {},
            "compliance": CompletionService.compute(org),
        }

    @staticmethod
    def onboarding_status(requester: Any) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        org = OrganizationService._current()
        required = org is None or not org.org_name
        return {"success": True, "message": "Onboarding status.", "data": {"onboarding_required": required, "org_name": org.org_name if org else ""}}

    @staticmethod
    def get_profile(requester: Any) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        return {"success": True, "message": "Organization profile.", "data": OrganizationService._serialize(OrganizationService._current())}

    @staticmethod
    @transaction.atomic
    def update_profile(requester: Any, data: dict, ip=None) -> dict:
        auth = authorize(requester, Permission.MANAGE_ORGANIZATION)
        if not auth["success"]:
            return auth

        org, _ = Organization.objects.get_or_create(singleton=1, defaults={"created_by": requester if getattr(requester, "pk", None) else None})

        if "org_name" in data:
            name = (data["org_name"] or "").strip()
            if not name:
                return {"success": False, "message": "Organization name cannot be empty.", "error_code": "VALIDATION_ERROR"}
            org.org_name = name

        if "logo_media_id" in data and data["logo_media_id"]:
            size = MediaService.get_size(data["logo_media_id"])
            if size is None:
                return {"success": False, "message": "Logo upload not found or not confirmed.", "error_code": "VALIDATION_ERROR"}
            if size > settings.MEDIA_LOGO_MAX_BYTES:
                return {"success": False, "message": f"Logo must be ≤ {settings.MEDIA_LOGO_MAX_BYTES // (1024 * 1024)} MB.", "error_code": "VALIDATION_ERROR"}
            org.logo_media_id = data["logo_media_id"]
            org.compliance[ComplianceElement.ORG_LOGO.value] = {"supplied": True, "mov_media_ids": [str(data["logo_media_id"])]}

        valid_keys = set(ComplianceElement.values)
        for key, payload in (data.get("elements") or {}).items():
            if key not in valid_keys:
                return {"success": False, "message": f"Unknown compliance element '{key}'.", "error_code": "VALIDATION_ERROR"}
            content = payload.get("content")
            mov_ids = [str(m) for m in (payload.get("mov_media_ids") or [])]
            supplied = payload.get("supplied")
            if supplied is None:
                supplied = bool(content) or bool(mov_ids)
            org.profile[key] = content
            org.compliance[key] = {"supplied": bool(supplied), "mov_media_ids": mov_ids}

        org.save()
        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type="organization.Organization", entity_id=org.id, payload={k: v for k, v in data.items() if k != "logo_media_id"}, ip=ip)
        return {"success": True, "message": "Organization profile updated.", "data": OrganizationService._serialize(org)}


class ToRService:
    @staticmethod
    def _serialize(tor: Optional[ToRDocument]) -> dict:
        if tor is None:
            # Shell pre-seeded with the 6 standard responsibilities so the edit form starts populated.
            return {
                "id": None,
                "version": 0,
                "is_active": False,
                "position_title": "Community Mobilizer",
                "location_state": None,
                "location_lga": None,
                "employment_type": EmploymentType.FULL_TIME,
                "reports_to": "",
                "job_summary": "",
                "key_responsibilities": list(STANDARD_RESPONSIBILITIES),
                "qualifications": [],
                "skill_requirements": "",
            }
        return {
            "id": str(tor.id),
            "version": tor.version,
            "is_active": tor.is_active,
            "position_title": tor.position_title,
            "location_state": str(tor.location_state_id) if tor.location_state_id else None,
            "location_lga": str(tor.location_lga_id) if tor.location_lga_id else None,
            "employment_type": tor.employment_type,
            "reports_to": tor.reports_to,
            "job_summary": tor.job_summary,
            "key_responsibilities": tor.key_responsibilities,
            "qualifications": tor.qualifications,
            "skill_requirements": tor.skill_requirements,
        }

    @staticmethod
    def get_active(requester: Any) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        org = Organization.objects.first()
        tor = ToRDocument.objects.filter(organization=org, is_active=True).first() if org else None
        return {"success": True, "message": "ToR retrieved.", "data": ToRService._serialize(tor)}

    @staticmethod
    def list_versions(requester: Any) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        org = Organization.objects.first()
        versions = ToRDocument.objects.filter(organization=org) if org else ToRDocument.objects.none()
        return {"success": True, "message": "ToR versions.", "data": [ToRService._serialize(t) for t in versions]}

    @staticmethod
    @transaction.atomic
    def update(requester: Any, data: dict, ip=None) -> dict:
        auth = authorize(requester, Permission.MANAGE_TOR)
        if not auth["success"]:
            return auth
        org = Organization.objects.first()
        if org is None or not org.org_name:
            return {"success": False, "message": "Save the organization name before editing the ToR.", "error_code": "VALIDATION_ERROR"}

        current = ToRDocument.objects.filter(organization=org, is_active=True).first()
        base = ToRService._serialize(current)  # shell (with seeded responsibilities) if none yet
        merged = {**base, **{k: v for k, v in data.items() if v is not None}}

        if current:
            current.is_active = False
            current.save(update_fields=["is_active", "updated_at"])
            next_version = current.version + 1
        else:
            next_version = 1

        tor = ToRDocument.objects.create(
            organization=org,
            version=next_version,
            is_active=True,
            position_title=merged.get("position_title") or "Community Mobilizer",
            location_state_id=merged.get("location_state"),
            location_lga_id=merged.get("location_lga"),
            employment_type=merged.get("employment_type") or EmploymentType.FULL_TIME,
            reports_to=merged.get("reports_to") or "",
            job_summary=merged.get("job_summary") or "",
            key_responsibilities=merged.get("key_responsibilities") or list(STANDARD_RESPONSIBILITIES),
            qualifications=merged.get("qualifications") or [],
            skill_requirements=merged.get("skill_requirements") or "",
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type="organization.ToRDocument", entity_id=tor.id, payload=data, ip=ip, metadata={"version": next_version})
        return {"success": True, "message": f"ToR saved (version {next_version}).", "data": ToRService._serialize(tor)}


def register_geo_reference_checkers() -> None:
    """Tell refdata that a ToR's location pins a state and an LGA (W-SYS-011)."""
    from refdata.services import register_reference_checker

    register_reference_checker("State", lambda state: ToRDocument.objects.filter(location_state_id=state.id).count())
    register_reference_checker("LGA", lambda lga: ToRDocument.objects.filter(location_lga_id=lga.id).count())
