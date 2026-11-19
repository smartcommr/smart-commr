"""Facts infrastructure: deterministic builders, approved-only sources, immutable
versions with a computable diff (W-REP-002), and the numeric post-check's
canonicalization (W-REP-003).

These are the properties the whole Reporting component (and the phase-22 AI tier)
rests on, so they are tested at the service/pure-function level rather than
through HTTP.
"""

import pytest
from django.core.management import call_command
from django.test import override_settings

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from monitoring.services import SupervisionVisitService
from projects.services import CommunityService
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory
from reporting import numeric_check
from reporting.enums import FactsState, ReportState
from reporting.facts import WeeklyFactsBuilder, diff_documents
from reporting.models import ImmutableFactsError, ReportFacts, ReportInstance
from reporting.services import ReportService

from .field_helpers import approved_activity_report

pytestmark = pytest.mark.django_db

PERIOD = ("2026-08-01", "2026-08-07")


@pytest.fixture(autouse=True)
def seeded_reporting_schemas(db):
    """Activity reports reach the Studio through the sync path, which validates
    them against the published `rep05_activity` schema."""
    call_command("seed_form_schemas", verbosity=0)


def _author():
    """A Programme-Manager-shaped user: authors reports and owns the monitoring
    tools the facts builder reads."""
    return user_with_permissions(
        Permission.MANAGE_REPORTS,
        Permission.APPROVE_REPORTS,
        Permission.MANAGE_MONITORING,
        Permission.EDIT_COMMUNITY_MAPPING,
        Permission.REVIEW_SUBMISSIONS,
    )


def _project_with_activity(user):
    """A project whose week has what a weekly rolls up (phase 38): one **approved**
    activity report filed from the field (3 participants: 2 women, 1 man with a
    disability; ₦50,000 budgeted, ₦42,000 spent) and a MON-02 visit carrying one
    feedback row and one challenge."""
    ward = WardFactory()
    project = ProjectFactory(name="Kano Polio Mobilization")
    community = make_community(project=project, ward=ward, settlement_name="Unguwar Rimi")
    approved_activity_report(project, community, title="Town announcement", nd_female=2, d_male=1, budgeted=50000, spent=42000)
    SupervisionVisitService.create(
        user,
        community.id,
        {
            "visit_date": "2026-08-05",
            "supervisors": "L. Ibrahim",
            "focus_areas": [
                {"area": "community_feedback_captured", "status": "done", "observations": "Community asked for earlier start times."},
                {"area": "challenges_encountered", "status": "not_done", "observations": "Rain stopped two sessions.", "follow_up_action": "Reschedule"},
            ],
        },
    )
    return project, community, None


def _build(user, project, *, scope=None):
    return WeeklyFactsBuilder.build(user, project_id=str(project.id), period_start=PERIOD[0], period_end=PERIOD[1], scope=scope or {})


def _create_report(user, project, **overrides):
    data = {"project": str(project.id), "period_start": PERIOD[0], "period_end": PERIOD[1], **overrides}
    result = ReportService.create_report(user, "weekly", data)
    assert result["success"], result
    return result["data"]


def _geo(user, project, community):
    row = next(c for c in CommunityService.list_communities(user, project_id=str(project.id))["data"] if c["id"] == str(community.id))
    return row["state"], row["lga"]


# --- Determinism (acceptance) ---------------------------------------------- #
def test_weekly_facts_document_is_deterministic():
    """Same inputs ⇒ same document. Nothing time-of-build may leak in: `built_at`
    lives on the row, never inside the document."""
    user = _author()
    project, _community, _ = _project_with_activity(user)

    first = _build(user, project)
    second = _build(user, project)

    assert first == second
    assert "built_at" not in first
    assert first["builder_version"] == "weekly.v2"


