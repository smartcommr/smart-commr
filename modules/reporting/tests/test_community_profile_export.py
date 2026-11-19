"""The community's own MOB-04 record as a document — PDF and Word (W-MOB04-050).

The point of this export is that it carries what the hub never displayed:
structures, catchment and priority needs all sit in the `profile` blob, and the
geo hierarchy was serialized as bare uuids. So these tests assert on *content*,
not only on the fact that bytes came back.
"""

import io
import zipfile

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from mobilization.enums import Level, PlanStatus
from mobilization.services import MobilizationDashboardService, PlanService, StakeholderService
from organization.services import OrganizationService
from projects.tests.factories import make_community
from reporting.services import DashboardService, ExportService

pytestmark = pytest.mark.django_db

PROFILE = {
    "structures": [
        {"structure_type": "Health Facilities", "description": "PHC Kofar Wambai", "functional": True, "location": "Town centre"},
        {"structure_type": "Markets & Days", "description": "Monday market", "functional": "false", "location": "East"},
    ],
    "road_accessibility": "yes",
    "transport_means": ["Motorbike", "Boat"],
    "nearby_communities": "Garu, Zango",
    "priority_needs": {"water": "Boreholes", "health": ["Drugs", "Staff"]},
}


def _actor():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_ORGANIZATION, Permission.VIEW_DASHBOARDS)


def _seed(actor=None, **kwargs):
    actor = actor or _actor()
    OrganizationService.update_profile(actor, {"org_name": "eHealth Africa"})
    community = make_community(settlement_name="Kofar Wambai", estimated_population=4200, accessibility_status="Hard to reach", security_situation="Stable", profile=PROFILE, **kwargs)
    community.influencers.create(name="Chief Musa", title_role="Village head", influence_level="high", contact="08030000000")
    community.organizations.create(org_name="Youth Alliance", org_type="CBO", active=True)
    return actor, community


