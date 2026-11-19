"""
MON-04 path (c) — AI Tier B paper digitization (W-MON04-100/110, FR-W-062, SAD §13).

The feature's whole safety argument is that a model is bracketed by deterministic
validators on one side and a mandatory human review on the other (P-ADR-007), so that
is what these tests are about. Three claims carry it:

  * flags fire on the things a rule can catch, and only those things;
  * the commit is refused by the *server* until the reviewer has been down the sheet —
    including the cell the model got wrong at high confidence, which no flag marks;
  * what comes out is an ordinary AttendanceSession. Everything downstream works
    because it is the same table, not because three call sites learned about paper.

The extraction itself is stubbed against a pinned synthetic response
(`golden/attendance_extraction/simulated_extraction.json`) — CI must never need a GPU.
"""

import json
from pathlib import Path

import pytest
from django.test import override_settings

from ai_gateway.tests.factories import StubVisionClient, sheet_image_bytes
from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from media_svc.tests.factories import MediaObjectFactory
from monitoring.enums import ExtractFlagCode, ExtractState
from monitoring.services import AttendanceExtractService, AttendanceService, MonitoringFactsService
from projects.tests.factories import ProjectFactory, make_community

pytestmark = pytest.mark.django_db

TIER_B = override_settings(AI_TIER="b", AI_TEXT_MODEL="stub-model:7b", AI_VISION_MODEL="stub-vlm:7b")

GOLDEN = json.loads((Path(__file__).parent / "golden" / "attendance_extraction" / "simulated_extraction.json").read_text())


@pytest.fixture(autouse=True)
def extraction_runs_inline(monkeypatch):
    """No broker, no MinIO, no model: the pipeline runs end-to-end in-process against
    the pinned response, so what is under test is the platform's half of it."""
    from ai_gateway import tasks
    from ai_gateway.services import AIGatewayService

    monkeypatch.setattr(tasks.run_extract_job, "delay", lambda job_id: AIGatewayService.run_extract_job(job_id))
    monkeypatch.setattr("media_svc.services.MediaService.read_bytes", staticmethod(lambda media_id: sheet_image_bytes((600, 800))))


@pytest.fixture
def vlm(monkeypatch):
    client = StubVisionClient(GOLDEN)
    monkeypatch.setattr("ai_gateway.services.build_vision_client", lambda: client)
    return client


def _reviewer(email="reviewer@test.local"):
    return user_with_permissions(Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING, email=email)


def _photo(user):
    return MediaObjectFactory(created_by=user)


def _request_extract(user, community=None, project=None):
    return AttendanceExtractService.request(
        user,
        {
            "source_image": str(_photo(user).id),
            "community": str(community.id) if community else None,
            "project": str(project.id) if project else None,
            "activity_title": "Ward stakeholder dialogue",
            "activity_location": "Gwarzo ward centre",
            "activity_start": "2026-09-10",
        },
    )


def _rows_payload(extract: dict, edits: dict = None) -> list:
    """The full row list the review screen posts back, with optional `{row_index:
    {column: value}}` corrections applied."""
    edits = edits or {}
    payload = []
    for row in extract["rows"]:
        values = {column: cell.get("value") for column, cell in row["cells"].items()}
        values.update(edits.get(row["index"], {}))
        payload.append({"row_id": row["row_id"], "values": values})
    return payload


def _review_everything(user, extract: dict, edits: dict = None) -> dict:
    """What a reviewer who went down the whole sheet leaves behind."""
    return AttendanceExtractService.save_review(
        user,
        extract["id"],
        {
            "rows": _rows_payload(extract, edits),
            "visited_rows": [row["row_id"] for row in extract["rows"]],
            "visited_flags": [flag["id"] for flag in extract["flags"]],
        },
    )["data"]


def _codes(extract: dict) -> list:
    return sorted({flag["code"] for flag in extract["flags"]})