def test_weekly_facts_roll_up_the_weeks_approved_activity_reports():
    """The v2 document: the digest, the sums over it, the places it covers, and the
    MON-02 prose sources — and nothing from the campaign block that left in v2."""
    user = _author()
    project, community, _ = _project_with_activity(user)

    document = _build(user, project)

    assert document["sources"]["report_count"] == 1
    assert document["sources"]["reports_matched"] == 1
    assert document["sources"]["by_community"] == {"Unguwar Rimi": 1}
    assert document["sources"]["by_status"] == {"completed": 1}
    entry = document["reports"][0]
    assert (entry["template"], entry["source"], entry["community"], entry["activity"], entry["status"]) == ("activity", "field", "Unguwar Rimi", "Town announcement", "completed")
    assert entry["figures"]["gesi.total"] == 3
    assert entry["figures"]["budget.amount_spent"] == 42000
    assert entry["sections"]["results_accomplishments"].startswith("Every planned compound")
    assert entry["submitted_by"] == "Amina Yusuf"

    assert document["activities"]["count"] == 1 and document["activities"]["completed"] == 1
    row = document["activities"]["rows"][0]
    assert (row["activity"], row["community_name"], row["participants"], row["amount_spent"], row["submitted_by"]) == ("Town announcement", "Unguwar Rimi", 3, 42000, "Amina Yusuf")
    assert document["budget"] == {"amount_budgeted": 50000, "amount_spent": 42000, "variance": 8000}
    # GESI derived from the officer's 2×2, never from the attendance-derived by_sex.
    assert document["participants"] == {
        "total": 3,
        "by_sex": {"female": 2, "male": 1, "unspecified": 0},
        "special_need": 1,
        "without_special_need": 2,
        "matrix": {"non_disability": {"male": 0, "female": 2}, "disability": {"male": 1, "female": 0}},
    }
    assert document["locations_covered"]["names"] == ["Unguwar Rimi"]
    assert str(community.id) in {c["id"] for c in document["locations_covered"]["communities"]}
    assert document["coverage"] == {"communities_in_scope": 1, "communities_reporting": 1, "without_reports": []}
    assert [f["observations"] for f in document["feedback"]["rows"]] == ["Community asked for earlier start times."]
    assert document["challenges"]["count"] == 1
    assert {e["kind"] for e in document["evidence"]} == {"supervision_visit"}
    assert document["meta"] == {"approved_only": True, "sources": ["rep05", "mon02"], "notes": []}
    assert "targets" not in document and "achieved" not in document
    assert document["scope"]["label"] == "Whole project"


# --- Approved-only (acceptance) -------------------------------------------- #
def test_an_unreviewed_activity_report_is_absent_until_approved():
    """A filed-but-unreviewed activity report contributes nothing to the roll-up;
    approving it makes its figures appear (architecture §7.5, W-DASH-040)."""
    user = _author()
    project, community, _ = _project_with_activity(user)
    pending = approved_activity_report(project, community, title="Follow-up dialogue", start="2026-08-06", end="2026-08-06", nd_male=5, approve=False)
    assert pending.state == ReportState.IN_REVIEW

    before = _build(user, project)
    assert before["sources"]["report_count"] == 1
    assert before["participants"]["total"] == 3
    assert "Follow-up dialogue" not in [r["activity"] for r in before["reports"]]

    assert ReportService.approve(user, pending.id, template="activity")["success"]

    after = _build(user, project)
    assert after["sources"]["report_count"] == 2
    assert after["participants"]["total"] == 8
    assert after["participants"]["by_sex"]["male"] == 6


def test_a_web_authored_activity_report_counts_once_approved():
    """Source is provenance, not eligibility: an activity report typed in the Studio
    and approved rolls up like one filed from the field."""
    user = _author()
    project, community, _ = _project_with_activity(user)
    created = ReportService.create_report(
        user, "activity", {"project": str(project.id), "period_start": PERIOD[0], "period_end": PERIOD[1], "scope": {"activity_title": "Radio jingle", "community": str(community.id)}}
    )
    assert created["success"], created
    assert _build(user, project)["sources"]["report_count"] == 1  # drafting: not yet

    assert ReportService.submit_for_review(user, created["data"]["id"], template="activity")["success"]
    assert ReportService.approve(user, created["data"]["id"], template="activity")["success"]
    document = _build(user, project)
    assert document["sources"]["report_count"] == 2
    assert {(r["source"], r["activity"]) for r in document["reports"]} == {("field", "Town announcement"), ("web", "Radio jingle")}


# --- Scope (W-REP-012) ------------------------------------------------------ #
def _second_community(user, project):
    other = make_community(project=project, ward=WardFactory(), settlement_name="Sabon Gari")
    approved_activity_report(project, other, title="Second dialogue", start="2026-08-05", end="2026-08-05", nd_female=2, nd_male=1, d_female=1, status="ongoing")
    return other


def test_community_scope_narrows_every_figure_to_that_community():
    """The community-hub Reports tab pins the legacy `scope.community`; a chosen
    community list does the same. Either way the narrowed community's *real*
    figures come through — never the project's, never zeroes."""
    user = _author()
    project, community, _ = _project_with_activity(user)
    other = _second_community(user, project)

    whole = _build(user, project)
    assert whole["participants"]["total"] == 7  # 3 + 4 across both communities
    assert whole["locations_covered"]["names"] == ["Sabon Gari", "Unguwar Rimi"]
    assert whole["coverage"]["communities_in_scope"] == 2

    narrowed = _build(user, project, scope={"community": str(other.id)})
    assert narrowed["scope"]["community"] == str(other.id)
    assert narrowed["scope"]["communities"] == [str(other.id)]
    assert narrowed["locations_covered"]["names"] == ["Sabon Gari"]
    assert narrowed["participants"]["total"] == 4
    assert narrowed["participants"]["by_sex"] == {"female": 3, "male": 1, "unspecified": 0}
    assert narrowed["participants"]["special_need"] == 1
    assert narrowed["activities"]["by_status"] == {"ongoing": 1}
    # The other community's visit went with it.
    assert narrowed["feedback"]["count"] == 0
    assert narrowed["coverage"] == {"communities_in_scope": 1, "communities_reporting": 1, "without_reports": []}
    assert narrowed == _build(user, project, scope={"community": str(other.id)})  # determinism under a scope

    both = _build(user, project, scope={"communities": [str(community.id), str(other.id)]})
    assert both["participants"] == whole["participants"]
    assert both["scope"]["community"] is None


