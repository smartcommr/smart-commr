"""Evidence-link pickers — REP-01/REP-05 `mov`, REP-02 `photos_materials`.

Carried from phase 20, where the elements existed but nothing let an author choose
*which* means of verification a report cites. The behaviour that matters: a
selection is stored with provenance, it survives a facts regeneration, and the PDF
prints the selection rather than every candidate the facts document happens to
hold.

Exercised on REP-05 (the Activity Report) since phase 38: its facts still offer
attendance sessions *and* supervision visits as candidates — two kinds — whereas
the generated weekly now rolls up activity reports and offers visits and media only.
"""

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from monitoring.services import AttendanceService, SupervisionVisitService
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory
from reporting.services import ReportService

pytestmark = pytest.mark.django_db

PERIOD = {"period_start": "2026-08-01", "period_end": "2026-08-31"}


def _author():
    return user_with_permissions(
        Permission.MANAGE_REPORTS,
        Permission.APPROVE_REPORTS,
        Permission.MANAGE_MONITORING,
        Permission.EDIT_COMMUNITY_MAPPING,
    )


def _project_with_movs(user):
    """One attendance session and one supervision visit inside the period — two MOV
    candidates of different kinds."""
    ward = WardFactory()
    project = ProjectFactory(name="Kano Polio Mobilization")
    community = make_community(project=project, ward=ward, settlement_name="Unguwar Rimi")
    session = AttendanceService.create(
        user,
        {
            "community": str(community.id),
            "project": str(project.id),
            "activity_title": "Community dialogue",
            "activity_start": "2026-08-04",
            "attendees": [{"full_name": "Aisha Bello", "sex": "female"}, {"full_name": "Musa Yusuf", "sex": "male"}],
        },
    )["data"]
    visit = SupervisionVisitService.create(
        user,
        community.id,
        {
            "visit_date": "2026-08-05",
            "supervisors": "L. Ibrahim",
            "focus_areas": [{"area": "community_feedback_captured", "status": "done", "observations": "Asked for earlier start times."}],
        },
    )["data"]
    return project, community, session, visit


def _report(user, project, *, activity_title="Ward planning meeting"):
    """A report about an activity whose title deliberately does **not** match the
    session above, so the session stays an ordinary candidate.

    Since phase 39 an attendance session anchored to the report's activity is
    pre-selected (`_seed_anchored_evidence`), which is the right default and would
    make these tests prove nothing: "nothing is cited until somebody cites it" is a
    claim about candidates the report has no anchor to. The anchored case has its own
    tests below.
    """
    from projects.services import CommunityService

    community = CommunityService.list_communities(user, project_id=str(project.id))["data"][0]["id"]
    created = ReportService.create_report(user, "activity", {"project": str(project.id), **PERIOD, "scope": {"activity_title": activity_title, "community": community}})
    assert created["success"], created
    return created["data"]["id"]


def _evidence_row(user, report_id):
    detail = ReportService.get_report(user, report_id, template="activity")["data"]
    return next(row for row in detail["prefill"] if row["kind"] == "evidence")


def _select(user, report_id, items):
    return ReportService.update_report(user, report_id, {"prefill_overrides": [{"path": "evidence", "value": items}]}, template="activity")


# --- Candidates ------------------------------------------------------------- #
def test_the_picker_offers_the_periods_movs():
    user = _author()
    project, _community, session, visit = _project_with_movs(user)
    report_id = _report(user, project)

    options = ReportService.evidence_options(user, report_id, template="activity")
    assert options["success"], options
    element = options["data"]["elements"][0]
    assert element["path"] == "evidence"
    assert {(c["kind"], c["id"]) for c in element["candidates"]} == {("attendance_session", session["id"]), ("supervision_visit", visit["id"])}
    # Nothing is cited until somebody cites it.
    assert element["chosen"] is False
    assert all(c["selected"] is False for c in element["candidates"])
    assert _evidence_row(user, report_id)["value"] == []


def test_the_attendance_for_this_activity_is_cited_without_being_asked(monkeypatch):
    """The commonest MOV in the product is the attendance for the activity the report
    is about, and before phase 39 it was the one nobody remembered to tick — so the
    Word export's attendance table would have printed for nothing.

    Pre-selection is an ordinary override the author can untick, credited to
    "Platform" rather than impersonating them in the provenance trail.
    """
    user = _author()
    project, _community, session, _visit = _project_with_movs(user)
    report_id = _report(user, project, activity_title="Community dialogue")

    options = ReportService.evidence_options(user, report_id, template="activity")["data"]["elements"][0]
    assert options["chosen"] is True
    selected = {c["id"] for c in options["candidates"] if c["selected"]}
    assert selected == {session["id"]}

    row = _evidence_row(user, report_id)
    assert row["actor"] == "Platform"
    assert [item["id"] for item in row["value"]] == [session["id"]]