# --------------------------------------------------------------------------- #
# Validators — the deterministic half (SAD §13.3)
# --------------------------------------------------------------------------- #
@TIER_B
def test_validators_flag_row_count_bad_phone_duplicates_and_missing_names(vlm):
    """The pinned synthetic sheet, and exactly what each rule is supposed to catch.

    Note what is *not* flagged: row 2's 'Ibrahin' (a misread at 0.88) has no flag at
    all. That is the honest state of the art, and it is why the commit lock below is a
    full-sheet review rather than a flag count.
    """
    reviewer = _reviewer()

    extract = _request_extract(reviewer)["data"]

    assert extract["state"] == ExtractState.READY_FOR_REVIEW
    assert extract["row_count"] == 6
    assert _codes(extract) == sorted(
        [
            ExtractFlagCode.ROW_COUNT_MISMATCH,  # sheet says 7, six rows transcribed
            ExtractFlagCode.INVALID_NG_PHONE,  # row 3: a 10-digit number — the *page* is wrong
            ExtractFlagCode.DUPLICATE_IN_SESSION,  # row 4 repeats row 1's name + phone
            ExtractFlagCode.MISSING_REQUIRED,  # row 5: illegible name returned as null
            ExtractFlagCode.LOW_CONFIDENCE,  # row 6: 'Sec.' at 0.41, signature at 0.74
        ]
    )
    # Nothing on the 0.88 misread, and nothing on the row that carries it.
    assert not [flag for flag in extract["flags"] if flag["row_index"] == 1]


@TIER_B
def test_the_source_error_survives_transcription_verbatim(vlm):
    """Row 3's phone is ten digits on the paper. The model copied it correctly and the
    regex — not the model — is what notices (SAD §13.3)."""
    extract = _request_extract(_reviewer())["data"]

    assert extract["rows"][2]["cells"]["phone"]["value"] == "0803456789"
    flag = next(f for f in extract["flags"] if f["code"] == ExtractFlagCode.INVALID_NG_PHONE)
    assert flag["row_index"] == 2 and flag["column"] == "phone"


@TIER_B
def test_a_flag_visit_survives_an_unrelated_correction(vlm):
    """Every save re-runs every rule, so flag identity is keyed by row id, not row
    position. A reviewer who visited a cell and then fixed a different row has still
    visited it."""
    reviewer = _reviewer()
    extract = _request_extract(reviewer)["data"]
    phone_flag = next(f for f in extract["flags"] if f["code"] == ExtractFlagCode.INVALID_NG_PHONE)

    after = AttendanceExtractService.save_review(reviewer, extract["id"], {"rows": _rows_payload(extract), "visited_flags": [phone_flag["id"]]})["data"]
    after = AttendanceExtractService.save_review(reviewer, extract["id"], {"rows": _rows_payload(after, {5: {"designation": "Secretary"}})})["data"]

    assert next(f for f in after["flags"] if f["id"] == phone_flag["id"])["visited_at"]


@TIER_B
def test_correcting_a_cell_clears_its_low_confidence_highlight(vlm):
    """A human typed it, so the model's confidence no longer describes it. Leaving the
    highlight would train the reviewer to ignore highlights."""
    reviewer = _reviewer()
    extract = _request_extract(reviewer)["data"]

    after = AttendanceExtractService.save_review(reviewer, extract["id"], {"rows": _rows_payload(extract, {5: {"designation": "Secretary"}})})["data"]

    assert not [f for f in after["flags"] if f["code"] == ExtractFlagCode.LOW_CONFIDENCE and f["row_index"] == 5 and f["column"] == "designation"]


