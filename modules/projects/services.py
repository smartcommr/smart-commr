"""
Projects service layer — the module's public interface (W-BE-001).

Project CRUD is gated by `manage_projects`; Community create/edit by
`edit_community_mapping` (MOB-04). Community lists are geo-scoped via
identity.scope_queryset. The MOB-04 duplicate guard **blocks** (phase 52): a
community is one state + LGA + ward + normalized name per project. Community.export_rows feeds the reporting ExportService.
"""

import logging
from typing import Any, Optional
from uuid import UUID

from django.db import IntegrityError, transaction
from django.utils import timezone

from audit.services import AuditService, AuditVerb
from common import events
from common.db import assert_constraints
from identity.enums import Permission
from identity.services import add_project_assignment, authorize, can_see_project, project_forbidden, scope_queryset, scope_to_projects

from .enums import CommunityFact, ProjectStatus
from .models import Community, CommunityInfluencer, CommunityOrgVolunteer, Project, ProjectState

logger = logging.getLogger(__name__)

# MOB-04 v1's road_accessibility vocabulary, folded into v2's yes/no.
#
# `Community.profile` is a projection, not the capture: the authoritative answer
# stays in `Submission.payload`, bound to the document version it was validated
# against (P-QA-5), and is never rewritten. But a projection that speaks two
# vocabularies at once cannot be filtered or counted, which is the whole reason
# the field stopped being free text — so everything reaching it is normalized
# here, whichever version the handset captured under. A v1 submission can still
# arrive long after v2 ships: it may have been sitting in a device's outbox, and
# approval materializes whatever it holds.
#
# The fold is lossy and the losses are deliberate. `dry_season_only` is a road
# that exists and is sometimes usable, so it reads yes; a footpath is not a road
# and a waterway is not a road, so both read no. Anything unrecognised — a
# free-text answer from before 2026-08-11, or a missing one — stays blank rather
# than being guessed, because "" says "not known" where "no" would be a claim.
ROAD_ACCESS_V1_TO_V2 = {
    "all_season": "yes",
    "dry_season_only": "yes",
    "footpath_only": "no",
    "waterway": "no",
    "no_access": "no",
}


def normalize_road_accessibility(value: Any) -> str:
    """A road_accessibility answer from any published MOB-04 version, as yes/no/""."""
    if value in ("yes", "no"):
        return value
    return ROAD_ACCESS_V1_TO_V2.get(value, "")


def normalize_transport_means(value: Any) -> list:
    """transport_means as a list, whatever shape the version stored.

    A pre-2026-08-11 answer is one string of prose ("Motorbike, vehicle, boat"),
    which becomes a single item rather than being split or dropped: it is plainly
    not an option code, and a reader that sees it can say so. Splitting it would
    manufacture codes nobody chose.
    """
    if isinstance(value, list):
        return [item for item in value if item]
    return [value] if value else []


def normalize_community_profile(profile: Any) -> dict:
    """The MOB-04 `profile` blob with its two coded keys in one vocabulary.

    Applied on every write — mobile materialization and both web CRUD paths —
    so the column never depends on which door the data came through.
    """
    if not isinstance(profile, dict):
        return {}
    out = dict(profile)
    if "road_accessibility" in out:
        out["road_accessibility"] = normalize_road_accessibility(out["road_accessibility"])
    if "transport_means" in out:
        out["transport_means"] = normalize_transport_means(out["transport_means"])
    return out


def _authenticated(user: Any) -> bool:
    return user is not None and getattr(user, "is_authenticated", False) and getattr(user, "is_active", False)


# --------------------------------------------------------------------------- #
# Projects
# --------------------------------------------------------------------------- #
def _yes(value: Any) -> bool:
    """A `yes_no` answer arrives as the option code, or a bool from a strict client."""
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("yes", "true", "y")


def normalize_settlement_name(name) -> str:
    """A settlement name as the duplicate guard compares it: trimmed, case-folded,
    inner whitespace collapsed (phase 52)."""
    return " ".join(str(name or "").split()).casefold()


_PROJECT_SEARCH_FIELDS = ["name", "programme_type"]