def test_lga_and_state_scopes_narrow_through_the_communities_geography():
    user = _author()
    project, community, _ = _project_with_activity(user)
    other = _second_community(user, project)
    state, lga = _geo(user, project, other)

    by_lga = _build(user, project, scope={"lga": lga})
    assert by_lga["locations_covered"]["names"] == ["Sabon Gari"]
    assert by_lga["scope"]["lga"] == lga and by_lga["scope"]["communities"] is None

    by_state = _build(user, project, scope={"state": state})
    assert [r["community"] for r in by_state["reports"]] == ["Sabon Gari"]
    assert by_state["coverage"]["communities_in_scope"] == 1


def test_a_community_in_scope_that_filed_nothing_is_named_in_coverage():
    user = _author()
    project, _community, _ = _project_with_activity(user)
    make_community(project=project, ward=WardFactory(), settlement_name="Kofar Mata")

    document = _build(user, project)
    assert document["coverage"] == {"communities_in_scope": 2, "communities_reporting": 1, "without_reports": ["Kofar Mata"]}


def test_an_officer_scope_keeps_only_that_officers_reports():
    user = _author()
    project, community, _ = _project_with_activity(user)  # filed by the default worker "Amina Yusuf"
    other_officer = user_with_permissions(Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING, first_name="Bala", last_name="Sule")
    approved_activity_report(project, community, filer=other_officer, title="Market outreach", start="2026-08-03", end="2026-08-03", nd_male=6)

    mine = _build(user, project, scope={"submitted_by": str(other_officer.pk)})
    assert [r["activity"] for r in mine["reports"]] == ["Market outreach"]
    assert mine["participants"]["total"] == 6
    # An officer has no "communities that should have reported".
    assert mine["coverage"] == {"communities_in_scope": 1, "communities_reporting": 1, "without_reports": []}
    assert _build(user, project)["sources"]["report_count"] == 2


def test_the_digest_is_budgeted_and_says_what_it_dropped():
    user = _author()
    project, _community, _ = _project_with_activity(user)
    _second_community(user, project)

    with override_settings(SYNTHESIS_MAX_REPORTS=1):
        document = _build(user, project)

    assert document["sources"]["report_count"] == 1
    assert document["sources"]["reports_matched"] == 2
    assert document["sources"]["reports_omitted"] == 1
    assert document["notes"]["truncated"]["reports_omitted"] == 1
    assert any("1 report omitted" in note for note in document["meta"]["notes"])
    # The sums are over what was digested — the document never claims more than it carries.
    assert document["participants"]["total"] == document["reports"][0]["figures"]["gesi.total"]


# --- Immutability + versioning (acceptance) -------------------------------- #
def test_report_facts_row_is_immutable():
    user = _author()
    project, _community, _day = _project_with_activity(user)
    report = _create_report(user, project)

    facts = ReportFacts.objects.get(report_id=report["id"], version=1)
    facts.document = {"tampered": True}
    with pytest.raises(ImmutableFactsError):
        facts.save()
    with pytest.raises(ImmutableFactsError):
        facts.delete()
    # Nothing was written.
    assert ReportFacts.objects.get(report_id=report["id"], version=1).document != {"tampered": True}


def test_regeneration_writes_version_two_with_a_computable_diff():
    user = _author()
    project, community, _day = _project_with_activity(user)
    report = _create_report(user, project)
    assert ReportInstance.objects.get(id=report["id"]).facts_state == FactsState.READY

    # A new activity report is approved mid-edit, then facts are regenerated.
    approved_activity_report(project, community, title="Follow-up dialogue", start="2026-08-06", end="2026-08-06", nd_female=1)
    ReportService.run_facts_build(report["id"])

    instance = ReportInstance.objects.get(id=report["id"])
    assert instance.current_facts_version == 2
    assert ReportFacts.objects.filter(report_id=instance.id).count() == 2

    diff = ReportService.facts_diff(user, instance.id, template="weekly")
    assert diff["success"], diff
    assert (diff["data"]["from_version"], diff["data"]["to_version"]) == (1, 2)
    changed = {row["path"]: (row["from"], row["to"]) for row in diff["data"]["changed"]}
    assert changed["participants.total"] == (3, 4)
    # The prefilled elements the regeneration moved are called out for highlighting.
    assert "participants.total" in diff["data"]["affected_prefill_paths"]


