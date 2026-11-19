"""
MON-04 path (c), phase 41 — a photographed sheet is a **bundle of pages**.

The evidence that forced this is a real form: `1.1.9 Dambam WDC Deployment payment
Form`, 160 payees over sixteen continuation sheets for one activity, the header
re-copied by hand on every page and `S/No` running unbroken 1 → 160. Before phase 41
that bundle could only arrive as sixteen extracts, which meant sixteen
`AttendanceSession` rows for one two-day deployment — a `session_count` of 16 in
REP-05, sixteen rosters of ten, and a duplicate-attendee check that never once looked
across a page break.

So four claims carry this file:

  * a bundle is **one** record. N photographs → one extract → one review → one session;
  * the checks that matter **span pages**: a duplicate on sheet 1 and sheet 5, and a
    serial-number gap where a page went missing;
  * a page is the unit of repair. Re-photograph page 2 of three and page 2's rows are
    re-read while the reviewer's work on pages 1 and 3 survives intact;
  * **nothing that used to work stopped working.** A handset still sending one
    `source_image` parks exactly as it did.
"""

import pytest
from django.test import override_settings

from ai_gateway.tests.factories import StubClient, sheet_image_bytes
from identity.enums import Permission
from identity.services import assign_geo_scope
from identity.tests.factories import user_with_permissions
from media_svc.tests.factories import MediaObjectFactory
from monitoring.enums import ExtractFlagCode, ExtractPageState, ExtractState
from monitoring.services import AttendanceExtractService, AttendanceService
from projects.tests.factories import make_community
from refdata.tests.factories import WardFactory  # noqa: F401  (kept for scope helpers)

pytestmark = pytest.mark.django_db

TIER_B = override_settings(AI_TIER="b", AI_TEXT_MODEL="stub-model:7b", AI_VISION_MODEL="stub-vlm:7b")


class PagedVisionClient(StubClient):
    """One authored response **per call**, because a bundle is one job per page.

    The shipped `StubVisionClient` answers every call with the same payload, which is
    right for a single sheet and wrong here — sixteen identical pages would test
    nothing about merging, ordering or the sequence validators. This hands out the
    queue in order and keeps count, so a test can assert that sixteen pages meant
    sixteen reads.
    """

    def __init__(self, payloads: list):
        super().__init__(available=True)
        self.payloads = list(payloads)
        self.served = 0

    def extract_json(self, *, system: str, prompt: str, images, max_tokens: int = 4096, context_tokens: int = 12288):
        self.calls.append({"system": system, "prompt": prompt, "images": list(images)})
        payload = self.payloads[min(self.served, len(self.payloads) - 1)]
        self.served += 1
        usage = {"prompt_tokens": 1400, "answer_tokens": 900, "context_tokens": context_tokens, "max_answer_tokens": max_tokens, "done_reason": "stop", "seconds": 0.0, "headroom_tokens": 0}
        return payload, usage


def _page(rows: list, header: dict = None) -> dict:
    """One page's authored response. `rows` is `[(s_no, name, phone)]`."""
    return {
        "header": header or {},
        "rows": [
            {
                "index": index,
                "cells": {
                    "s_no": {"value": s_no, "confidence": 1.0},
                    "full_name": {"value": name, "confidence": 1.0},
                    "sex": {"value": "M", "confidence": 1.0},
                    "phone": {"value": phone, "confidence": 1.0},
                    "signature_present": {"value": True, "confidence": 1.0},
                },
            }
            for index, (s_no, name, phone) in enumerate(rows)
        ],
    }


# Three pages of a register, serials running 1 → 6 across them. Deliberately not
# ten rows a page: the shape is what is under test, not the row count.
PAGE_1 = _page([(1, "Aisha Bello", "08031234567"), (2, "Musa Yusuf", "08039876543")])
PAGE_2 = _page([(3, "Hauwa Sani", "08031112222"), (4, "Ibrahim Sule", "08037778888")])
PAGE_3 = _page([(5, "Fatima Garba", "08034445555"), (6, "Sani Bala", "08036667777")])


@pytest.fixture(autouse=True)
def extraction_runs_inline(monkeypatch):
    from ai_gateway import tasks
    from ai_gateway.services import AIGatewayService

    monkeypatch.setattr(tasks.run_extract_job, "delay", lambda job_id: AIGatewayService.run_extract_job(job_id))
    monkeypatch.setattr("media_svc.services.MediaService.read_bytes", staticmethod(lambda media_id: sheet_image_bytes((600, 800))))