class ProjectService:
    @staticmethod
    def _serialize(project: Project, *, detail: bool = False) -> dict:
        data = {
            "id": str(project.id),
            "name": project.name,
            "programme_type": project.programme_type,
            "start_date": project.start_date.isoformat() if project.start_date else None,
            "end_date": project.end_date.isoformat() if project.end_date else None,
            "status": project.status,
            "community_count": project.communities.count(),
            "state_count": project.project_states.count(),
        }
        if detail:
            # The full list only on the detail read: this dict is embedded whole
            # into the mobilization dashboard payload by `reporting.services`, and
            # 37 states per project on every list row is weight nothing there reads.
            data["states"] = [{"id": str(s.id), "code": s.code, "name": s.name_en} for s in project.states.order_by("name_en")]
        return data

    @staticmethod
    def names_by_ids(ids) -> dict:
        """`{project id: name}`, unscoped and ungated — for labelling records the caller
        has already authorized and scoped (the indicator snapshot's campaign facts)."""
        wanted = list(dict.fromkeys(str(i) for i in (ids or []) if i))
        if not wanted:
            return {}
        return {str(p["id"]): p["name"] for p in Project.objects.filter(id__in=wanted).values("id", "name")}

    @staticmethod
    def state_ids(project_id) -> set:
        """The states this project covers (W-SYS-023) — the one helper scope checks call."""
        return set(ProjectState.objects.filter(project_id=project_id).values_list("state_id", flat=True))

    @staticmethod
    def list_projects(requester, filters: Optional[dict] = None) -> dict:
        """Every project, narrowed by `filters` (phase 52): `search` over name and
        programme type, `status`, `state` (projects covering it)."""
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        from common.search import search_q

        filters = filters or {}
        qs = scope_to_projects(requester, Project.objects.all(), "id")
        if filters.get("search"):
            qs = qs.filter(search_q(filters["search"], _PROJECT_SEARCH_FIELDS))
        if filters.get("status"):
            qs = qs.filter(status=filters["status"])
        if filters.get("state"):
            qs = qs.filter(project_states__state_id=filters["state"]).distinct()
        return {"success": True, "message": "Projects retrieved.", "data": [ProjectService._serialize(p) for p in qs]}

    @staticmethod
    def get_project(requester, project_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        project = Project.objects.filter(id=project_id).first()
        if not project:
            return {"success": False, "message": "Project not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, project.id):
            return project_forbidden()
        return {"success": True, "message": "Project retrieved.", "data": ProjectService._serialize(project, detail=True)}

    @staticmethod
    def _resolve_states(state_ids) -> tuple[list, Optional[dict]]:
        """Resolve requested state ids, refusing unknown ones. → (ids, error).

        Goes through `refdata.services`, never `refdata.models` — that import is
        forbidden (W-BE-001), which is also why the id is carried on rather than
        a model instance.
        """
        from refdata.services import states_by_ids

        wanted = [UUID(str(s)) for s in dict.fromkeys(state_ids or [])]
        if not wanted:
            return [], {"success": False, "message": "Choose at least one state for this project to cover.", "error_code": "VALIDATION_ERROR"}
        found = states_by_ids(wanted)
        if len(found) != len(wanted):
            return [], {"success": False, "message": "One or more states do not exist.", "error_code": "VALIDATION_ERROR"}
        return [UUID(s["id"]) for s in found], None

    @staticmethod
    @transaction.atomic
    def create_project(requester, data, ip=None) -> dict:
        auth = authorize(requester, Permission.MANAGE_PROJECTS)
        if not auth["success"]:
            return auth
        state_ids, error = ProjectService._resolve_states(data.get("state_ids"))
        if error:
            return error
        creator = requester if getattr(requester, "pk", None) else None
        project = Project.objects.create(
            name=data["name"],
            programme_type=data.get("programme_type", ""),
            start_date=data.get("start_date"),
            end_date=data.get("end_date"),
            status=data.get("status", ProjectStatus.ACTIVE),
            created_by=creator,
        )
        for state_id in state_ids:
            ProjectState.objects.create(project=project, state_id=state_id, created_by=creator)
        # Whoever creates a project is assigned to it — otherwise a manager who is
        # not a super admin would create a project they then cannot see (phase 53).
        if creator is not None:
            add_project_assignment(creator, project.id)
        AuditService.record(actor=requester, verb=AuditVerb.CREATE, entity_type="projects.Project", entity_id=project.id, payload=data, ip=ip)
        return {"success": True, "message": "Project created.", "http_status": 201, "data": ProjectService._serialize(project, detail=True)}

    @staticmethod
    @transaction.atomic
    def update_project(requester, project_id, data, ip=None) -> dict:
        auth = authorize(requester, Permission.MANAGE_PROJECTS)
        if not auth["success"]:
            return auth
        project = Project.objects.filter(id=project_id).first()
        if not project:
            return {"success": False, "message": "Project not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, project.id):
            return project_forbidden()
        for field in ("name", "programme_type", "start_date", "end_date", "status"):
            if field in data:
                setattr(project, field, data[field])
        project.save()

        stranded = 0
        if "state_ids" in data:
            keep, error = ProjectService._resolve_states(data["state_ids"])
            if error:
                return error
            # Narrowing is allowed even when communities already sit outside the new
            # set: those communities are real, approved work, and refusing the edit
            # would leave an administrator unable to correct a project's footprint
            # without first unpicking its data. The count comes back so the caller
            # can say so, and the audit event records it.
            stranded = project.communities.exclude(state_id__in=keep).count()
            creator = requester if getattr(requester, "pk", None) else None
            ProjectState.objects.filter(project=project).exclude(state_id__in=keep).delete()
            existing = ProjectService.state_ids(project.id)
            for state_id in keep:
                if state_id not in existing:
                    ProjectState.objects.create(project=project, state_id=state_id, created_by=creator)

        AuditService.record(
            actor=requester,
            verb=AuditVerb.UPDATE,
            entity_type="projects.Project",
            entity_id=project.id,
            payload=data,
            metadata={"communities_outside_scope": stranded} if stranded else None,
            ip=ip,
        )
        result = ProjectService._serialize(project, detail=True)
        result["communities_outside_scope"] = stranded
        return {"success": True, "message": "Project updated.", "data": result}

    @staticmethod
    def delete_project(requester, project_id, ip=None) -> dict:
        auth = authorize(requester, Permission.MANAGE_PROJECTS)
        if not auth["success"]:
            return auth
        project = Project.objects.filter(id=project_id).first()
        if not project:
            return {"success": False, "message": "Project not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, project.id):
            return project_forbidden()
        if project.communities.exists():
            return {"success": False, "message": "Project has mapped communities; it cannot be deleted.", "error_code": "VALIDATION_ERROR"}
        pid = project.id
        project.delete()
        AuditService.record(actor=requester, verb=AuditVerb.DELETE, entity_type="projects.Project", entity_id=pid, ip=ip)
        return {"success": True, "message": "Project deleted.", "data": None}


# --------------------------------------------------------------------------- #
# Communities (MOB-04)
# --------------------------------------------------------------------------- #
#: Ceiling on a paged community read (`list_communities(limit=…)`).
COMMUNITY_PAGE_MAX = 1000


def _page_limit(raw) -> int:
    """A positive page size capped at `COMMUNITY_PAGE_MAX`, or 0 for "not paged"."""
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return 0
    return min(n, COMMUNITY_PAGE_MAX) if n > 0 else 0


class CommunityService:
    CHILD_FIELDS = ("influencers", "organizations")
    EXPORT_HEADERS = ["settlement_name", "state", "lga", "ward", "estimated_population", "accessibility_status", "security_situation", "volunteer_count"]

    @staticmethod
    def _serialize(community: Community, *, detail: bool = False) -> dict:
        data = {
            "id": str(community.id),
            "project": str(community.project_id),
            "state": str(community.state_id),
            "lga": str(community.lga_id),
            "ward": str(community.ward_id),
            "settlement": str(community.settlement_id) if community.settlement_id else None,
            "settlement_name": community.settlement_name,
            "estimated_population": community.estimated_population,
            "accessibility_status": community.accessibility_status,
            "security_situation": community.security_situation,
            "geo_latitude": community.geo_latitude,
            "geo_longitude": community.geo_longitude,
            "geo_accuracy_m": community.geo_accuracy_m,
            "volunteer_count": community.volunteer_count,
            # The **server id** of the MOB-04 submission this community was
            # materialized from, or null for a community created on the web.
            #
            # Without it a device cannot recognise a community it mapped itself.
            # Its own row is keyed on the capture's client_uuid, while
            # `Community.id` is minted here at approval, so those two identifiers
            # never meet: the device inserts a second row and the settlement is
            # listed twice, once "Waiting" and once "Sent". Same shape as D4 — a
            # link only makeable with an identifier one side never sees.
            #
            # It closes that in **two hops**, and this comment claimed one until
            # 2026-08-21: the device maps its capture's client_uuid to the
            # submission's server id through the batch response's `id_map` — which
            # is cumulative across every batch it has ever sent — and then matches
            # this field. Spelled out in sync contract §7.9, which is also where
            # the deferred-anchor case that made anyone look at this lives.
            "source_submission_id": str(community.source_submission_id) if community.source_submission_id else None,
            "created_at": community.created_at.isoformat(),
        }
        if detail:
            # Geo names, detail-only. The list payload carries the ids alone (a name
            # per row is a join per row); the hub and the profile document both need
            # to say *where* the community is, and a ward id says nothing to a reader.
            data["state_name"] = community.state.name_en
            data["lga_name"] = community.lga.name_en
            data["ward_name"] = community.ward.name_en
            data["profile"] = community.profile
            data["influencers"] = [
                {"id": str(i.id), "name": i.name, "title_role": i.title_role, "contact": i.contact, "influence_level": i.influence_level}
                for i in community.influencers.all()
            ]
            data["organizations"] = [{"id": str(o.id), "org_name": o.org_name, "org_type": o.org_type, "active": o.active} for o in community.organizations.all()]
        return data

    @staticmethod
    def list_communities(requester, project_id=None, filters: Optional[dict] = None) -> dict:
        """A project's communities in the caller's scope, narrowed by `filters`
        (phase 52): `search` over the name, `state` / `lga` / `ward`."""
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        from common.search import search_q

        filters = filters or {}
        qs = Community.objects.all()
        if project_id:
            qs = qs.filter(project_id=project_id)
        if filters.get("search"):
            qs = qs.filter(search_q(filters["search"], ["settlement_name"]))
        for key in ("state", "lga", "ward"):
            if filters.get(key):
                qs = qs.filter(**{f"{key}_id": filters[key]})
        qs = scope_queryset(requester, scope_to_projects(requester, qs), state_field="state_id", lga_field="lga_id", ward_field="ward_id")
        # Optional keyset paging for the handset (contract §7.19): `limit` rows with
        # `id > after`, in id order (UUIDv7, so creation order). The response stays a
        # bare list either way — the web reads it unpaged, and a handset knows it has
        # reached the end when a page comes back shorter than `limit`. Without this
        # a project with thousands of imported communities (phase 52) was one
        # unbounded response on every sync.
        limit = _page_limit(filters.get("limit"))
        if limit:
            qs = qs.order_by("id")
            if filters.get("after"):
                try:
                    qs = qs.filter(id__gt=UUID(str(filters["after"])))
                except ValueError:
                    return {"success": False, "message": "`after` is not a community id.", "error_code": "VALIDATION_ERROR"}
            qs = qs[:limit]
        return {"success": True, "message": "Communities retrieved.", "data": [CommunityService._serialize(c) for c in qs]}

    @staticmethod
    def in_scope(requester, community_id) -> bool:
        """Is this community inside the caller's geo scope and one of their visible
        projects? (W-SYS-002, phase 53)

        Deliberately separate from `get_community`, which resolves by id and does
        **not** scope — a distinction that is easy to miss, and was missed: a
        caller reading `get_community(...) is not None` as "in scope" gets an
        existence check wearing a scope check's clothes. This one asks the
        question its name asks, over the same `scope_queryset` that
        `list_communities` uses, and without serializing a row to answer a
        boolean.
        """
        if not _authenticated(requester) or not community_id:
            return False
        qs = scope_to_projects(requester, Community.objects.filter(id=community_id))
        return scope_queryset(requester, qs, state_field="state_id", lga_field="lga_id", ward_field="ward_id").exists()

    @staticmethod
    def in_scope_ids(requester, community_ids) -> set:
        """The subset of these community ids inside the caller's scope — `in_scope`
        for a list, in one query (phase 50: the attendance-sheet list)."""
        ids = [str(c) for c in (community_ids or []) if c]
        if not ids or not _authenticated(requester):
            return set()
        qs = scope_queryset(requester, scope_to_projects(requester, Community.objects.filter(id__in=ids)), state_field="state_id", lga_field="lga_id", ward_field="ward_id")
        return {str(c) for c in qs.values_list("id", flat=True)}

    @staticmethod
    def get_community(requester, community_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        community = Community.objects.filter(id=community_id).select_related("state", "lga", "ward").prefetch_related("influencers", "organizations").first()
        if not community:
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, community.project_id):
            return project_forbidden("You do not have permission to view this community.")
        return {"success": True, "message": "Community retrieved.", "data": CommunityService._serialize(community, detail=True)}

    @staticmethod
    def find_duplicate(project_id, state_id, lga_id, ward_id, settlement_name, exclude_id=None) -> Optional[Community]:
        """The community this one would duplicate, or None (phase 52).

        A community is one place in one project: the same state, LGA, ward and name.
        The name is compared normalized — case, surrounding space and runs of inner
        space ignored — because "Unguwar  Rimi" and "unguwar rimi" typed by two people
        are the same village, and the guard exists precisely for that. A ward implies its
        LGA and state, but all three are matched so a bad geo id cannot slip a
        duplicate past it.

        Since phase 52 this **blocks**, with no `force` override: the soft warning let
        the same village be mapped twice, and two Community rows split its plans,
        trackers and reports between them with nothing to reconcile them. The same
        place in a *different* project is not a duplicate.
        """
        wanted = normalize_settlement_name(settlement_name)
        if not wanted or not project_id or not ward_id:
            return None
        qs = Community.objects.filter(project_id=project_id, ward_id=ward_id)
        if state_id:
            qs = qs.filter(state_id=state_id)
        if lga_id:
            qs = qs.filter(lga_id=lga_id)
        if exclude_id:
            qs = qs.exclude(id=exclude_id)
        for community in qs.only("id", "settlement_name"):
            if normalize_settlement_name(community.settlement_name) == wanted:
                return community
        return None

    @staticmethod
    def duplicate_refusal(project_id, state_id, lga_id, ward_id, settlement_name, exclude_id=None) -> Optional[dict]:
        """The `DUPLICATE` refusal every write door returns, or None."""
        existing = CommunityService.find_duplicate(project_id, state_id, lga_id, ward_id, settlement_name, exclude_id=exclude_id)
        if not existing:
            return None
        return {
            "success": False,
            "message": f"'{existing.settlement_name}' is already mapped in this ward for this project. A community can be mapped only once.",
            "error_code": "DUPLICATE",
            "data": {"duplicate": True, "existing": str(existing.id)},
        }

    @staticmethod
    def exists(community_id) -> bool:
        """Is this a real Community id? (W-SYS-026)

        Part of the module's public interface because `workflow` has to ask it
        while deciding whether a device's community reference is resolvable, and
        `projects.models` is private to every other module (W-BE-001).
        """
        if not community_id:
            return False
        return Community.objects.filter(id=community_id).exists()

    @staticmethod
    def names_by_ids(ids) -> dict:
        """Resolve Community ids to their settlement names, unscoped and ungated.

        `forms_engine.display` needs this to name the `community` a submission's
        `reference` field points at. Same reasoning as `exists`: the models are
        private to every other module, so the read has to be offered here. And
        same reasoning as `refdata.names_by_ids` for the missing scope check —
        the caller has already been authorized and scope-filtered on the record
        that carries the reference.
        """
        wanted = list(dict.fromkeys(str(i) for i in (ids or []) if i))
        if not wanted:
            return {}
        return {str(c.id): c.settlement_name for c in Community.objects.filter(id__in=wanted).only("id", "settlement_name")}

    @staticmethod
    def geo_codes(ids) -> dict:
        """`{community_id: {project_id, project_name, lga_code, state_code}}` — what the
        CoMM-R indicator push keys a value on (phase 58).

        Codes, not names: the DHIS2 middleware crosswalks our geo codes to org-unit
        UIDs (I-ADR-008). Unscoped and ungated like `names_by_ids` — the caller has
        already authorized and scope-filtered the records that carry these ids.
        """
        wanted = list(dict.fromkeys(str(i) for i in (ids or []) if i))
        if not wanted:
            return {}
        qs = Community.objects.filter(id__in=wanted).values(
            "id", "project_id", "project__name", "lga__code", "state__code", "ward__code", "settlement__code", "settlement_name"
        )
        return {
            str(c["id"]): {
                "project_id": str(c["project_id"]),
                "project_name": c["project__name"],
                "lga_code": c["lga__code"],
                "state_code": c["state__code"],
                # Phase 61: indicators are published per settlement.
                "ward_code": c["ward__code"] or "",
                "settlement_code": c["settlement__code"] or "",
                "settlement_name": c["settlement_name"] or "",
            }
            for c in qs
        }

    @staticmethod
    def settlement_places(requester) -> list[dict]:
        """The settlements the caller's communities sit in, as codes — the settlement
        half of the indicator metadata (phase 61), cut to the caller's scope like the
        values themselves. One entry per (ward, settlement), however many projects
        work there: a project is the attribute dimension, not a place."""
        ids = CommunityService.visible_ids(requester)
        if not ids:
            return []
        qs = Community.objects.filter(id__in=list(ids)).values("state__code", "lga__code", "ward__code", "settlement__code", "settlement_name")
        return [
            {
                "state_code": c["state__code"],
                "lga_code": c["lga__code"],
                "ward_code": c["ward__code"] or "",
                "settlement_code": c["settlement__code"] or "",
                "settlement_name": c["settlement_name"] or "",
            }
            for c in qs
        ]

    @staticmethod
    def visible_ids(requester) -> set:
        """Every community id inside the caller's geo scope and visible projects —
        the scope a pull of the indicator snapshot is cut to (W-SYS-002)."""
        if not _authenticated(requester):
            return set()
        qs = scope_queryset(requester, scope_to_projects(requester, Community.objects.all()), state_field="state_id", lga_field="lga_id", ward_field="ward_id")
        return {str(c) for c in qs.values_list("id", flat=True)}

    @staticmethod
    def approved_indicator_facts(date_from, date_to, community_ids=None) -> list[dict]:
        """Per-community facts for the CoMM-R indicator framework (phase 58).

        A Community row is official by construction: a mobile MOB-04 becomes one
        only on approval, and a web-mapped one is staff-authored (§7.5). Dated by
        when it was mapped. Health facilities are the MOB-04 `structures[]` rows of
        type `health_facilities`, one row per facility, `functional` a yes/no.

        Internal composition helper: `reporting.IndicatorService` authorizes and
        scopes; `community_ids=None` means every community (the scheduled push).
        """
        qs = Community.objects.filter(created_at__date__gte=date_from, created_at__date__lte=date_to)
        if community_ids is not None:
            qs = qs.filter(id__in=list(community_ids))
        facts: list[dict] = []
        for c in qs.only("id", "created_at", "estimated_population", "volunteer_count", "profile"):
            base = {"community_id": str(c.id), "date": timezone.localdate(c.created_at), "category": ""}
            facts.append({**base, "fact": CommunityFact.MAPPED, "value": 1})
            if c.estimated_population:
                facts.append({**base, "fact": CommunityFact.POPULATION, "value": c.estimated_population})
            if c.volunteer_count:
                facts.append({**base, "fact": CommunityFact.VOLUNTEERS, "value": c.volunteer_count})
            facilities = [s for s in (c.profile or {}).get("structures") or [] if isinstance(s, dict) and s.get("structure_type") == "health_facilities"]
            if facilities:
                facts.append({**base, "fact": CommunityFact.HF_EXISTING, "value": len(facilities)})
                functional = sum(1 for s in facilities if _yes(s.get("functional")))
                if functional:
                    facts.append({**base, "fact": CommunityFact.HF_FUNCTIONAL, "value": functional})
        return facts

    @staticmethod
    def id_for_source_submission(submission_id) -> Optional[str]:
        """The Community materialized from this submission, if approval has run.

        The other half of what `workflow.resolve_deferred_community` needs: it
        holds a mob04's id and wants the community that capture became, without
        reaching into this module's tables to find it.
        """
        if not submission_id:
            return None
        community = Community.objects.filter(source_submission_id=submission_id).first()
        return str(community.id) if community else None

    @staticmethod
    def state_out_of_scope(project_id, state_id) -> Optional[dict]:
        """Refuse a community whose state the project does not cover (W-SYS-023).

        Like the duplicate guard above, this one **blocks** with no escape: a
        community outside the programme's declared footprint is simply not this
        project's community. The refusal names the states that would be accepted,
        because "wrong state" without the list is a dead end for whoever is typing.
        """
        if not state_id:
            return None
        covered = ProjectService.state_ids(project_id)
        if UUID(str(state_id)) in covered:
            return None
        # No declared coverage fails **closed**. Every route that can reach here in
        # production guarantees at least one state — creation validates it, and the
        # 0007 migration gave every legacy project a set — so an empty one means
        # something built a project by a path that skipped the rule. Reading that
        # as "covers everywhere" would turn the one case that should be loudest
        # into the one case with no constraint at all.
        if not covered:
            return {
                "success": False,
                "message": "This project has no states assigned. Set the states it covers before mapping communities into it.",
                "error_code": "VALIDATION_ERROR",
            }
        from refdata.services import states_by_ids

        names = ", ".join(s["name"] for s in states_by_ids(covered))
        return {
            "success": False,
            "message": f"This project covers {names}. A community outside those states cannot be mapped into it.",
            "error_code": "VALIDATION_ERROR",
        }

    @staticmethod
    @transaction.atomic
    def create_community(requester, project_id, data, ip=None) -> dict:
        auth = authorize(requester, Permission.EDIT_COMMUNITY_MAPPING)
        if not auth["success"]:
            return auth
        project = Project.objects.filter(id=project_id).first()
        if not project:
            return {"success": False, "message": "Project not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, project.id):
            return project_forbidden()

        out_of_scope = CommunityService.state_out_of_scope(project_id, data.get("state"))
        if out_of_scope:
            return out_of_scope

        # MOB-04 duplicate guard — blocks since phase 52 (`find_duplicate`).
        duplicate = CommunityService.duplicate_refusal(project_id, data.get("state"), data.get("lga"), data.get("ward"), data.get("settlement_name"))
        if duplicate:
            return duplicate

        try:
            community = Community(
                project=project,
                state_id=data["state"],
                lga_id=data["lga"],
                ward_id=data["ward"],
                settlement_id=data.get("settlement"),
                settlement_name=data["settlement_name"],
                estimated_population=data.get("estimated_population"),
                accessibility_status=data.get("accessibility_status", ""),
                security_situation=data.get("security_situation", ""),
                geo_latitude=data.get("geo_latitude"),
                geo_longitude=data.get("geo_longitude"),
                geo_accuracy_m=data.get("geo_accuracy_m"),
                volunteer_count=data.get("volunteer_count", 0),
                profile=normalize_community_profile(data.get("profile")),
                created_by=requester if getattr(requester, "pk", None) else None,
            )
            # Savepoint + explicit check: Django's FKs are deferred, so without this
            # a bad geo id raises at COMMIT rather than here (common/db.py).
            with transaction.atomic():
                community.save()
                assert_constraints()
            CommunityService._replace_children(community, data, requester)
        except IntegrityError:
            # Two writers racing to map the same place: the constraint caught what the
            # check above could not see yet (phase 52). Say so, rather than blame the geo.
            raced = CommunityService.duplicate_refusal(project_id, data.get("state"), data.get("lga"), data.get("ward"), data.get("settlement_name"))
            if raced:
                return raced
            return {"success": False, "message": "Invalid geo reference (state/LGA/ward/settlement).", "error_code": "VALIDATION_ERROR"}

        payload = {k: v for k, v in data.items() if k not in CommunityService.CHILD_FIELDS}
        AuditService.record(actor=requester, verb=AuditVerb.CREATE, entity_type="projects.Community", entity_id=community.id, payload=payload, ip=ip)
        return {"success": True, "message": "Community mapped.", "http_status": 201, "data": CommunityService._serialize(community, detail=True)}

    @staticmethod
    @transaction.atomic
    def update_community(requester, community_id, data, ip=None) -> dict:
        auth = authorize(requester, Permission.EDIT_COMMUNITY_MAPPING)
        if not auth["success"]:
            return auth
        community = Community.objects.filter(id=community_id).first()
        if not community:
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, community.project_id):
            return project_forbidden("You do not have permission to view this community.")

        # Only when the edit moves the community — an untouched state is left alone,
        # so a project narrowed under an existing community stays editable.
        if "state" in data:
            out_of_scope = CommunityService.state_out_of_scope(community.project_id, data["state"])
            if out_of_scope:
                return out_of_scope

        duplicate = CommunityService.duplicate_refusal(
            community.project_id,
            data.get("state", community.state_id),
            data.get("lga", community.lga_id),
            data.get("ward", community.ward_id),
            data.get("settlement_name", community.settlement_name),
            exclude_id=community.id,
        )
        if duplicate:
            return duplicate

        fk_map = {"state": "state_id", "lga": "lga_id", "ward": "ward_id", "settlement": "settlement_id"}
        scalar = (
            "state", "lga", "ward", "settlement", "settlement_name", "estimated_population",
            "accessibility_status", "security_situation", "geo_latitude", "geo_longitude",
            "geo_accuracy_m", "volunteer_count", "profile",
        )
        try:
            with transaction.atomic():
                for field in scalar:
                    if field in data:
                        value = normalize_community_profile(data[field]) if field == "profile" else data[field]
                        setattr(community, fk_map.get(field, field), value)
                community.save()
                assert_constraints()
            if any(c in data for c in CommunityService.CHILD_FIELDS):
                community.influencers.all().delete()
                community.organizations.all().delete()
                CommunityService._replace_children(community, data, requester)
        except IntegrityError:
            return {"success": False, "message": "Invalid geo reference.", "error_code": "VALIDATION_ERROR"}

        community.refresh_from_db()  # drop FK caches invalidated by the reassignment
        payload = {k: v for k, v in data.items() if k not in CommunityService.CHILD_FIELDS}
        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type="projects.Community", entity_id=community.id, payload=payload, ip=ip)
        return {"success": True, "message": "Community updated.", "data": CommunityService._serialize(community, detail=True)}

    @staticmethod
    def _replace_children(community, data, requester):
        creator = requester if getattr(requester, "pk", None) else None
        for row in data.get("influencers", []) or []:
            CommunityInfluencer.objects.create(
                community=community,
                name=row.get("name", ""),
                title_role=row.get("title_role", ""),
                contact=row.get("contact", ""),
                influence_level=row.get("influence_level", ""),
                created_by=creator,
            )
        for row in data.get("organizations", []) or []:
            CommunityOrgVolunteer.objects.create(
                community=community,
                org_name=row.get("org_name", ""),
                org_type=row.get("org_type", ""),
                active=row.get("active", True),
                created_by=creator,
            )

    @staticmethod
    def delete_community(requester, community_id, ip=None) -> dict:
        auth = authorize(requester, Permission.EDIT_COMMUNITY_MAPPING)
        if not auth["success"]:
            return auth
        community = Community.objects.filter(id=community_id).first()
        if not community:
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, community.project_id):
            return project_forbidden("You do not have permission to view this community.")
        cid = community.id
        community.delete()
        AuditService.record(actor=requester, verb=AuditVerb.DELETE, entity_type="projects.Community", entity_id=cid, ip=ip)
        return {"success": True, "message": "Community deleted.", "data": None}

    @staticmethod
    def _export_qs(requester, filters: Optional[dict] = None):
        filters = filters or {}
        qs = Community.objects.select_related("state", "lga", "ward")
        if filters.get("project"):
            qs = qs.filter(project_id=filters["project"])
        if filters.get("ward"):
            qs = qs.filter(ward_id=filters["ward"])
        if filters.get("search"):
            qs = qs.filter(settlement_name__icontains=filters["search"])
        return scope_queryset(requester, scope_to_projects(requester, qs), state_field="state_id", lga_field="lga_id", ward_field="ward_id")

    @staticmethod
    def export_count(requester, filters: Optional[dict] = None) -> int:
        """Cheap row count so reporting can pick the sync vs async export path."""
        return CommunityService._export_qs(requester, filters).count()

    @staticmethod
    def export_rows(requester, filters: Optional[dict] = None):
        """Return (headers, row_dicts) for a scoped, filtered community list — feeds reporting."""
        qs = CommunityService._export_qs(requester, filters)
        rows = [
            {
                "settlement_name": c.settlement_name,
                "state": c.state.name_en,
                "lga": c.lga.name_en,
                "ward": c.ward.name_en,
                "estimated_population": c.estimated_population or "",
                "accessibility_status": c.accessibility_status,
                "security_situation": c.security_situation,
                "volunteer_count": c.volunteer_count,
            }
            for c in qs
        ]
        return CommunityService.EXPORT_HEADERS, rows

    # -- Dashboard roll-ups (W-DASH-010/030) -------------------------------- #
    # Communities are the "mapped" pool by existence (created by MOB-04 mapping);
    # there is no review state to filter. reporting.DashboardService gates
    # VIEW_DASHBOARDS; these helpers only geo/project-scope their querysets. An
    # optional (date_from, date_to) tuple windows by created_at (interactive zoom).
    @staticmethod
    def _dashboard_qs(requester, project_id, dates=None):
        qs = scope_to_projects(requester, Community.objects.filter(project_id=project_id))
        qs = scope_queryset(requester, qs, state_field="state_id", lga_field="lga_id", ward_field="ward_id", project_field="project_id")
        if dates:
            date_from, date_to = dates
            if date_from:
                qs = qs.filter(created_at__date__gte=date_from)
            if date_to:
                qs = qs.filter(created_at__date__lte=date_to)
        return qs

    @staticmethod
    def dashboard_summary(requester, project_id, dates=None) -> dict:
        """Mapped-community count + geo points (accessibility-coloured Leaflet feed, W-DASH-030)."""
        qs = CommunityService._dashboard_qs(requester, project_id, dates).only(
            "id", "settlement_name", "geo_latitude", "geo_longitude", "accessibility_status"
        )
        points = [
            {
                "id": str(c.id),
                "settlement_name": c.settlement_name,
                "latitude": c.geo_latitude,
                "longitude": c.geo_longitude,
                "accessibility_status": c.accessibility_status,
            }
            for c in qs
        ]
        return {"success": True, "message": "Community summary retrieved.", "data": {"mapped": len(points), "points": points}}

    @staticmethod
    def dashboard_provenance_ids(requester, project_id, dates=None) -> list:
        """Contributing community ids for the 'mapped' widget (W-NFR-006 drill-down)."""
        qs = CommunityService._dashboard_qs(requester, project_id, dates)
        return [str(pk) for pk in qs.values_list("id", flat=True)]

    @staticmethod
    def mapped_timeseries(requester, project_id, *, interval="month", dates=None) -> list:
        """Per-period count of communities mapped (created), truncated to interval — feeds the activity chart."""
        from django.db.models import Count
        from django.db.models.functions import Trunc

        interval = interval if interval in ("day", "week", "month") else "month"
        rows = (
            CommunityService._dashboard_qs(requester, project_id, dates)
            .annotate(period=Trunc("created_at", interval))
            .values("period")
            .annotate(n=Count("id"))
            .order_by("period")
        )
        return [{"period": r["period"].date().isoformat(), "count": r["n"]} for r in rows if r["period"]]


# --------------------------------------------------------------------------- #
# refdata reference-count: communities count as references to geo (deactivate-not-delete)
# --------------------------------------------------------------------------- #
def register_geo_reference_checkers() -> None:
    from refdata.services import register_reference_checker

    register_reference_checker("State", lambda state: Community.objects.filter(state_id=state.id).count())
    register_reference_checker("State", lambda state: ProjectState.objects.filter(state_id=state.id).count())
    register_reference_checker("LGA", lambda lga: Community.objects.filter(lga_id=lga.id).count())
    register_reference_checker("Ward", lambda ward: Community.objects.filter(ward_id=ward.id).count())
    register_reference_checker("Settlement", lambda s: Community.objects.filter(settlement_id=s.id).count())


# --------------------------------------------------------------------------- #
# identity project resolver: teach the bottom layer what a project is called
# --------------------------------------------------------------------------- #
def resolve_projects_for_identity(ids=None) -> list[dict]:
    """Resolve project ids to `{id, name, status, states}` for identity (W-SYS-024).

    identity holds assignments as soft UUIDs because it cannot import `projects`
    (W-BE-001). This is the callback that lets it name them anyway — the same
    shape as refdata's reference checkers, registered from ProjectsConfig.ready().
    """
    qs = Project.objects.all() if ids is None else Project.objects.filter(id__in=list(ids))
    return [
        {
            "id": str(p.id),
            "name": p.name,
            "status": p.status,
            "states": [{"id": str(s.id), "code": s.code, "name": s.name_en} for s in p.states.order_by("name_en")],
        }
        for p in qs.prefetch_related("states").order_by("name")
    ]


def register_identity_project_resolver() -> None:
    from identity.services import register_project_resolver

    register_project_resolver(resolve_projects_for_identity)


# --------------------------------------------------------------------------- #
# mob04 materializer — approved Community Mapping submission → Community anchor
# --------------------------------------------------------------------------- #
def materialize_community(submission) -> None:
    """Promote an approved mob04_community submission into a Community (+
    influencers, organizations), idempotently keyed on source_submission_id.

    A duplicate is refused at push time (phase 52, `workflow`), so one reaching here
    was approved before the rule, or raced another capture of the same village.
    Either way no second Community is created: the capture resolves to the one that
    exists, and records filed against the handset's name for it are anchored there.
    Geo problems must never block approval (screenings precedent)."""
    payload = submission.payload or {}
    if Community.objects.filter(source_submission_id=submission.id).exists():
        return  # already materialized (idempotent on re-approval paths)
    if not submission.project_id:
        logger.warning("mob04 submission %s has no project; community not materialized", submission.id)
        return

    creator = submission.created_by
    geo = payload.get("location") or {}
    existing = CommunityService.find_duplicate(submission.project_id, payload.get("state"), payload.get("lga"), payload.get("ward"), payload.get("settlement_name"))
    if existing:
        logger.warning("mob04 submission %s duplicates community %s; resolving to it instead of creating another", submission.id, existing.id)
        events.publish(
            "community.materialized",
            {
                "community": str(existing.id),
                "source_submission": str(submission.id),
                "source_client_uuid": str(getattr(submission, "client_uuid", "") or "") or None,
                "project": str(submission.project_id),
            },
        )
        return
    # A state outside the project's footprint is caught at push time, where the
    # worker can still act on it (W-SYS-023). By the time a reviewer has approved
    # the record, blocking would only strand approved work — the same reasoning
    # the duplicate guard and the screenings precedent follow — so this logs and
    # lets the community through, and the audit trail carries the flag.
    out_of_scope = CommunityService.state_out_of_scope(submission.project_id, payload.get("state")) is not None
    if out_of_scope:
        logger.warning("mob04 submission %s maps a community outside project %s's states", submission.id, submission.project_id)
    try:
        # Savepoint: an unresolved geo FK must roll back only this create, never
        # poison the enclosing approval transaction (workflow.transition is
        # atomic). Django's Postgres FKs are INITIALLY DEFERRED, so force the
        # check to fire here — inside the savepoint — not at outer commit.
        with transaction.atomic():
            community = Community.objects.create(
                project_id=submission.project_id,
                state_id=payload.get("state"),
                lga_id=payload.get("lga"),
                ward_id=payload.get("ward"),
                settlement_id=payload.get("settlement") or None,
                settlement_name=payload.get("settlement_name", ""),
                estimated_population=payload.get("estimated_population"),
                accessibility_status=payload.get("accessibility_status", ""),
                security_situation=payload.get("security_situation", ""),
                geo_latitude=geo.get("lat"),
                geo_longitude=geo.get("lng"),
                geo_accuracy_m=geo.get("accuracy_m"),
                volunteer_count=payload.get("volunteer_count") or 0,
                profile={
                    "structures": payload.get("structures", []),
                    "road_accessibility": normalize_road_accessibility(payload.get("road_accessibility")),
                    # A list since 2026-08-11 (a community is usually reachable
                    # more than one way), but the default here was still "" — so a
                    # mapping that skipped the question left a string where every
                    # reader iterates, and iterating "" yields nothing while
                    # iterating a stray "boat" yields four characters.
                    "transport_means": normalize_transport_means(payload.get("transport_means")),
                    "nearby_communities": payload.get("nearby_communities", ""),
                    "priority_needs": payload.get("priority_needs", {}),
                },
                source_submission_id=submission.id,
                created_by=creator,
            )
            assert_constraints()
    except IntegrityError:
        logger.warning("Community for submission %s not materialised (unresolved geo reference)", submission.id)
        return

    # Records captured against this community before it existed can now be
    # anchored to it (W-SYS-026). This is the first moment that is possible: a
    # handset names a community it mapped by the client_uuid it minted, and
    # until this function runs there is no Community for that name to resolve
    # to. See `workflow.services.resolve_deferred_community` for the other half.
    #
    # After the community, deliberately — a back-fill that ran first would have
    # nothing to point at, and one that ran outside this success path would
    # link records to a community the geo guard above had just refused.
    # Announced rather than called: `workflow` sits *above* this module and may
    # not be imported from here (W-BE-001), so the news travels through
    # `common.events` — the seam that exists for a lower module telling a higher
    # one something happened. `publish` swallows subscriber failures, which is
    # the guarantee this needs and the reason no try/except is written here: a
    # supervisor's decision must not fail over bookkeeping that can be repaired.
    # A record left unanchored is visible and fixable; an approval that will not
    # go through is neither.
    events.publish(
        "community.materialized",
        {
            "community": str(community.id),
            "source_submission": str(submission.id),
            # The name the handset used for this community before it existed.
            # Web paths and fixtures pass a stand-in with no client_uuid; the
            # subscriber treats a missing one as "nothing can be waiting".
            "source_client_uuid": str(getattr(submission, "client_uuid", "") or "") or None,
            "project": str(submission.project_id) if submission.project_id else None,
        },
    )

    for row in payload.get("influencers", []) or []:
        CommunityInfluencer.objects.create(
            community=community,
            name=row.get("name", ""),
            title_role=row.get("title_role", ""),
            contact=row.get("contact", ""),
            influence_level=row.get("influence_level", ""),
            created_by=creator,
        )
    for row in payload.get("organizations", []) or []:
        CommunityOrgVolunteer.objects.create(
            community=community,
            org_name=row.get("org_name", ""),
            org_type=row.get("org_type", ""),
            active=bool(row.get("active", True)),
            created_by=creator,
        )
    AuditService.record(
        actor=creator,
        verb=AuditVerb.CREATE,
        entity_type="projects.Community",
        entity_id=community.id,
        metadata={"source": "mob04_community", "submission": str(submission.id), "state_outside_project_scope": out_of_scope},
    )
    # Registration with workflow's materializer hook happens in mobilization's
    # apps.ready() — projects sits BELOW workflow in the layers and never
    # imports it; this function only duck-types the submission object.


# --------------------------------------------------------------------------- #
# Phase 52 — communities from a spreadsheet
# --------------------------------------------------------------------------- #
COMMUNITY_IMPORT_COLUMNS = [
    "ward",
    "state",
    "lga",
    "community_name",
    "estimated_population",
    "accessibility_status",
    "security_situation",
    "volunteer_count",
    "geo_latitude",
    "geo_longitude",
]
_WARD_KEY_SEP = " / "
_IMPORT_LIMIT = 2000


def _ward_key(entry: dict) -> str:
    return _WARD_KEY_SEP.join([entry["ward"], entry["lga"], entry["state"]])


def _fold(text) -> str:
    return " ".join(str(text or "").split()).casefold()


class CommunityImportService:
    """Communities from a filled-in template (phase 52): download, fill, dry run, commit.

    The rules are the ones a community created by hand obeys — `edit_community_mapping`,
    a state the project covers, and **no duplicate** (same state, LGA, ward and name in
    the project) — checked against the database *and* within the file, because two
    rows naming one village are as much a duplicate as a row naming one that exists.

    All-or-nothing, as the reference-data importer is: a file with one bad row writes
    nothing, and the dry run says which row and why.
    """

    @staticmethod
    def _geo(project_id) -> list:
        from refdata.services import ward_index

        return ward_index(ProjectService.state_ids(project_id))

    @staticmethod
    def build_template(requester, project_id) -> dict:
        auth = authorize(requester, Permission.EDIT_COMMUNITY_MAPPING)
        if not auth["success"]:
            return auth
        project = Project.objects.filter(id=project_id).first()
        if not project:
            return {"success": False, "message": "Project not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, project.id):
            return project_forbidden()
        from common.xlsx_import import build_workbook
        from refdata.services import option_labels

        geo = CommunityImportService._geo(project_id)
        labels = option_labels(["accessibility_status", "security_situation"])
        references = [
            {
                "title": "wards",
                "headers": ["ward / lga / state", "ward", "lga", "state", "ward_code"],
                "rows": [[_ward_key(g), g["ward"], g["lga"], g["state"], g["ward_code"]] for g in geo],
                "dropdown_column": "ward",
            }
        ]
        for column in ("accessibility_status", "security_situation"):
            choices = labels.get(column) or {}
            references.append({"title": column, "headers": ["label", "code"], "rows": [[label, code] for code, label in choices.items()], "dropdown_column": column})
        notes = [
            f"Communities for project: {project.name}.",
            "One row per community. Pick the ward from the dropdown (it reads 'ward / LGA / state'), or type the state, LGA and ward names in their own columns and leave the dropdown text out.",
            "community_name is required. A community already mapped in the same ward of this project — or named twice in this file — is refused.",
            "Accessibility and security take a value from their dropdowns. Numbers may be typed with commas (1,250).",
            "Upload the file, run 'Validate' to see every problem, then 'Import'. Nothing is written until every row is valid.",
        ]
        data = build_workbook(
            sheet_title="communities",
            columns=COMMUNITY_IMPORT_COLUMNS,
            references=references,
            widths={"ward": 44, "community_name": 30, "accessibility_status": 22, "security_situation": 22},
            notes=notes,
        )
        filename = f"communities-import-{(project.name or 'project').lower().replace(' ', '-')[:40]}.xlsx"
        return {"success": True, "message": "Template.", "data": {"bytes": data, "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "filename": filename}}

    @staticmethod
    def import_rows(requester, project_id, rows: list, commit: bool, ip=None, source: Optional[dict] = None) -> dict:
        auth = authorize(requester, Permission.EDIT_COMMUNITY_MAPPING)
        if not auth["success"]:
            return auth
        project = Project.objects.filter(id=project_id).first()
        if not project:
            return {"success": False, "message": "Project not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, project.id):
            return project_forbidden()
        if len(rows) > _IMPORT_LIMIT:
            return {"success": False, "message": f"A file can carry at most {_IMPORT_LIMIT} communities. Split it and import the parts.", "error_code": "VALIDATION_ERROR"}

        from common.xlsx_import import int_cell, match_choice
        from refdata.services import option_labels

        geo = CommunityImportService._geo(project_id)
        by_key = {_fold(_ward_key(g)): g for g in geo}
        by_names: dict = {}
        for g in geo:
            by_names.setdefault((_fold(g["state"]), _fold(g["lga"]), _fold(g["ward"])), []).append(g)
            by_names.setdefault(("", _fold(g["lga"]), _fold(g["ward"])), []).append(g)
        labels = option_labels(["accessibility_status", "security_situation"])

        errors: list = []
        planned: list = []
        seen: dict = {}
        for i, row in enumerate(rows, start=1):
            problems = []
            ward_cell = (row.get("ward") or "").strip()
            entry = by_key.get(_fold(ward_cell)) if _WARD_KEY_SEP.strip() in ward_cell else None
            if entry is None and ward_cell:
                matches = by_names.get((_fold(row.get("state")), _fold(row.get("lga")), _fold(ward_cell))) or []
                if len(matches) == 1:
                    entry = matches[0]
                elif len(matches) > 1:
                    problems.append(f"ward '{ward_cell}' exists in more than one LGA — add the state and LGA, or pick it from the dropdown.")
                else:
                    problems.append(f"ward '{ward_cell}' was not found in this project's states" + (" under that LGA." if row.get("lga") else " — add the LGA, or pick it from the dropdown."))
            elif not ward_cell:
                problems.append("ward is required.")
            if entry and row.get("state") and _fold(row["state"]) != _fold(entry["state"]):
                problems.append(f"state '{row['state']}' does not match the ward's state ({entry['state']}).")
            if entry and row.get("lga") and _fold(row["lga"]) != _fold(entry["lga"]):
                problems.append(f"LGA '{row['lga']}' does not match the ward's LGA ({entry['lga']}).")

            name = " ".join((row.get("community_name") or row.get("settlement_name") or "").split())
            if not name:
                problems.append("community_name is required.")
            elif len(name) > 255:
                problems.append("community_name is longer than 255 characters.")

            values: dict = {}
            for column in ("estimated_population", "volunteer_count"):
                number, ok = int_cell(row.get(column, ""))
                if not ok:
                    problems.append(f"{column} must be a whole number of 0 or more.")
                values[column] = number
            for column in ("geo_latitude", "geo_longitude"):
                text = (row.get(column) or "").strip()
                if text:
                    try:
                        values[column] = float(text)
                    except ValueError:
                        problems.append(f"{column} must be a number.")
                        continue
                    bound = 90 if column == "geo_latitude" else 180
                    if not -bound <= values[column] <= bound:
                        problems.append(f"{column} is out of range.")
            for column in ("accessibility_status", "security_situation"):
                code, ok = match_choice(row.get(column, ""), labels.get(column) or {})
                if not ok:
                    problems.append(f"{column} '{row.get(column)}' is not one of the listed values.")
                values[column] = code or ""

            if entry and name:
                key = (entry["ward_id"], normalize_settlement_name(name))
                if key in seen:
                    problems.append(f"'{name}' in {entry['ward']} is already on row {seen[key]} of this file.")
                else:
                    seen[key] = i
                    existing = CommunityService.find_duplicate(project_id, entry["state_id"], entry["lga_id"], entry["ward_id"], name)
                    if existing:
                        problems.append(f"'{existing.settlement_name}' is already mapped in {entry['ward']} for this project.")

            if problems:
                errors.extend({"row": i, "error": problem} for problem in problems)
                continue
            planned.append(
                {
                    "state": entry["state_id"],
                    "lga": entry["lga_id"],
                    "ward": entry["ward_id"],
                    "settlement_name": name,
                    "estimated_population": values["estimated_population"],
                    "volunteer_count": values["volunteer_count"] or 0,
                    "accessibility_status": values["accessibility_status"],
                    "security_situation": values["security_situation"],
                    "geo_latitude": values.get("geo_latitude"),
                    "geo_longitude": values.get("geo_longitude"),
                }
            )

        report = {"target": "communities", "total": len(rows), "valid": len(planned), "error_count": len(errors), "errors": errors[:200], "committed": False}
        if not commit or errors:
            message = "Validation report (nothing written)." if not commit else "Import blocked by errors (nothing written)."
            return {"success": True, "message": message, "data": report}

        with transaction.atomic():
            for data in planned:
                result = CommunityService.create_community(requester, project_id, data, ip=ip)
                if not result["success"]:
                    # A row valid a moment ago (a race with another import) — roll the
                    # whole file back rather than leave half of it written.
                    transaction.set_rollback(True)
                    return {"success": False, "message": f"Import stopped: {result['message']}", "error_code": result.get("error_code", "VALIDATION_ERROR")}
        report.update({"committed": True, "created": len(planned)})
        AuditService.record(
            actor=requester,
            verb=AuditVerb.CREATE,
            entity_type="projects.Community",
            entity_id="",
            metadata={"import": "communities", "project": str(project_id), "created": len(planned), **(source or {})},
            ip=ip,
        )
        return {"success": True, "message": f"Imported {len(planned)} communities.", "data": report}