# --------------------------------------------------------------------------- #
# The commit lock — the human half (P-ADR-007)
# --------------------------------------------------------------------------- #
@TIER_B
def test_commit_is_refused_while_anything_is_unvisited_and_unlocks_when_nothing_is(vlm):
    reviewer = _reviewer()
    extract = _request_extract(reviewer)["data"]
    # The illegible name must be typed before anything can commit — see the next test.
    extract = AttendanceExtractService.save_review(reviewer, extract["id"], {"rows": _rows_payload(extract, {4: {"full_name": "Sani Abubakar"}})})["data"]

    refused = AttendanceExtractService.commit(reviewer, extract["id"])
    assert (refused["success"], refused["error_code"]) == (False, "REVIEW_INCOMPLETE")
    assert refused["data"]["unvisited_rows"] and refused["data"]["unvisited_flags"]
    assert extract["can_commit"] is False

    reviewed = _review_everything(reviewer, extract)
    assert reviewed["can_commit"] is True
    assert AttendanceExtractService.commit(reviewer, extract["id"])["success"] is True


@TIER_B
def test_visiting_every_flag_is_not_enough_while_a_row_is_unread(vlm):
    """The lock is a *sheet* review, not a flag queue. Row 2's confident misread has no
    flag, so a flag-only lock would wave it through — which is precisely the failure the
    prototype found."""
    reviewer = _reviewer()
    extract = _request_extract(reviewer)["data"]
    extract = AttendanceExtractService.save_review(reviewer, extract["id"], {"rows": _rows_payload(extract, {4: {"full_name": "Sani Abubakar"}})})["data"]

    flags_only = AttendanceExtractService.save_review(
        reviewer,
        extract["id"],
        {"rows": _rows_payload(extract), "visited_flags": [flag["id"] for flag in extract["flags"]]},
    )["data"]

    assert flags_only["unvisited_flag_count"] == 0
    assert flags_only["unvisited_row_count"] > 0
    result = AttendanceExtractService.commit(reviewer, extract["id"])
    assert (result["success"], result["error_code"]) == (False, "REVIEW_INCOMPLETE")


@TIER_B
def test_a_wrong_but_confident_cell_commits_only_after_the_reviewer_visits_its_row(vlm):
    """Confidence never gates — in both directions. The 0.88 misread is not blocked by
    a threshold, and it is not waved through either: it commits as read once a human
    has looked at the row, and the row is what they had to look at."""
    reviewer = _reviewer()
    extract = _request_extract(reviewer)["data"]
    extract = AttendanceExtractService.save_review(reviewer, extract["id"], {"rows": _rows_payload(extract, {4: {"full_name": "Sani Abubakar"}})})["data"]
    misread_row = extract["rows"][1]["row_id"]

    # Everything except the row carrying the misread.
    partial = AttendanceExtractService.save_review(
        reviewer,
        extract["id"],
        {
            "rows": _rows_payload(extract),
            "visited_rows": [row["row_id"] for row in extract["rows"] if row["row_id"] != misread_row],
            "visited_flags": [flag["id"] for flag in extract["flags"]],
        },
    )["data"]
    blocked = AttendanceExtractService.commit(reviewer, extract["id"])
    assert (blocked["success"], blocked["data"]["unvisited_rows"]) == (False, [misread_row])

    # The reviewer opens that row and corrects it — the only thing that could have.
    corrected = AttendanceExtractService.save_review(reviewer, partial["id"], {"rows": _rows_payload(partial, {1: {"full_name": "Ibrahim Musa"}})})["data"]
    committed = AttendanceExtractService.commit(reviewer, corrected["id"])

    assert committed["success"] is True
    names = [row["full_name"] for row in committed["data"]["session"]["attendees"]]
    assert "Ibrahim Musa" in names and "Ibrahin Musa" not in names
    assert {"row": 1, "column": "full_name", "from": "Ibrahin Musa", "to": "Ibrahim Musa"} in committed["data"]["extract"]["commit_diff"]["changes"]


@TIER_B
def test_a_row_with_no_name_blocks_the_commit_until_it_is_typed(vlm):
    """A deterministic data rule, not a judgement about the reading: a nameless
    attendee is not a record, and no amount of reviewing makes it one."""
    reviewer = _reviewer()
    extract = _request_extract(reviewer)["data"]
    reviewed = _review_everything(reviewer, extract)

    refused = AttendanceExtractService.commit(reviewer, reviewed["id"])
    assert (refused["success"], refused["error_code"]) == (False, "VALIDATION_ERROR")
    assert "no name" in refused["message"]

    typed = _review_everything(reviewer, reviewed, edits={4: {"full_name": "Sani Abubakar"}})
    assert AttendanceExtractService.commit(reviewer, typed["id"])["success"] is True