def test_only_the_anchored_session_is_pre_selected_never_the_period():
    """The distinction that matters: a session in the same community and period but
    about a different activity is a candidate, not a citation."""
    user = _author()
    project, community, session, _visit = _project_with_movs(user)
    other = AttendanceService.create(
        user,
        {
            "community": str(community.id),
            "project": str(project.id),
            "activity_title": "Market outreach",
            "activity_start": "2026-08-06",
            "attendees": [{"full_name": "Hauwa Sani", "sex": "female"}],
        },
    )["data"]
    report_id = _report(user, project, activity_title="Community dialogue")

    row = _evidence_row(user, report_id)

    assert [item["id"] for item in row["value"]] == [session["id"]]
    assert other["id"] not in {item["id"] for item in row["value"]}


def test_an_authors_deliberate_none_survives_a_regeneration():
    """An empty selection is a decision, not an absence — so a report that cites
    nothing on purpose stays that way however many times the facts are rebuilt."""
    user = _author()
    project, _community, _session, _visit = _project_with_movs(user)
    report_id = _report(user, project, activity_title="Community dialogue")

    cleared = _select(user, report_id, [])
    assert cleared["success"], cleared

    ReportService.regenerate_facts(user, report_id, template="activity")

    assert _evidence_row(user, report_id)["value"] == []


def test_every_template_that_declares_an_evidence_element_gets_a_picker():
    """REP-01, REP-05 and REP-02 declare one; REP-04's field spec declares none, so
    it has no picker rather than an invented one."""
    from reporting import templates_registry

    assert [e.path for e in templates_registry.WEEKLY.evidence_elements] == ["evidence"]
    assert [e.path for e in templates_registry.ACTIVITY.evidence_elements] == ["evidence"]
    assert [e.path for e in templates_registry.MONTHLY.evidence_elements] == ["evidence"]
    assert templates_registry.HANDOVER.evidence_elements == ()


# --- Selection -------------------------------------------------------------- #
def test_a_selection_is_stored_with_its_label_and_provenance():
    user = _author()
    project, _community, session, _visit = _project_with_movs(user)
    report_id = _report(user, project)

    result = _select(user, report_id, [f"attendance_session:{session['id']}"])
    assert result["success"], result

    row = _evidence_row(user, report_id)
    assert row["selected_count"] == 1
    assert row["value"] == [{"kind": "attendance_session", "id": session["id"], "label": "Community dialogue", "date": "2026-08-04"}]
    assert row["edited"] is True
    assert row["actor"]
    # The candidate menu is still the deterministic side of the element.
    assert len(row["candidates"]) == 2
    assert [c["selected"] for c in ReportService.evidence_options(user, report_id, template="activity")["data"]["elements"][0]["candidates"]].count(True) == 1


def test_a_selection_accepts_object_form_and_de_duplicates():
    user = _author()
    project, _community, session, visit = _project_with_movs(user)
    report_id = _report(user, project)

    result = _select(
        user,
        report_id,
        [
            {"kind": "attendance_session", "id": session["id"]},
            {"kind": "attendance_session", "id": session["id"]},
            {"kind": "supervision_visit", "id": visit["id"]},
        ],
    )
    assert result["success"], result
    assert [item["id"] for item in _evidence_row(user, report_id)["value"]] == [session["id"], visit["id"]]


def test_an_item_that_is_not_a_candidate_is_refused():
    import uuid

    user = _author()
    project, _community, _session, _visit = _project_with_movs(user)
    report_id = _report(user, project)

    result = _select(user, report_id, [f"attendance_session:{uuid.uuid4()}"])
    assert (result["success"], result["error_code"]) == (False, "VALIDATION_ERROR")
    assert "means of verification" in result["message"]

    malformed = _select(user, report_id, ["attendance_session"])
    assert (malformed["success"], malformed["error_code"]) == (False, "VALIDATION_ERROR")

    not_a_list = ReportService.update_report(user, report_id, {"prefill_overrides": [{"path": "evidence", "value": "everything"}]}, template="activity")
    assert (not_a_list["success"], not_a_list["error_code"]) == (False, "VALIDATION_ERROR")


def test_an_uploaded_file_can_be_cited_and_an_unknown_one_cannot():
    """REP-02 wants photos and flyers, which no facts builder can enumerate — nothing
    in the data model anchors a file to a project — so a media object is validated
    against media_svc instead of against the candidate list."""
    import uuid

    from media_svc.tests.factories import MediaObjectFactory

    user = _author()
    project, _community, _session, _visit = _project_with_movs(user)
    report_id = _report(user, project)
    media = MediaObjectFactory(original_filename="dialogue-flyer.jpg")

    ok = _select(user, report_id, [{"kind": "media", "id": str(media.id)}])
    assert ok["success"], ok
    assert _evidence_row(user, report_id)["value"] == [{"kind": "media", "id": str(media.id), "label": "dialogue-flyer.jpg", "date": None}]

    missing = _select(user, report_id, [{"kind": "media", "id": str(uuid.uuid4())}])
    assert (missing["success"], missing["error_code"]) == (False, "NOT_FOUND")


