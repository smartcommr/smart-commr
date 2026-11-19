"""
REP-03 path (c), phase 41 — a photographed payment sheet is a **bundle of pages**.

The evidence is the form this phase was named after: `1.1.9 Dambam WDC Deployment
payment Form`, Bauchi, 17–18/10/2025 — **160 payees over sixteen continuation
sheets** for one activity, `S/No` running unbroken 1 → 160, and no total printed
anywhere on any page.

Before phase 41 that bundle did not merely record oddly, it **could not be paid**.
Sixteen photographs became sixteen `PaymentSheet` rows for one disbursement, and
`_open_sessions` excludes any attendance session another sheet has already claimed —
so the first page's sheet took the activity's one session and matched, while the other
fifteen sat in `awaiting_attendance` for ever. One hundred and fifty people, unpayable
by the route built to pay them. That is the test at the top of this file.

The rest follow from it: the arithmetic defence phase 40 rests on is **absent** on this
form, so the serial-number sequence has to carry the completeness check; a duplicate
across two sheets has to be visible; and the Gender column the form prints has to stop
being thrown away.
"""

import pytest
from django.test import override_settings

from ai_gateway.tests.factories import StubClient, sheet_image_bytes
from media_svc.tests.factories import MediaObjectFactory
from monitoring.enums import ActivitySource
from reporting.enums import PaymentExtractFlagCode, PaymentExtractPageState, PaymentExtractState, PaymentSheetSource, PaymentSheetStatus
from reporting.models import PaymentSheet
from reporting.services import PaymentExtractService, PaymentService

from .test_payment_extraction import attendance, author, finance, officer, setting

pytestmark = pytest.mark.django_db

TIER_B = override_settings(AI_TIER="b", AI_TEXT_MODEL="stub-model:7b", AI_VISION_MODEL="stub-vlm:7b")