@pytest.fixture
def paged(monkeypatch):
    def build(payloads: list) -> PagedVisionClient:
        client = PagedVisionClient(payloads)
        monkeypatch.setattr("ai_gateway.services.build_vision_client", lambda: client)
        return client

    return build


def _reviewer(email="reviewer@test.local"):
    return user_with_permissions(Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING, email=email)


def _officer(email="officer@test.local"):
    """A field officer holds no monitoring permission — that is the point."""
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, email=email)


def _officer_in(community, email="officer@test.local"):
    officer = _officer(email)
    assign_geo_scope(officer, ward_id=community.ward_id)
    return officer


def _photos(user, count: int) -> list:
    return [str(MediaObjectFactory(created_by=user).id) for _ in range(count)]


def _bundle(user, images: list, community=None) -> dict:
    """A reviewer uploading a bundle and asking for it to be read."""
    return AttendanceExtractService.request(
        user,
        {
            "source_images": images,
            "community": str(community.id) if community else None,
            "activity_title": "Deployment of WDC",
            "activity_location": "At their wards",
            "activity_start": "2026-09-10",
        },
    )


def _review_everything(user, extract: dict) -> dict:
    return AttendanceExtractService.save_review(
        user,
        extract["id"],
        {
            "rows": [{"row_id": row["row_id"], "values": {column: cell.get("value") for column, cell in row["cells"].items()}} for row in extract["rows"]],
            "visited_rows": [row["row_id"] for row in extract["rows"]],
            "visited_flags": [flag["id"] for flag in extract["flags"]],
        },
    )["data"]


def _codes(extract: dict) -> list:
    return sorted({flag["code"] for flag in extract["flags"]})


# --------------------------------------------------------------------------- #
# One bundle, one record
# --------------------------------------------------------------------------- #
@TIER_B
def test_a_three_page_bundle_is_one_extract_read_page_by_page(paged):
    """The claim the phase exists for, at its smallest.

    Three photographs of one register produce one extract with three pages, **three**
    vision jobs, and one merged grid whose rows run in page order. The alternative —
    three extracts — is what produced three sessions for one activity.
    """
    reviewer = _reviewer()
    client = paged([PAGE_1, PAGE_2, PAGE_3])
    extract = _bundle(reviewer, _photos(reviewer, 3))["data"]

    assert extract["page_count"] == 3
    assert [page["page_number"] for page in extract["pages"]] == [1, 2, 3]
    # One read per page, not one read for the bundle: 160 rows in a single strict-JSON
    # response is the request most likely to come back truncated.
    assert client.served == 3
    assert extract["state"] == ExtractState.READY_FOR_REVIEW
    assert extract["row_count"] == 6
    # The bundle reads front to back, and `index` is the bundle's position — so the
    # sixth row says 6 rather than restarting at 1 on every page.
    assert [row["index"] for row in extract["rows"]] == [0, 1, 2, 3, 4, 5]
    assert [row["page_number"] for row in extract["rows"]] == [1, 1, 2, 2, 3, 3]
    assert [row["cells"]["full_name"]["value"] for row in extract["rows"]] == ["Aisha Bello", "Musa Yusuf", "Hauwa Sani", "Ibrahim Sule", "Fatima Garba", "Sani Bala"]
    # Every page is accounted for, and each says how much of the grid came off it.
    assert [(page["state"], page["row_count"]) for page in extract["pages"]] == [(ExtractPageState.EXTRACTED, 2)] * 3


@TIER_B
def test_the_bundle_commits_to_one_session_with_every_page_s_attendees(paged):
    """Six attendees over three sheets become **one** session of six.

    This is the number REP-05 reads. Three sessions of two would report three sessions
    for one activity and print three rosters, which is the defect phase 41 fixes.
    """
    reviewer = _reviewer()
    community = make_community(settlement_name="Dambam A")
    paged([PAGE_1, PAGE_2, PAGE_3])
    extract = _bundle(reviewer, _photos(reviewer, 3), community=community)["data"]
    reviewed = _review_everything(reviewer, extract)

    assert reviewed["can_commit"] is True
    committed = AttendanceExtractService.commit(reviewer, extract["id"])
    assert committed["success"], committed["message"]

    sessions = AttendanceService.list_sessions(reviewer)["data"]
    assert len(sessions) == 1
    session = AttendanceService.get_session(reviewer, sessions[0]["id"])["data"]
    assert len(session["attendees"]) == 6
    # `s_no` belongs to the page, not the attendee, and is dropped at commit — while
    # the Gender column becomes the option code every other capture path writes.
    assert sorted(a["full_name"] for a in session["attendees"]) == ["Aisha Bello", "Fatima Garba", "Hauwa Sani", "Ibrahim Sule", "Musa Yusuf", "Sani Bala"]
    assert {a["sex"] for a in session["attendees"]} == {"male"}