@TIER_B
def test_a_reviewer_may_delete_an_invented_row_and_add_a_missed_one(vlm):
    """The row-count validator exists because rows go missing and rows get invented, so
    the review has to be able to answer both. Rows are posted as the whole list: an
    omitted row_id deletes, a missing row_id inserts."""
    reviewer = _reviewer()
    extract = _request_extract(reviewer)["data"]

    rows = _rows_payload(extract, {4: {"full_name": "Sani Abubakar"}})
    rows = [row for row in rows if row["row_id"] != extract["rows"][3]["row_id"]]  # the duplicate
    rows.append({"values": {"full_name": "Zainab Idris", "sex": "F", "phone": "08039876543"}})
    edited = AttendanceExtractService.save_review(reviewer, extract["id"], {"rows": rows})["data"]

    assert edited["row_count"] == 6
    assert [row["cells"]["full_name"]["value"] for row in edited["rows"]][-1] == "Zainab Idris"
    # Six rows against a stated seven still disagrees, and the duplicate is gone.
    assert ExtractFlagCode.DUPLICATE_IN_SESSION not in _codes(edited)
    assert ExtractFlagCode.ROW_COUNT_MISMATCH in _codes(edited)


@TIER_B
def test_the_commit_diff_records_what_the_human_changed(vlm):
    """The feature's own accuracy measurement, kept per sheet — the only way the SAD
    §13.1 "70–85% on real sheets" estimate ever becomes a number."""
    reviewer = _reviewer()
    extract = _request_extract(reviewer)["data"]
    reviewed = _review_everything(reviewer, extract, edits={4: {"full_name": "Sani Abubakar"}, 1: {"full_name": "Ibrahim Musa"}})

    diff = AttendanceExtractService.commit(reviewer, reviewed["id"])["data"]["extract"]["commit_diff"]

    assert diff["rows_committed"] == 6
    assert diff["cells_edited"] == 2
    assert {change["column"] for change in diff["changes"]} == {"full_name"}


@TIER_B
def test_a_committed_extract_cannot_be_committed_or_edited_again(vlm):
    reviewer = _reviewer()
    extract = _review_everything(reviewer, _request_extract(reviewer)["data"], edits={4: {"full_name": "Sani Abubakar"}})
    AttendanceExtractService.commit(reviewer, extract["id"])

    assert AttendanceExtractService.commit(reviewer, extract["id"])["error_code"] == "INVALID_TRANSITION"
    assert AttendanceExtractService.save_review(reviewer, extract["id"], {"rows": []})["error_code"] == "INVALID_TRANSITION"


@TIER_B
def test_digitization_requires_manage_monitoring(vlm):
    plain = UserFactory()
    reviewer = _reviewer()
    extract = _request_extract(reviewer)["data"]

    assert _request_extract(plain)["error_code"] == "FORBIDDEN"
    assert AttendanceExtractService.save_review(plain, extract["id"], {"rows": []})["error_code"] == "FORBIDDEN"
    assert AttendanceExtractService.commit(plain, extract["id"])["error_code"] == "FORBIDDEN"