def _docx_text(data: bytes) -> str:
    """The document's word/document.xml, so we can assert on what a reader sees."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


# -- format handling --------------------------------------------------------- #


def test_pdf_bytes():
    actor, community = _seed()
    result = ExportService.render_community_profile(actor, community.id, "pdf")
    assert result["success"] is True
    assert result["data"]["bytes"][:5] == b"%PDF-"
    assert result["data"]["content_type"] == "application/pdf"
    assert result["data"]["filename"] == "community-profile-Kofar-Wambai.pdf"


def test_docx_bytes():
    actor, community = _seed()
    result = ExportService.render_community_profile(actor, community.id, "docx")
    assert result["success"] is True
    # A .docx is a zip; python-docx writes the OOXML package signature.
    assert result["data"]["bytes"][:2] == b"PK"
    assert result["data"]["content_type"] == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    assert result["data"]["filename"] == "community-profile-Kofar-Wambai.docx"


def test_pdf_is_the_default_format():
    actor, community = _seed()
    assert ExportService.render_community_profile(actor, community.id)["data"]["content_type"] == "application/pdf"


def test_unknown_format_refused():
    actor, community = _seed()
    result = ExportService.render_community_profile(actor, community.id, "xlsx")
    assert result["success"] is False
    assert result["error_code"] == "VALIDATION_ERROR"


def test_missing_community_is_not_found():
    import uuid

    result = ExportService.render_community_profile(_actor(), uuid.uuid4(), "pdf")
    assert result["success"] is False
    assert result["error_code"] == "NOT_FOUND"
    assert "data" not in result or result.get("data") is None


def test_word_export_degrades_when_python_docx_is_missing(monkeypatch):
    """A stale image without python-docx must answer the envelope, not a traceback.

    This is how it actually failed: the dependency landed in requirements.txt and a
    container built before that still 500'd `ModuleNotFoundError: No module named
    'docx'` straight at the user. The PDF path already degraded; this one did not.
    """
    import reporting.profile_render as renderer

    def missing(_ctx):
        raise ModuleNotFoundError("No module named 'docx'")

    monkeypatch.setattr(renderer, "build_community_profile_docx", missing)

    actor, community = _seed()
    result = ExportService.render_community_profile(actor, community.id, "docx")
    assert result["success"] is False
    assert result["error_code"] == "SERVICE_UNAVAILABLE"
    # …and the other format is untouched: they share no renderer.
    assert ExportService.render_community_profile(actor, community.id, "pdf")["success"] is True


# -- content: the fields the hub never showed -------------------------------- #


def test_docx_carries_the_geo_hierarchy_and_blob_fields():
    actor, community = _seed()
    xml = _docx_text(ExportService.render_community_profile(actor, community.id, "docx")["data"]["bytes"])

    assert community.ward.name_en in xml
    assert community.lga.name_en in xml
    assert community.state.name_en in xml
    assert "4,200" in xml  # the population, grouped as the web shows it
    # The three things the Profile tab captured but never rendered.
    assert "PHC Kofar Wambai" in xml  # structures
    assert "Garu, Zango" in xml  # catchment
    assert "Boreholes" in xml  # priority needs
    # …and what it did render.
    assert "Chief Musa" in xml
    assert "Youth Alliance" in xml
    assert "eHealth Africa" in xml


def test_structures_functional_flag_normalized_across_capture_vocabularies():
    """`functional` arrives as a bool or a string; both renderings must agree."""
    rows = ExportService._structure_rows(PROFILE)
    assert [r["functional"] for r in rows] == ["Yes", "No"]


def test_structure_rows_survive_a_partial_row():
    rows = ExportService._structure_rows({"structures": [{"structure_type": "Schools"}, "not-a-dict"]})
    assert rows == [{"structure_type": "Schools", "description": "—", "functional": "—", "location": "—"}]


def test_priority_needs_accepts_dict_or_list():
    assert ExportService._priority_need_rows({"priority_needs": ["Water", "Drugs"]}) == [
        {"label": "1.", "value": "Water"},
        {"label": "2.", "value": "Drugs"},
    ]
    assert ExportService._priority_need_rows({"priority_needs": {"water_points": ["A", "B"]}}) == [{"label": "Water points", "value": "A, B"}]
    assert ExportService._priority_need_rows({}) == []


def test_a_bare_community_still_renders():
    """No blob, no influencers, no organizations — the document must not fail."""
    actor = _actor()
    OrganizationService.update_profile(actor, {"org_name": "eHA"})
    community = make_community(settlement_name="Empty")
    for fmt in ("pdf", "docx"):
        assert ExportService.render_community_profile(actor, community.id, fmt)["success"] is True


# -- audit ------------------------------------------------------------------- #


def test_every_export_is_audited():
    from audit.services import AuditService

    actor, community = _seed()
    ExportService.render_community_profile(actor, community.id, "docx")
    events = AuditService.search(filters={"verb": "export", "entity_type": "projects.Community", "entity_id": str(community.id)})["data"]["results"]
    assert events, "an export that leaves no audit trail is not an export"
    assert events[0]["metadata"]["format"] == "docx"
    assert events[0]["metadata"]["report"] == "community-profile"


# -- the roll-up ------------------------------------------------------------- #


def test_rollup_counts_final_plans_only():
    """`PlanService.export_count` counts plan *rows* whatever the status, which is
    why the roll-up cannot use it: a community of drafts would read as finalized."""
    actor, community = _seed()
    PlanService.save_plan(actor, community.id, "action", {"rows": [{"activity": "Sensitize"}]})

    summary = MobilizationDashboardService.community_summary(actor, community.id)
    assert summary["plans"]["final"] == 0

    PlanService.save_plan(actor, community.id, "action", {"rows": [{"activity": "Sensitize"}]}, finalize=True)
    summary = MobilizationDashboardService.community_summary(actor, community.id)
    assert summary["plans"]["final"] == 1
    assert summary["plans"]["total"] == 7


def test_rollup_counts_stakeholders_and_needs():
    actor, community = _seed()
    StakeholderService.create_stakeholder(
        actor, community.id, {"name": "Chief Musa", "role_in_community": "Leader", "influence_level": Level.HIGH, "interest_level": Level.HIGH, "reason": "Key", "engagement_strategy": ["meetings"]}
    )
    summary = MobilizationDashboardService.community_summary(actor, community.id)
    assert summary["stakeholders"]["total"] == 1
    assert summary["needs"]["assessed"] is False
    assert summary["resources"]["total"] == 0


def test_rollup_is_none_for_an_unreachable_community():
    import uuid

    assert MobilizationDashboardService.community_summary(_actor(), uuid.uuid4()) is None


def test_dashboard_gate_requires_view_dashboards():
    actor, community = _seed()
    stranger = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    assert DashboardService.community(stranger, community.id)["success"] is False
    assert DashboardService.community(actor, community.id)["success"] is True


def test_document_omits_the_rollup_when_the_caller_cannot_see_it():
    """The paper must never say what the screen withheld: same gate, both surfaces."""
    author, community = _seed()
    reader = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    xml = _docx_text(ExportService.render_community_profile(reader, community.id, "docx")["data"]["bytes"])
    assert "At a glance" not in xml
    assert "At a glance" in _docx_text(ExportService.render_community_profile(author, community.id, "docx")["data"]["bytes"])


def test_plan_status_enum_is_the_one_the_rollup_uses():
    assert PlanStatus.FINAL == "final"


# -- HTTP surface ------------------------------------------------------------ #
# Service behaviour is covered above; these pin the wiring, because the export
# route sits in front of the catch-all `exports/<str:resource>` and a route that
# resolves to the wrong view fails silently.


def _login(api_client, *permissions, email="mob@test.local"):
    from identity.tests.factories import DEFAULT_PASSWORD

    user_with_permissions(*permissions, email=email, password=DEFAULT_PASSWORD)
    response = api_client.post("/api/v1/auth/token", {"email": email, "password": DEFAULT_PASSWORD}, format="json")
    api_client.credentials(HTTP_AUTHORIZATION="Bearer " + response.data["data"]["access"])


def test_export_route_streams_a_pdf(api_client):
    actor, community = _seed()
    _login(api_client, Permission.EDIT_COMMUNITY_MAPPING, Permission.VIEW_DASHBOARDS)
    response = api_client.get(f"/api/v1/communities/{community.id}/profile/export")
    assert response.status_code == 200
    assert response["Content-Type"] == "application/pdf"
    assert 'filename="community-profile-Kofar-Wambai.pdf"' in response["Content-Disposition"]


def test_export_route_streams_a_word_document(api_client):
    actor, community = _seed()
    _login(api_client, Permission.EDIT_COMMUNITY_MAPPING, Permission.VIEW_DASHBOARDS)
    response = api_client.get(f"/api/v1/communities/{community.id}/profile/export?format=docx")
    assert response.status_code == 200
    assert response["Content-Type"] == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def test_export_route_returns_the_envelope_on_a_bad_format(api_client):
    actor, community = _seed()
    _login(api_client, Permission.EDIT_COMMUNITY_MAPPING)
    response = api_client.get(f"/api/v1/communities/{community.id}/profile/export?format=csv")
    assert response.data["status"] is False
    assert response.data["error_code"] == "VALIDATION_ERROR"


def test_export_route_requires_authentication(api_client):
    _, community = _seed()
    assert api_client.get(f"/api/v1/communities/{community.id}/profile/export").status_code == 401


def test_community_dashboard_route(api_client):
    actor, community = _seed()
    _login(api_client, Permission.VIEW_DASHBOARDS)
    response = api_client.get(f"/api/v1/dashboards/community/{community.id}")
    assert response.status_code == 200
    assert response.data["status"] is True
    assert response.data["data"]["plans"]["total"] == 7


def test_pdf_groups_the_population_with_commas(monkeypatch):
    from reporting import services

    seen = {}
    monkeypatch.setattr(services, "_weasy_pdf", lambda html: seen.setdefault("html", html).encode())
    actor, community = _seed()
    assert ExportService.render_community_profile(actor, community.id, "pdf")["success"]
    assert "4,200" in seen["html"]