# --------------------------------------------------------------------------- #
# The checks that span pages — the ones sixteen extracts could not perform
# --------------------------------------------------------------------------- #
@TIER_B
def test_the_same_attendee_on_two_different_pages_is_flagged(paged):
    """The duplicate assist now spans the bundle (W-MON-04-030 extended).

    Per-extract-per-photograph, this was structurally impossible: the two rows lived in
    different records, and nothing compared them. It is also the realistic case — the
    same person signing sheet 1 and sheet 5 of a register is exactly what a continuation
    set makes easy to do.
    """
    reviewer = _reviewer()
    repeat = _page([(3, "Aisha Bello", "08031234567"), (4, "Ibrahim Sule", "08037778888")])
    paged([PAGE_1, repeat])
    extract = _bundle(reviewer, _photos(reviewer, 2))["data"]

    assert ExtractFlagCode.DUPLICATE_IN_SESSION in _codes(extract)
    duplicate = next(flag for flag in extract["flags"] if flag["code"] == ExtractFlagCode.DUPLICATE_IN_SESSION)
    # The flag hangs off the *second* occurrence, on page 2 — which is where a reviewer
    # has to look to decide whether one person signed twice.
    row = next(row for row in extract["rows"] if row["row_id"] == duplicate["row_id"])
    assert row["page_number"] == 2


@TIER_B
def test_a_serial_number_gap_between_pages_says_a_page_is_missing(paged):
    """The completeness check that exists when no total does.

    The Dambam form prints **no** payee count and **no** naira total on any of its
    sixteen pages, so phase 40's arithmetic defence is simply absent on the commonest
    real form. What is present is the S/No column, and a page that opens at 5 after one
    that closed at 2 is a page nobody photographed.
    """
    reviewer = _reviewer()
    paged([PAGE_1, PAGE_3])  # 1,2 then 5,6 — page two of the register never arrived
    extract = _bundle(reviewer, _photos(reviewer, 2))["data"]

    assert ExtractFlagCode.PAGE_SEQUENCE_GAP in _codes(extract)
    flag = next(flag for flag in extract["flags"] if flag["code"] == ExtractFlagCode.PAGE_SEQUENCE_GAP)
    assert "expected 3" in flag["message"]
    assert "missing" in flag["message"]
    # And the gate holds: the commit is locked until somebody has looked at it.
    assert extract["can_commit"] is False


@TIER_B
def test_a_page_photographed_twice_is_told_apart_from_one_missing(paged):
    """Backwards through the serials means a repeat, and the message says so — the two
    failures need different actions (re-shoot vs remove)."""
    reviewer = _reviewer()
    paged([PAGE_2, PAGE_1])  # 3,4 then 1,2
    extract = _bundle(reviewer, _photos(reviewer, 2))["data"]

    flag = next(flag for flag in extract["flags"] if flag["code"] == ExtractFlagCode.PAGE_SEQUENCE_GAP)
    assert "photographed twice" in flag["message"]


@TIER_B
def test_a_gap_inside_one_page_is_a_missed_row_not_a_missed_page(paged):
    """Within a page the same evidence means something else, and is reported as such."""
    reviewer = _reviewer()
    paged([_page([(1, "Aisha Bello", "08031234567"), (3, "Musa Yusuf", "08039876543")])])
    extract = _bundle(reviewer, _photos(reviewer, 1))["data"]

    assert ExtractFlagCode.ROW_SEQUENCE_GAP in _codes(extract)
    assert ExtractFlagCode.PAGE_SEQUENCE_GAP not in _codes(extract)


@TIER_B
def test_a_form_with_no_serial_numbers_raises_no_sequence_flags(paged):
    """Silence is the requirement, not an omission.

    Plenty of real sheets carry no serial column, and flagging every one of them would
    teach the reviewer to dismiss flags — the one habit this feature cannot afford.
    """
    reviewer = _reviewer()
    unnumbered = {
        "header": {},
        "rows": [{"index": 0, "cells": {"full_name": {"value": "Aisha Bello", "confidence": 1.0}, "phone": {"value": "08031234567", "confidence": 1.0}}}],
    }
    paged([unnumbered, unnumbered])
    extract = _bundle(reviewer, _photos(reviewer, 2))["data"]

    assert ExtractFlagCode.PAGE_SEQUENCE_GAP not in _codes(extract)
    assert ExtractFlagCode.ROW_SEQUENCE_GAP not in _codes(extract)