# --------------------------------------------------------------------------- #
# What comes out is an ordinary session (W-MON04-100/120)
# --------------------------------------------------------------------------- #
@TIER_B
def test_the_committed_session_is_downstream_indistinguishable_from_digital_capture(vlm):
    """MOV evidence and GESI facts work on a paper-sourced session — because commit
    goes through `AttendanceService.create`, so downstream is reading the same table it
    always was. Only `source` and the provenance differ. (REP-03 payment prefill is the
    same claim one layer up, and is asserted in reporting's payments suite: monitoring
    may not import reporting, W-BE-001.)"""
    reviewer = _reviewer()
    project = ProjectFactory(name="Kano Measles Campaign")
    community = make_community(project=project, settlement_name="Unguwar Rimi")

    extract = _request_extract(reviewer, community=community, project=project)["data"]
    reviewed = _review_everything(reviewer, extract, edits={4: {"full_name": "Sani Abubakar"}})
    committed = AttendanceExtractService.commit(reviewer, reviewed["id"])["data"]
    session_id = committed["session"]["id"]

    # 1. It is a session, with the paper provenance on it and the extract linked back.
    session = AttendanceService.get_session(reviewer, session_id)["data"]
    assert session["source"] == "paper_extraction"
    assert committed["extract"]["committed_session"] == session_id
    assert session["attendee_count"] == 6

    # 2. MOV evidence picker (W-MON04-120).
    assert session_id in [s["id"] for s in AttendanceService.committed_for_community(reviewer, community.id)["data"]]

    # 3. GESI facts — the sex cells transcribed as "F"/"Female"/"M" land as codes.
    facts = MonitoringFactsService.attendance_facts(reviewer, project.id, "2026-09-01", "2026-09-30")
    assert facts["total"] == 6
    assert facts["by_sex"] == {"female": 3, "male": 3, "unspecified": 0}
    assert facts["special_need"] == 1


@TIER_B
def test_the_transcription_keeps_the_page_wording_while_the_record_gets_the_code(vlm):
    """"F", "Female" and "M" stay on the extract so the reviewer compares like with
    like against the photograph; the AttendanceRow gets the option code every other
    capture path writes. Anything unrecognized commits blank rather than guessed."""
    reviewer = _reviewer()
    extract = _request_extract(reviewer)["data"]
    reviewed = _review_everything(reviewer, extract, edits={4: {"full_name": "Sani Abubakar", "sex": "unclear"}})

    committed = AttendanceExtractService.commit(reviewer, reviewed["id"])["data"]

    assert committed["extract"]["rows"][2]["cells"]["sex"]["value"] == "Female"
    assert [row["sex"] for row in committed["session"]["attendees"]] == ["female", "male", "female", "female", "", "male"]


# --------------------------------------------------------------------------- #
# Rejection, failure, and the tier being off
# --------------------------------------------------------------------------- #
@TIER_B
def test_rejecting_an_unusable_photo_creates_no_session_and_keeps_the_reason(vlm):
    reviewer = _reviewer()
    extract = _request_extract(reviewer)["data"]

    rejected = AttendanceExtractService.reject(reviewer, extract["id"], "The right-hand column is out of frame — re-photograph the whole sheet.")["data"]

    assert rejected["state"] == ExtractState.REJECTED
    assert "out of frame" in rejected["rejection_reason"]
    assert rejected["committed_session"] is None
    assert AttendanceService.list_sessions(reviewer)["data"] == []
    # It stays on the requester's list, which is what tells them to re-photograph.
    assert extract["id"] in [e["id"] for e in AttendanceExtractService.list_extracts(reviewer)["data"]]


@TIER_B
def test_the_list_reflects_a_job_that_finished_after_the_request_returned(vlm, monkeypatch):
    """The list is where somebody waits, so it collects too.

    Landing the transcription only on the detail read leaves a finished — or failed — job
    showing "reading…" in the list indefinitely, and the only way to find out is to open a
    sheet that looks unfinished. Observed against a live model: a job that failed after
    194 s still read as in-progress in the list.
    """
    from monitoring.enums import ExtractPageState
    from monitoring.models import AttendanceExtract, AttendanceExtractPage

    reviewer = _reviewer()
    extract = _request_extract(reviewer)["data"]
    # Rewind to the state the rows are in while a worker is still busy. Since phase 41
    # that includes the **page**: the job lives on the page, so an extract rewound
    # without it has nothing outstanding to collect.
    AttendanceExtract.objects.filter(id=extract["id"]).update(state=ExtractState.EXTRACTING, cells=[], flags=[])
    AttendanceExtractPage.objects.filter(extract_id=extract["id"]).update(state=ExtractPageState.EXTRACTING)

    listed = next(item for item in AttendanceExtractService.list_extracts(reviewer)["data"] if item["id"] == extract["id"])

    assert listed["state"] == ExtractState.READY_FOR_REVIEW
    assert listed["row_count"] == 6
    # Provenance came off the gateway job as part of collecting, without this module
    # reaching into ai_gateway's models to look (W-BE-001).
    assert listed["model_tag"] == "stub-vlm:7b"