def test_an_empty_selection_is_a_decision_not_an_absence():
    user = _author()
    project, _community, session, _visit = _project_with_movs(user)
    report_id = _report(user, project)

    _select(user, report_id, [f"attendance_session:{session['id']}"])
    cleared = _select(user, report_id, [])
    assert cleared["success"], cleared
    element = ReportService.evidence_options(user, report_id, template="activity")["data"]["elements"][0]
    assert (element["chosen"], element["selected_count"]) == (True, 0)

    # Resetting the override returns the element to "never chosen".
    ReportService.update_report(user, report_id, {"prefill_overrides": [{"path": "evidence", "reset": True}]}, template="activity")
    assert ReportService.evidence_options(user, report_id, template="activity")["data"]["elements"][0]["chosen"] is False


# --- Regeneration ----------------------------------------------------------- #
def test_a_selection_survives_a_facts_regeneration():
    user = _author()
    project, community, session, _visit = _project_with_movs(user)
    report_id = _report(user, project)
    _select(user, report_id, [f"attendance_session:{session['id']}"])

    # A later session lands in the period, then the facts are rebuilt: the selection
    # must be exactly what was chosen, not what is now available.
    AttendanceService.create(
        user,
        {
            "community": str(community.id),
            "project": str(project.id),
            "activity_title": "Second dialogue",
            "activity_start": "2026-08-20",
            "attendees": [{"full_name": "Hauwa Sani", "sex": "female"}],
        },
    )
    regenerated = ReportService.regenerate_facts(user, report_id, template="activity")
    assert regenerated["success"], regenerated
    assert regenerated["data"]["facts_version"] == 2

    row = _evidence_row(user, report_id)
    assert [item["id"] for item in row["value"]] == [session["id"]]
    assert len(row["candidates"]) == 3


def test_a_selected_record_that_leaves_the_candidate_set_is_still_cited():
    """Narrowing the period drops a session from the facts document. The selection
    keeps its own snapshot, so the report still names what it cited instead of
    silently losing evidence."""
    user = _author()
    project, _community, session, _visit = _project_with_movs(user)
    report_id = _report(user, project)
    _select(user, report_id, [f"attendance_session:{session['id']}"])

    moved = ReportService.update_report(user, report_id, {"period_start": "2026-08-10", "period_end": "2026-08-31"}, template="activity")
    assert moved["success"], moved

    element = ReportService.evidence_options(user, report_id, template="activity")["data"]["elements"][0]
    assert [c["id"] for c in element["candidates"]] != [session["id"]]
    assert [item["label"] for item in element["attached"]] == ["Community dialogue"]
    assert element["selected_count"] == 1


# --- The PDF ---------------------------------------------------------------- #
def _approved_pdf_context(user, report_id, monkeypatch):
    """Render the real PDF, capturing the context the template was given."""
    from reporting import services

    captured = {}
    original = services.render_to_string

    def spy(template_name, context=None, *args, **kwargs):
        if template_name == "reporting/report.html":
            captured.update(context or {})
        return original(template_name, context, *args, **kwargs)

    monkeypatch.setattr(services, "render_to_string", spy)

    assert ReportService.submit_for_review(user, report_id, template="activity")["success"]
    assert ReportService.approve(user, report_id, template="activity")["success"]
    result = ReportService.export_pdf(user, report_id, template="activity")
    assert result["success"], result
    assert result["data"]["bytes"][:5] == b"%PDF-"
    return captured


def test_the_pdf_prints_only_the_selected_movs(monkeypatch):
    user = _author()
    project, _community, session, visit = _project_with_movs(user)
    report_id = _report(user, project)
    _select(user, report_id, [f"supervision_visit:{visit['id']}"])

    context = _approved_pdf_context(user, report_id, monkeypatch)
    assert [item["id"] for item in context["evidence"]] == [visit["id"]]
    assert session["id"] not in {item["id"] for item in context["evidence"]}
    assert context["evidence"][0]["kind_label"] == "Supervision visit"


def test_the_pdf_prints_no_movs_when_none_were_chosen(monkeypatch):
    """Before the picker existed the PDF printed every candidate — asserting that a
    report verified itself with every session in its period, which no author claimed."""
    user = _author()
    project, _community, _session, _visit = _project_with_movs(user)
    report_id = _report(user, project)

    context = _approved_pdf_context(user, report_id, monkeypatch)
    assert context["evidence"] == []


# --- Access ----------------------------------------------------------------- #
def test_the_picker_is_permission_gated():
    user = _author()
    project, _community, _session, _visit = _project_with_movs(user)
    report_id = _report(user, project)
    outsider = user_with_permissions(Permission.VIEW_DASHBOARDS, email="donor@test.local")

    assert ReportService.evidence_options(outsider, report_id, template="activity")["error_code"] == "FORBIDDEN"


def test_an_unknown_report_is_not_found():
    import uuid

    assert ReportService.evidence_options(_author(), uuid.uuid4(), template="activity")["error_code"] == "NOT_FOUND"