class PagedVisionClient(StubClient):
    """One authored response **per call**, because a bundle is one job per page.

    The shipped `StubVisionClient` answers every call with the same payload — right for
    one sheet, useless here: sixteen identical pages would test nothing about merging,
    ordering, or the sequence validators.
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
    """One page's authored response. `rows` is `[(s_no, name, sex, account, amount)]`.

    `header` defaults to **empty**, which is the Dambam form's real shape: no payee
    count, no naira total, on any of its sixteen pages.
    """
    return {
        "header": header or {},
        "rows": [
            {
                "index": index,
                "cells": {
                    "s_no": {"value": s_no, "confidence": 1.0},
                    "full_name": {"value": name, "confidence": 1.0},
                    "sex": {"value": sex, "confidence": 1.0},
                    "designation": {"value": "WDC", "confidence": 1.0},
                    "phone": {"value": "08031234567", "confidence": 1.0},
                    "account_name": {"value": name, "confidence": 1.0},
                    "account_number": {"value": account, "confidence": 1.0},
                    "bank_name": {"value": "First Bank", "confidence": 1.0},
                    "amount": {"value": amount, "confidence": 1.0},
                    "signature_present": {"value": True, "confidence": 1.0},
                },
            }
            for index, (s_no, name, sex, account, amount) in enumerate(rows)
        ],
    }


# Two pages of a payment register, serials 1 → 4, everybody on the attendance the
# shared fixture creates. Four thousand naira each, as the real sheet pays.
PAGE_1 = _page([(1, "Aisha Bello", "F", "0123456789", 4000), (2, "Musa Yusuf", "M", "0123456790", 4000)])
PAGE_2 = _page([(3, "Hauwa Sani", "F", "0123456791", 4000), (4, "Fatima Garba", "F", "0123456792", 4000)])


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


def _photos(user, count: int) -> list:
    return [str(MediaObjectFactory(created_by=user).id) for _ in range(count)]


def _park_bundle(user, project, community, row, images: list, **overrides):
    data = {
        "source_images": images,
        "community": str(community.id),
        "project": str(project.id),
        "activity_title": "Household sensitisation drive",
        "activity_location": "Ward centre",
        "activity_start": "2026-09-10",
        "activity_end": "2026-09-10",
        "activity_source": ActivitySource.ACTION_PLAN.value,
        "activity_row_id": row["row_id"],
    }
    data.update(overrides)
    return PaymentExtractService.park(user, data)


def _review_all(user, extract_id):
    """Type through the bundle as finance does: post every row, then visit every row
    and every flag the validators raised against what is now on the sheet."""
    detail = PaymentExtractService.get(user, extract_id)["data"]
    PaymentExtractService.save_review(
        user,
        extract_id,
        {"rows": [{"row_id": r["row_id"], "values": {k: c["value"] for k, c in r["cells"].items()}} for r in detail["rows"]]},
    )
    fresh = PaymentExtractService.get(user, extract_id)["data"]
    return PaymentExtractService.save_review(
        user,
        extract_id,
        {
            "rows": [{"row_id": r["row_id"], "values": {k: c["value"] for k, c in r["cells"].items()}} for r in fresh["rows"]],
            "visited_rows": [r["row_id"] for r in fresh["rows"]],
            "visited_flags": [f["id"] for f in fresh["flags"]],
        },
    )["data"]


def _codes(extract: dict) -> list:
    return sorted({flag["code"] for flag in extract["flags"]})


# --------------------------------------------------------------------------- #
# The failure this phase exists to fix
# --------------------------------------------------------------------------- #
@TIER_B
def test_a_multi_page_bundle_becomes_one_sheet_matched_once_against_the_attendance(paged):
    """The whole phase, in one test.

    Two pages, four payees, one activity → **one** `PaymentSheet` of four, matched once
    and reaching `draft`. Under the old design this was two sheets: the first claimed
    the activity's only attendance session and the second was held in
    `awaiting_attendance` with no session left to claim, for ever. Scale that to the
    Dambam bundle and it is 150 people who cannot be paid.
    """
    user = finance()
    project, community, row = setting()
    attendance(project, community, row)
    paged([PAGE_1, PAGE_2])

    parked = _park_bundle(user, project, community, row, _photos(user, 2))
    assert parked["success"], parked["message"]
    extract_id = parked["data"]["id"]
    assert parked["data"]["page_count"] == 2

    read = PaymentExtractService.digitize(user, extract_id)
    assert read["success"], read["message"]
    assert read["data"]["row_count"] == 4

    reviewed = _review_all(user, extract_id)
    assert reviewed["can_commit"] is True, reviewed["flags"]

    committed = PaymentExtractService.commit(user, extract_id)
    assert committed["success"], committed["message"]

    # One sheet, not two. This assertion is the phase.
    sheets = PaymentSheet.objects.all()
    assert sheets.count() == 1
    sheet = sheets.first()
    assert sheet.rows.count() == 4
    assert sheet.source == PaymentSheetSource.PAPER
    # Matched, so `draft` — and emphatically not `awaiting_attendance`, which is where
    # every page after the first used to end up and stay.
    assert sheet.status == PaymentSheetStatus.DRAFT
    assert sheet.validation["outcome"] == "matched"


@TIER_B
def test_every_page_is_read_by_its_own_job(paged):
    """Per page, not per bundle.

    Not only a token budget: a model asked for 160 rows in one strict-JSON response is
    being asked for the request most likely to come back truncated halfway down, in the
    one feature where a silently short answer means people do not get paid. Per page, a
    truncated answer is one page that failed, visibly, and it is re-read alone.
    """
    user = finance()
    project, community, row = setting()
    client = paged([PAGE_1, PAGE_2])

    parked = _park_bundle(user, project, community, row, _photos(user, 2))
    PaymentExtractService.digitize(user, parked["data"]["id"])

    assert client.served == 2
    detail = PaymentExtractService.get(user, parked["data"]["id"])["data"]
    assert [(page["page_number"], page["state"], page["row_count"]) for page in detail["pages"]] == [(1, PaymentExtractPageState.EXTRACTED, 2), (2, PaymentExtractPageState.EXTRACTED, 2)]
    # The grid runs front to back with the bundle's own numbering.
    assert [r["index"] for r in detail["rows"]] == [0, 1, 2, 3]
    assert [r["page_number"] for r in detail["rows"]] == [1, 1, 2, 2]


# --------------------------------------------------------------------------- #
# The form prints no totals — so the serials are the check
# --------------------------------------------------------------------------- #
@TIER_B
def test_a_bundle_whose_form_prints_no_totals_is_still_committable(paged):
    """The Dambam case, stated as a requirement.

    Phase 40's central claim was "the two totals are the point". On the commonest real
    eHA payment form there are **no** totals — not on page one, not on page sixteen —
    so a design that needed them would have refused the only bundle anybody actually
    has. No count flag, no naira flag, and the sheet commits.
    """
    user = finance()
    project, community, row = setting()
    attendance(project, community, row)
    paged([PAGE_1, PAGE_2])

    parked = _park_bundle(user, project, community, row, _photos(user, 2))
    PaymentExtractService.digitize(user, parked["data"]["id"])
    detail = PaymentExtractService.get(user, parked["data"]["id"])["data"]

    assert detail["header"] == {}
    assert PaymentExtractFlagCode.ROW_COUNT_MISMATCH not in _codes(detail)
    assert PaymentExtractFlagCode.TOTAL_AMOUNT_MISMATCH not in _codes(detail)
    assert _review_all(user, parked["data"]["id"])["can_commit"] is True


@TIER_B
def test_a_missing_page_shows_up_as_a_serial_number_gap(paged):
    """With no total to check against, this is the only evidence that ten payees are
    missing from a disbursement — and ten unpaid people is what it means."""
    user = finance()
    project, community, row = setting()
    attendance(project, community, row)
    # Page 2 of the register never arrived: 1,2 then 5,6.
    paged([PAGE_1, _page([(5, "Hauwa Sani", "F", "0123456791", 4000), (6, "Fatima Garba", "F", "0123456792", 4000)])])

    parked = _park_bundle(user, project, community, row, _photos(user, 2))
    PaymentExtractService.digitize(user, parked["data"]["id"])
    detail = PaymentExtractService.get(user, parked["data"]["id"])["data"]

    assert PaymentExtractFlagCode.PAGE_SEQUENCE_GAP in _codes(detail)
    flag = next(f for f in detail["flags"] if f["code"] == PaymentExtractFlagCode.PAGE_SEQUENCE_GAP)
    assert "expected 3" in flag["message"]
    assert "will not be paid" in flag["message"]
    # The lock holds until somebody looks at it.
    assert detail["can_commit"] is False


@TIER_B
def test_a_page_photographed_twice_warns_that_it_would_pay_people_twice(paged):
    """Serials running backwards mean a repeat rather than a gap, and on a payment
    bundle the consequence is the opposite one — so the message says which."""
    user = finance()
    project, community, row = setting()
    paged([PAGE_2, PAGE_1])

    parked = _park_bundle(user, project, community, row, _photos(user, 2))
    PaymentExtractService.digitize(user, parked["data"]["id"])
    detail = PaymentExtractService.get(user, parked["data"]["id"])["data"]

    flag = next(f for f in detail["flags"] if f["code"] == PaymentExtractFlagCode.PAGE_SEQUENCE_GAP)
    assert "twice" in flag["message"]


@TIER_B
def test_the_same_payee_and_account_on_two_pages_is_flagged(paged):
    """Structurally impossible before phase 41: the two rows lived in different
    extracts and nothing compared them. The same name paid twice into the same account
    is either a page read twice or somebody paid twice."""
    user = finance()
    project, community, row = setting()
    paged([PAGE_1, _page([(3, "Aisha Bello", "F", "0123456789", 4000), (4, "Fatima Garba", "F", "0123456792", 4000)])])

    parked = _park_bundle(user, project, community, row, _photos(user, 2))
    PaymentExtractService.digitize(user, parked["data"]["id"])
    detail = PaymentExtractService.get(user, parked["data"]["id"])["data"]

    assert PaymentExtractFlagCode.DUPLICATE_IN_SHEET in _codes(detail)
    duplicate = next(f for f in detail["flags"] if f["code"] == PaymentExtractFlagCode.DUPLICATE_IN_SHEET)
    assert next(r for r in detail["rows"] if r["row_id"] == duplicate["row_id"])["page_number"] == 2


# --------------------------------------------------------------------------- #
# The Gender column the form prints
# --------------------------------------------------------------------------- #
@TIER_B
def test_the_forms_gender_column_reaches_the_committed_payment_row(paged):
    """Until phase 41 `PAYMENT_EXTRACT_COLUMNS` had no `sex`, so a sheet held for
    attendance that had not arrived was discarding the one GESI datum printed on the
    page — the only record with nowhere else to get it from.

    `s_no` goes the other way: it belongs to the page, not the payee, and is dropped.
    """
    user = finance()
    project, community, row = setting()
    attendance(project, community, row)
    paged([PAGE_1, PAGE_2])

    parked = _park_bundle(user, project, community, row, _photos(user, 2))
    PaymentExtractService.digitize(user, parked["data"]["id"])
    _review_all(user, parked["data"]["id"])
    committed = PaymentExtractService.commit(user, parked["data"]["id"])
    assert committed["success"], committed["message"]

    rows = committed["data"]["sheet"]["rows"]
    assert {r["full_name"]: r["sex"] for r in rows} == {"Aisha Bello": "female", "Musa Yusuf": "male", "Hauwa Sani": "female", "Fatima Garba": "female"}


# --------------------------------------------------------------------------- #
# The page as the unit of repair, and the permissions around it
# --------------------------------------------------------------------------- #
@TIER_B
def test_re_photographing_one_page_keeps_the_other_pages_checks(paged):
    """The guarantee the page table exists for, and on this sheet it is worth more: the
    pages either side hold account numbers somebody has already checked against the
    paper, one at a time."""
    user = finance()
    project, community, row = setting()
    attendance(project, community, row)
    paged([PAGE_1, PAGE_2])

    parked = _park_bundle(user, project, community, row, _photos(user, 2))
    PaymentExtractService.digitize(user, parked["data"]["id"])
    reviewed = _review_all(user, parked["data"]["id"])
    assert reviewed["can_commit"] is True

    page_two = next(page for page in reviewed["pages"] if page["page_number"] == 2)
    after = PaymentExtractService.replace_page_image(user, parked["data"]["id"], page_two["id"], {"source_image": _photos(user, 1)[0]})
    assert after["success"], after["message"]

    rows = after["data"]["rows"]
    assert [r["page_number"] for r in rows] == [1, 1]
    assert all(r["visited_at"] for r in rows)
    assert after["data"]["can_commit"] is False


@TIER_B
def test_a_page_added_to_a_bundle_under_review_can_still_be_read(paged):
    """A late page must be readable, and reading it must not throw finance out of the
    pages they have already been down.

    The offline case makes this ordinary: a handset that parked fifteen pages when the
    signal came back has a sixteenth to add.
    """
    user = finance()
    project, community, row = setting()
    attendance(project, community, row)
    paged([PAGE_1, PAGE_2])

    parked = _park_bundle(user, project, community, row, _photos(user, 1))
    PaymentExtractService.digitize(user, parked["data"]["id"])
    reviewed = _review_all(user, parked["data"]["id"])
    assert reviewed["row_count"] == 2

    added = PaymentExtractService.add_page(user, parked["data"]["id"], {"source_images": _photos(user, 1)})
    assert added["success"], added["message"]
    # The bundle stays reviewable while the new page reads — the rows already checked
    # are still editable, which is the whole point of not moving it to `extracting`.
    read = PaymentExtractService.digitize(user, parked["data"]["id"])
    assert read["success"], read["message"]
    assert read["data"]["row_count"] == 4
    assert read["data"]["state"] == PaymentExtractState.READY_FOR_REVIEW
    # Page 1's visits survived the second page landing.
    assert [bool(r["visited_at"]) for r in read["data"]["rows"]] == [True, True, False, False]


@TIER_B
def test_removing_a_page_renumbers_the_rest(paged):
    user = finance()
    project, community, row = setting()
    paged([PAGE_1, PAGE_2, _page([(5, "Sani Bala", "M", "0123456793", 4000)])])

    parked = _park_bundle(user, project, community, row, _photos(user, 3))
    PaymentExtractService.digitize(user, parked["data"]["id"])
    detail = PaymentExtractService.get(user, parked["data"]["id"])["data"]

    page_two = next(page for page in detail["pages"] if page["page_number"] == 2)
    after = PaymentExtractService.remove_page(user, parked["data"]["id"], page_two["id"])["data"]

    assert [page["page_number"] for page in after["pages"]] == [1, 2]
    assert [r["page_number"] for r in after["rows"]] == [1, 1, 2]
    assert [r["cells"]["full_name"]["value"] for r in after["rows"]] == ["Aisha Bello", "Musa Yusuf", "Sani Bala"]


@TIER_B
def test_page_changes_are_refused_once_the_sheet_is_committed(paged):
    """A committed bundle's pages are the provenance of a disbursement. Swapping one out
    would rewrite what a payment was read from."""
    user = finance()
    project, community, row = setting()
    attendance(project, community, row)
    paged([PAGE_1, PAGE_2])

    parked = _park_bundle(user, project, community, row, _photos(user, 2))
    PaymentExtractService.digitize(user, parked["data"]["id"])
    _review_all(user, parked["data"]["id"])
    assert PaymentExtractService.commit(user, parked["data"]["id"])["success"]

    refused = PaymentExtractService.add_page(user, parked["data"]["id"], {"source_images": _photos(user, 1)})
    assert refused["success"] is False
    assert refused["error_code"] == "INVALID_TRANSITION"


@TIER_B
def test_only_finance_may_change_a_bundles_pages(paged):
    """`park` needs no finance permission — the officer holding the paper is not
    finance. Adding a page to a bundle finance is part-way through reviewing changes
    who gets paid, so that half is gated."""
    user = finance()
    project, community, row = setting()
    paged([PAGE_1])
    parked = _park_bundle(user, project, community, row, _photos(user, 1))

    for person in (officer(), author()):
        refused = PaymentExtractService.add_page(person, parked["data"]["id"], {"source_images": _photos(person, 1)})
        assert refused["success"] is False
        assert refused["error_code"] == "FORBIDDEN"


def test_a_handset_still_sending_one_source_image_parks_a_one_page_bundle():
    """The compatibility claim. The shipped Flutter app sends `source_image`; if the
    server had started requiring `source_images`, every field officer's app would have
    stopped handing in payment sheets the day this deployed.

    No Tier B, and no finance permission — parking evidence never needed either.
    """
    project, community, row = setting()
    worker = officer()

    parked = PaymentExtractService.park(
        worker,
        {
            "source_image": _photos(worker, 1)[0],
            "community": str(community.id),
            "project": str(project.id),
            "activity_title": "Household sensitisation drive",
            "activity_start": "2026-09-10",
            "activity_source": ActivitySource.ACTION_PLAN.value,
            "activity_row_id": row["row_id"],
        },
    )
    assert parked["success"], parked["message"]
    assert parked["data"]["page_count"] == 1
    assert parked["data"]["pages"][0]["page_number"] == 1


def test_the_device_that_parked_a_bundle_may_finish_it_but_only_until_finance_starts():
    """The offline completion path on the payment route.

    `park` needs no finance permission, because the person holding sixteen sheets is the
    officer who paid people. Demanding it to *finish* the same bundle would mean a
    handset that lost signal after fifteen pages could never hand in the sixteenth. The
    window closes the moment finance starts, because a page arriving mid-review changes
    who gets paid.
    """
    project, community, row = setting()
    worker = officer()

    parked = _park_bundle(worker, project, community, row, _photos(worker, 2))["data"]
    added = PaymentExtractService.add_page(worker, parked["id"], {"source_images": _photos(worker, 1)})
    assert added["success"], added["message"]
    assert added["data"]["page_count"] == 3

    # Finance starts typing it in, which moves it off `uploaded`.
    PaymentExtractService.save_review(finance(), parked["id"], {"rows": [{"values": {"full_name": "Aisha Bello", "amount": 4000}}]})

    refused = PaymentExtractService.add_page(worker, parked["id"], {"source_images": _photos(worker, 1)})
    assert refused["success"] is False
    assert refused["error_code"] == "FORBIDDEN"


def test_the_same_photograph_twice_in_one_bundle_is_refused():
    """A slip of the capture screen, not two pages — and it would pay ten people twice."""
    project, community, row = setting()
    worker = officer()
    one = _photos(worker, 1)[0]

    refused = _park_bundle(worker, project, community, row, [one, one])
    assert refused["success"] is False
    assert "same photograph" in refused["message"]


@TIER_B
def test_no_audit_row_quotes_an_account_number_from_any_page(paged):
    """W-REP-006, extended over the bundle: sixteen pages of account numbers is sixteen
    more chances to leak one into an audit metadata blob."""
    import json

    from audit.services import AuditService

    user = finance()
    project, community, row = setting()
    attendance(project, community, row)
    paged([PAGE_1, PAGE_2])

    parked = _park_bundle(user, project, community, row, _photos(user, 2))
    PaymentExtractService.digitize(user, parked["data"]["id"])
    _review_all(user, parked["data"]["id"])
    PaymentExtractService.commit(user, parked["data"]["id"])

    found = AuditService.search(filters={"entity_type": "reporting.PaymentExtract"})
    blob = json.dumps([event.get("metadata") for event in found["data"]["results"]])
    for account in ("0123456789", "0123456790", "0123456791", "0123456792", "08031234567"):
        assert account not in blob


@TIER_B
def test_a_masked_reader_sees_the_pages_but_cannot_change_them(paged):
    """A `manage_reports` reader may see that a bundle exists and how many pages it
    has. Every account number stays masked, and the page actions are not theirs."""
    user = finance()
    project, community, row = setting()
    paged([PAGE_1, PAGE_2])
    parked = _park_bundle(user, project, community, row, _photos(user, 2))
    PaymentExtractService.digitize(user, parked["data"]["id"])

    seen = PaymentExtractService.get(author(), parked["data"]["id"])["data"]
    assert seen["masked"] is True
    assert len(seen["pages"]) == 2
    for account in (cell["cells"]["account_number"] for cell in seen["rows"]):
        assert "•" in account["value"] or "*" in account["value"] or account["value"].startswith("…")
    # And what the model read is masked too — masking the live value while leaving the
    # model's original beside it would be a masking layer with a hole in the middle.
    assert all("0123456789" not in str(r["cells"]["account_number"]["extracted"]) for r in seen["rows"])


@TIER_B
def test_the_payment_service_still_refuses_a_second_sheet_for_the_same_session(paged):
    """The financial control phase 39 put in the schema is untouched.

    One bundle is one sheet, but two *separate* bundles for one activity must still not
    both be paid — so the second finds no free session and is held, exactly as before.
    That refusal was never the bug; applying it to page 2 of one sheet was.
    """
    user = finance()
    project, community, row = setting()
    attendance(project, community, row)
    paged([PAGE_1, PAGE_2, PAGE_1, PAGE_2])

    first = _park_bundle(user, project, community, row, _photos(user, 2))
    PaymentExtractService.digitize(user, first["data"]["id"])
    _review_all(user, first["data"]["id"])
    assert PaymentExtractService.commit(user, first["data"]["id"])["success"]

    second = _park_bundle(user, project, community, row, _photos(user, 2))
    PaymentExtractService.digitize(user, second["data"]["id"])
    _review_all(user, second["data"]["id"])
    committed = PaymentExtractService.commit(user, second["data"]["id"])
    assert committed["success"]

    sheets = list(PaymentSheet.objects.order_by("created_at"))
    assert len(sheets) == 2
    assert sheets[0].status == PaymentSheetStatus.DRAFT
    assert sheets[1].status == PaymentSheetStatus.AWAITING_ATTENDANCE
    assert PaymentService is not None  # the matcher is reporting's, unchanged by this phase