@TIER_B
def test_a_page_that_produced_no_rows_is_named(paged):
    """A page the model gave up on is invisible in the rows, so it is asked about
    separately — otherwise the commonest failure of a big bundle is the one thing the
    sequence cannot see."""
    reviewer = _reviewer()
    paged([PAGE_1, {"header": {}, "rows": []}])
    extract = _bundle(reviewer, _photos(reviewer, 2))["data"]

    empty = [flag for flag in extract["flags"] if flag["code"] == ExtractFlagCode.PAGE_SEQUENCE_GAP and flag["page_number"] == 2]
    assert len(empty) == 1
    assert "produced no rows" in empty[0]["message"]
    # Page-level flag ids carry the page, so two empty pages are two flags to visit
    # rather than one that clears both.
    assert empty[0]["id"].endswith(":p2")


# --------------------------------------------------------------------------- #
# The page as the unit of repair
# --------------------------------------------------------------------------- #
@TIER_B
def test_re_photographing_one_page_keeps_the_other_pages_work(paged):
    """The guarantee the page table exists for.

    A thumb over the corner of page 2 must cost page 2. If it cost the reviewer's
    corrections on pages 1 and 3 as well, a sixteen-page bundle would be unreviewable
    in practice — one bad photograph anywhere and the whole sheet starts over.
    """
    reviewer = _reviewer()
    paged([PAGE_1, PAGE_2, PAGE_3])
    extract = _bundle(reviewer, _photos(reviewer, 3))["data"]
    reviewed = _review_everything(reviewer, extract)
    assert reviewed["can_commit"] is True

    page_two = next(page for page in reviewed["pages"] if page["page_number"] == 2)
    replaced = AttendanceExtractService.replace_page_image(reviewer, extract["id"], page_two["id"], {"source_image": _photos(reviewer, 1)[0]})
    assert replaced["success"], replaced["message"]
    after = replaced["data"]

    # Page 2's rows are gone; pages 1 and 3 keep theirs, visits and all.
    assert [row["page_number"] for row in after["rows"]] == [1, 1, 3, 3]
    assert all(row["visited_at"] for row in after["rows"])
    # And the bundle is no longer committable, because a page is unread again.
    assert next(page for page in after["pages"] if page["page_number"] == 2)["state"] == ExtractPageState.UPLOADED


@TIER_B
def test_removing_a_page_renumbers_the_rest_and_drops_its_rows(paged):
    """A page shot twice is removed, and the bundle stays 1..n — a hole in the numbers
    would read as a missing page to every validator and every reviewer."""
    reviewer = _reviewer()
    paged([PAGE_1, PAGE_2, PAGE_3])
    extract = _bundle(reviewer, _photos(reviewer, 3))["data"]

    page_two = next(page for page in extract["pages"] if page["page_number"] == 2)
    after = AttendanceExtractService.remove_page(reviewer, extract["id"], page_two["id"])["data"]

    assert [page["page_number"] for page in after["pages"]] == [1, 2]
    assert after["row_count"] == 4
    # What was page 3 is now page 2, and its rows say so.
    assert [row["page_number"] for row in after["rows"]] == [1, 1, 2, 2]
    assert [row["cells"]["full_name"]["value"] for row in after["rows"]] == ["Aisha Bello", "Musa Yusuf", "Fatima Garba", "Sani Bala"]


@TIER_B
def test_a_bundle_cannot_lose_its_only_page(paged):
    """Deleting the last page would leave an extract with no evidence at all. Rejecting
    is the operation that means "this is not usable", and it keeps the reason."""
    reviewer = _reviewer()
    paged([PAGE_1])
    extract = _bundle(reviewer, _photos(reviewer, 1))["data"]

    refused = AttendanceExtractService.remove_page(reviewer, extract["id"], extract["pages"][0]["id"])
    assert refused["success"] is False
    assert refused["error_code"] == "VALIDATION_ERROR"
    assert "Reject the sheet instead" in refused["message"]