def test_facts_diff_needs_a_built_version():
    user = _author()
    project, _community, _day = _project_with_activity(user)
    report = ReportInstance.objects.create(template="weekly", project_id=project.id, period_start=PERIOD[0], period_end=PERIOD[1], created_by=user)
    result = ReportService.facts_diff(user, report.id, template="weekly")
    assert result["error_code"] == "NOT_FOUND"


def test_diff_documents_reports_additions_removals_and_changes():
    before = {"a": 1, "b": {"c": 2}, "gone": "x"}
    after = {"a": 1, "b": {"c": 3}, "new": True}
    diff = diff_documents(before, after)
    assert diff["changed"] == [{"path": "b.c", "from": 2, "to": 3}]
    assert diff["added"] == [{"path": "new", "value": True}]
    assert diff["removed"] == [{"path": "gone", "value": "x"}]
    assert diff["changed_paths"] == ["b.c", "gone", "new"]


# --- Numeric post-check canonicalization (W-REP-003) ----------------------- #
@pytest.mark.parametrize(
    ("token", "expected"),
    [("1,234", "1234"), ("1234.0", "1234"), ("12.50%", "12.5"), ("08", "8"), ("0.875", "0.875"), ("not-a-number", None)],
)
def test_canonical_numerals(token, expected):
    assert numeric_check.canonical(token) == expected


def test_facts_numerals_ground_dates_and_percent_forms():
    allowed = numeric_check.facts_numerals({"period_start": "2026-08-03", "coverage_rate": 0.875, "households": 1234})
    # A date in facts grounds its parts, so "3 August 2026" in prose is not flagged.
    assert {"2026", "8", "3"} <= allowed
    # A rate grounds both its fraction and its percentage rendering.
    assert {"0.875", "87.5"} <= allowed
    assert "1234" in allowed


def test_facts_numerals_ignore_schema_keys():
    """A key like `months_0_11` is schema, not a fact — it must not ground 0 or 11."""
    allowed = numeric_check.facts_numerals({"months_0_11": 4})
    assert allowed == {"4"}


def test_identifiers_in_the_facts_document_ground_nothing():
    """A UUID is identity, not quantity (W-REP-003).

    Every id and scope reference in a facts document is a UUID, and its digit runs
    are arbitrary: two of them used to ground seventeen numerals, so whether a
    fabricated figure in prose got flagged depended on the random ids of the run.
    That made the guardrail a coin toss and the suite order-dependent.
    """
    document = {"scope": {"project": "019f91a3-9099-7fc3-871f-8dd3e3b79735", "community": "019fa355-c514-79e0-bd27-1d5a47c0a6ee"}}
    allowed = numeric_check.facts_numerals(document)

    assert allowed == set()
    # And the numeral a UUID fragment used to license is still flagged in prose.
    assert [f["canonical"] for f in numeric_check.check_text("We reached 9099 households.", allowed)] == ["9099"]


def test_digits_touching_letters_are_codes_not_figures():
    """`T-11` is a team code and `COVID19` a name; neither states a quantity."""
    allowed = numeric_check.facts_numerals({"team": "T11", "note": "COVID19 campaign", "landmark": "Block 7 mosque"})

    assert "19" not in allowed  # from COVID19
    assert "11" not in allowed  # from T11
    assert "7" in allowed  # a standalone number still grounds


def test_real_figures_still_ground_after_tightening():
    """The intended leniency survives: dates, rates and plain numbers all ground."""
    allowed = numeric_check.facts_numerals({"day": "2026-08-03", "coverage_rate": 0.125, "households": 42, "team": "T-11"})

    assert {"2026", "8", "3"} <= allowed  # the date's parts
    assert {"0.125", "12.5"} <= allowed  # the rate and its percent form
    assert "42" in allowed
    assert "11" in allowed  # hyphen-separated, so not letter-adjacent


def test_check_text_flags_only_ungrounded_numerals():
    allowed = {"40", "1234"}
    flags = numeric_check.check_text("We planned 40 households, reached 1,234 people and lost 7 days.", allowed)
    assert [f["canonical"] for f in flags] == ["7"]
    assert "lost 7 days" in flags[0]["snippet"]
    assert flags[0]["status"] == "open"


def test_check_text_ignores_numbers_inside_markup():
    flags = numeric_check.check_text('<h2 class="x2">Week summary</h2>', {"1"})
    assert flags == []