@TIER_B
def test_a_failed_extraction_is_a_visible_state_not_a_lost_sheet(monkeypatch):
    # Via the service layer: `ai_gateway.client` is the gateway's alone, and the
    # import-linter contract applies to a test in another module too.
    from ai_gateway.services import InferenceError

    monkeypatch.setattr("ai_gateway.services.build_vision_client", lambda: StubVisionClient(raises=InferenceError("Could not reach the inference server.")))
    reviewer = _reviewer()

    extract = _request_extract(reviewer)["data"]

    assert extract["state"] == ExtractState.FAILED
    assert "inference server" in extract["error"]
    assert AttendanceExtractService.commit(reviewer, extract["id"])["error_code"] == "INVALID_TRANSITION"


@override_settings(AI_TIER="none")
def test_with_the_tier_off_the_paper_path_is_unavailable_and_digital_capture_is_untouched():
    """Graceful degradation (W-MON04-110): one endpoint answers 503, and the two
    digital paths do not know the difference."""
    reviewer = _reviewer()
    community = make_community()

    refused = _request_extract(reviewer, community=community)
    assert (refused["success"], refused["error_code"]) == (False, "SERVICE_UNAVAILABLE")

    typed = AttendanceService.create(
        reviewer,
        {"community": str(community.id), "activity_title": "Community dialogue", "attendees": [{"full_name": "Aisha Bello", "phone": "08031234567", "sex": "female"}]},
    )
    assert typed["success"] and typed["data"]["attendee_count"] == 1
    assert AttendanceExtractService.list_extracts(reviewer)["data"] == []


@TIER_B
def test_the_commit_lock_is_a_409_over_http_not_a_disabled_button(vlm, api_client):
    """The frontend disables the button; this is what makes that a courtesy rather than
    the control (W-SYS-002 — enforcement is server-side, always)."""
    reviewer = _reviewer()
    api_client.force_authenticate(user=reviewer)
    extract = _request_extract(reviewer)["data"]
    extract = AttendanceExtractService.save_review(reviewer, extract["id"], {"rows": _rows_payload(extract, {4: {"full_name": "Sani Abubakar"}})})["data"]

    response = api_client.post(f"/api/v1/attendance-extracts/{extract['id']}/commit")

    assert response.status_code == 409
    assert response.json()["error_code"] == "REVIEW_INCOMPLETE"


@override_settings(AI_TIER="none")
def test_the_extract_endpoint_answers_503_with_the_tier_off(api_client):
    reviewer = _reviewer()
    api_client.force_authenticate(user=reviewer)

    response = api_client.post(
        "/api/v1/attendance-extracts",
        {"source_image": str(_photo(reviewer).id), "activity_title": "Ward stakeholder dialogue"},
        format="json",
    )

    assert response.status_code == 503
    assert response.json()["error_code"] == "SERVICE_UNAVAILABLE"


@TIER_B
def test_an_extract_already_transcribed_stays_committable_if_the_tier_is_turned_off(vlm):
    """Disabling the tier removes the *offer*, not a sheet a human already transcribed.
    Stranding it would lose real work for a configuration change."""
    reviewer = _reviewer()
    extract = _review_everything(reviewer, _request_extract(reviewer)["data"], edits={4: {"full_name": "Sani Abubakar"}})

    with override_settings(AI_TIER="none"):
        assert AttendanceExtractService.commit(reviewer, extract["id"])["success"] is True