@TIER_B
def test_pages_can_be_added_to_a_bundle_already_handed_in(paged):
    """The offline case: a handset that parked two pages when the signal came back has
    a third to add, and a worker who finds one more sheet in the folder has somewhere
    to put it."""
    reviewer = _reviewer()
    paged([PAGE_1, PAGE_2, PAGE_3])
    extract = _bundle(reviewer, _photos(reviewer, 2))["data"]
    assert extract["row_count"] == 4

    added = AttendanceExtractService.add_page(reviewer, extract["id"], {"source_images": _photos(reviewer, 1)})
    assert added["success"], added["message"]
    assert [page["page_number"] for page in added["data"]["pages"]] == [1, 2, 3]

    # The new page is unread until it is sent for reading — adding evidence is not
    # digitizing it.
    assert next(page for page in added["data"]["pages"] if page["page_number"] == 3)["state"] == ExtractPageState.UPLOADED
    read = AttendanceExtractService.digitize(reviewer, extract["id"])
    assert read["success"], read["message"]
    assert read["data"]["row_count"] == 6


@TIER_B
def test_page_changes_are_refused_once_the_bundle_is_committed(paged):
    """A committed bundle's pages are the provenance of a session. Adding to them, or
    swapping one out, would rewrite what a committed record was read from."""
    reviewer = _reviewer()
    community = make_community(settlement_name="Dambam B")
    paged([PAGE_1])
    extract = _bundle(reviewer, _photos(reviewer, 1), community=community)["data"]
    _review_everything(reviewer, extract)
    assert AttendanceExtractService.commit(reviewer, extract["id"])["success"]

    refused = AttendanceExtractService.add_page(reviewer, extract["id"], {"source_images": _photos(reviewer, 1)})
    assert refused["success"] is False
    assert refused["error_code"] == "INVALID_TRANSITION"
    assert "cannot add a page to" in refused["message"]


@TIER_B
def test_the_same_photograph_twice_in_one_bundle_is_refused(paged):
    """A slip of the capture screen, not a bundle of two pages — and letting it through
    would double ten attendees."""
    reviewer = _reviewer()
    paged([PAGE_1])
    one = _photos(reviewer, 1)[0]

    refused = _bundle(reviewer, [one, one])
    assert refused["success"] is False
    assert "same photograph" in refused["message"]


# --------------------------------------------------------------------------- #
# Nothing that worked stopped working
# --------------------------------------------------------------------------- #
def test_a_handset_still_sending_one_source_image_parks_a_one_page_bundle():
    """The compatibility claim, and it is not theoretical: the shipped Flutter app
    sends `source_image`. If the server had started requiring `source_images`, every
    field officer's app would have stopped handing in sheets the day this deployed.

    No Tier B here on purpose — parking evidence has never needed it.
    """
    community = make_community(settlement_name="Jalam")
    officer = _officer_in(community)

    parked = AttendanceExtractService.park(
        officer,
        {
            "source_image": _photos(officer, 1)[0],
            "community": str(community.id),
            "activity_title": "Deployment of WDC",
            "activity_start": "2026-09-10",
        },
    )
    assert parked["success"], parked["message"]
    assert parked["data"]["page_count"] == 1
    assert parked["data"]["pages"][0]["page_number"] == 1
    assert parked["data"]["state"] == ExtractState.UPLOADED


def test_a_handset_parking_a_whole_bundle_needs_no_ai_tier_and_no_reviewer_permission():
    """The bundle rides the same permission rules the single photograph did: the person
    holding sixteen sheets of paper is the officer who ran the session, not a
    reviewer, and handing in evidence is not an AI action."""
    community = make_community(settlement_name="Jalam B")
    officer = _officer_in(community, "officer2@test.local")

    parked = AttendanceExtractService.park(
        officer,
        {
            "source_images": _photos(officer, 16),
            "community": str(community.id),
            "activity_title": "Deployment of WDC",
            "activity_start": "2026-09-10",
        },
    )
    assert parked["success"], parked["message"]
    assert parked["data"]["page_count"] == 16
    assert "16 pages received" in parked["message"]
    # It grants no read back: an officer cannot open what a reviewer has to enter.
    assert [page["page_number"] for page in parked["data"]["pages"]] == list(range(1, 17))


