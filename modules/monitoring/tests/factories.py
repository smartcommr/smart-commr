"""Test helpers for monitoring — shared with the modules above it (reporting reads
committed sessions for REP-03/REP-05, so its tests need to be able to produce one via
the Tier-B paper path without re-deriving the whole pipeline)."""

import json
from pathlib import Path

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from media_svc.tests.factories import MediaObjectFactory

SIMULATED_EXTRACTION = json.loads((Path(__file__).parent / "golden" / "attendance_extraction" / "simulated_extraction.json").read_text())


def extraction_reviewer(email="paper.reviewer@test.local"):
    return user_with_permissions(Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING, email=email)


def stub_extraction(monkeypatch, payload=None):
    """Wire the whole Tier-B pipeline to run in-process against a pinned response:
    no broker, no object store, no model. CI must never need a GPU."""
    from ai_gateway import tasks
    from ai_gateway.services import AIGatewayService
    from ai_gateway.tests.factories import StubVisionClient, sheet_image_bytes

    client = StubVisionClient(payload if payload is not None else SIMULATED_EXTRACTION)
    monkeypatch.setattr(tasks.run_extract_job, "delay", lambda job_id: AIGatewayService.run_extract_job(job_id))
    monkeypatch.setattr("ai_gateway.services.build_vision_client", lambda: client)
    monkeypatch.setattr("media_svc.services.MediaService.read_bytes", staticmethod(lambda media_id: sheet_image_bytes((600, 800))))
    return client


def commit_paper_extract(user, *, community=None, project=None, activity_title="Ward stakeholder dialogue", activity_start="2026-09-10") -> dict:
    """Drive one photographed sheet all the way to a committed AttendanceSession —
    type the illegible name, check every row against the photograph, commit. Returns
    the commit payload (`{extract, session}`).

    Requires `stub_extraction` to have run in this test.
    """
    from monitoring.services import AttendanceExtractService

    extract = AttendanceExtractService.request(
        user,
        {
            "source_image": str(MediaObjectFactory(created_by=user).id),
            "community": str(community.id) if community else None,
            "project": str(project.id) if project else None,
            "activity_title": activity_title,
            "activity_location": "Gwarzo ward centre",
            "activity_start": activity_start,
        },
    )["data"]

    rows = [{"row_id": row["row_id"], "values": {key: cell["value"] for key, cell in row["cells"].items()}} for row in extract["rows"]]
    rows[4]["values"]["full_name"] = "Sani Abubakar"  # the illegible cell the model returned as null
    reviewed = AttendanceExtractService.save_review(
        user,
        extract["id"],
        {"rows": rows, "visited_rows": [row["row_id"] for row in extract["rows"]], "visited_flags": [flag["id"] for flag in extract["flags"]]},
    )["data"]
    committed = AttendanceExtractService.commit(user, reviewed["id"])
    assert committed["success"], committed
    return committed["data"]