def test_the_device_that_parked_a_bundle_may_finish_it_but_only_until_review_starts():
    """The offline completion path, and the permission rule it needs.

    A handset that got fifteen pages up before the signal went has to be able to hand in
    the sixteenth. `park` deliberately needs no monitoring permission, so demanding one
    to *finish* the same bundle would mean the only people who could complete a sheet are
    the ones who were not there.

    The window closes when a reviewer starts: a page arriving under somebody mid-review
    changes what they are checking.
    """
    community = make_community(settlement_name="Jalam D")
    officer = _officer_in(community, "officer4@test.local")

    parked = AttendanceExtractService.park(
        officer,
        {"source_images": _photos(officer, 2), "community": str(community.id), "activity_title": "Deployment of WDC"},
    )["data"]

    added = AttendanceExtractService.add_page(officer, parked["id"], {"source_images": _photos(officer, 1)})
    assert added["success"], added["message"]
    assert added["data"]["page_count"] == 3

    # A reviewer starts typing it in, which moves it off `uploaded`.
    reviewer = _reviewer("reviewer-window@test.local")
    AttendanceExtractService.save_review(reviewer, parked["id"], {"rows": [{"values": {"full_name": "Aisha Bello"}}]})

    refused = AttendanceExtractService.add_page(officer, parked["id"], {"source_images": _photos(officer, 1)})
    assert refused["success"] is False
    assert refused["error_code"] == "FORBIDDEN"


def test_a_device_cannot_add_pages_to_somebody_elses_bundle():
    """Ownership, not merely authentication. Otherwise any authenticated device could
    push a page of names into a sheet it never collected."""
    community = make_community(settlement_name="Jalam E")
    mine = _officer_in(community, "officer5@test.local")
    theirs = _officer_in(community, "officer6@test.local")

    parked = AttendanceExtractService.park(
        mine,
        {"source_images": _photos(mine, 1), "community": str(community.id), "activity_title": "Deployment of WDC"},
    )["data"]

    refused = AttendanceExtractService.add_page(theirs, parked["id"], {"source_images": _photos(theirs, 1)})
    assert refused["success"] is False
    assert refused["error_code"] == "FORBIDDEN"


def test_a_bundle_with_no_photograph_at_all_is_refused():
    community = make_community(settlement_name="Jalam C")
    officer = _officer_in(community, "officer3@test.local")

    refused = AttendanceExtractService.park(officer, {"community": str(community.id), "activity_title": "Deployment of WDC"})
    assert refused["success"] is False
    assert refused["error_code"] == "VALIDATION_ERROR"


@TIER_B
def test_the_committed_session_carries_its_pages_to_the_facts(paged):
    """The photographed pages reach REP-05 as evidence, not only the roster read off
    them.

    A reviewer checks a transcription against the handwriting, so a cited sheet has to
    print as the sheet. The facts carry **ids** — a facts version is stored per report
    version and must not grow a megabyte of JPEG per page — and the renderer resolves
    them through the media seam when it actually prints one.
    """
    from monitoring.services import MonitoringFactsService

    reviewer = _reviewer()
    community = make_community(settlement_name="Dambam A")
    paged([PAGE_1, PAGE_2, PAGE_3])
    images = _photos(reviewer, 3)
    extract = _bundle(reviewer, images, community=community)["data"]
    _review_everything(reviewer, extract)
    assert AttendanceExtractService.commit(reviewer, extract["id"])["success"]

    facts = MonitoringFactsService.attendance_facts(reviewer, str(community.project_id), "2026-09-01", "2026-09-30", community_id=str(community.id))

    assert facts["session_count"] == 1
    session = facts["sessions"][0]
    # One session of six, and the three sheets it was read from — in page order.
    assert session["attendees"] == 6
    assert [page["page_number"] for page in session["sheet_images"]] == [1, 2, 3]
    assert [page["media_id"] for page in session["sheet_images"]] == images


def test_a_session_with_no_photographed_sheet_carries_no_pages():
    """A session typed into the web form has no sheet, and must say so with an empty
    list rather than a missing key the renderer would have to guess about."""
    from monitoring.services import MonitoringFactsService

    reviewer = _reviewer()
    community = make_community(settlement_name="Typed In")
    AttendanceService.create(
        reviewer,
        {
            "community": str(community.id),
            "project": str(community.project_id),
            "activity_title": "Community dialogue",
            "activity_start": "2026-09-10",
            "activity_end": "2026-09-10",
            "attendees": [{"full_name": "Aisha Bello", "sex": "female"}],
        },
    )

    facts = MonitoringFactsService.attendance_facts(reviewer, str(community.project_id), "2026-09-01", "2026-09-30", community_id=str(community.id))

    assert facts["sessions"][0]["sheet_images"] == []
