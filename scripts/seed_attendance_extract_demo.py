"""
Seed photographed attendance sheets awaiting review, for looking at MON-04 path (c) by
hand (docs/testing-attendance-digitization.md).

**Only the vision model is stubbed** — with the pinned synthetic response the test suite
uses, so no GPU and no 6 GB model download. Everything else is the real thing: a real
signed upload to MinIO, the real preprocessing, the real validators, real rows.

    .venv/bin/python manage.py shell < scripts/seed_attendance_extract_demo.py
    SEED_CLEAN=1 .venv/bin/python manage.py shell < scripts/seed_attendance_extract_demo.py

It creates its own project/community/user so cleanup is exact; `SEED_CLEAN=1` removes
everything it made, including the objects in the bucket. Development only — it fabricates
a transcription, which is the one thing the real pipeline must never do.
"""

import io
import json
import os
from pathlib import Path

from django.test import override_settings
from PIL import Image, ImageDraw

from identity.models import Role, User
from media_svc.services import MediaService
from projects.models import Community, Project
from refdata.models import LGA, Country, State, Ward

GOLDEN = json.loads(Path("modules/monitoring/tests/golden/attendance_extraction/simulated_extraction.json").read_text())

EMAIL = "phase23.browser@example.test"
PASSWORD = "Phase23Walkthrough!"
ROLE = "Phase 23 Walkthrough (temporary)"
PROJECT = "Phase 23 Walkthrough"


class StubVLM:
    def available(self):
        return True

    def extract_json(self, *, system, prompt, images, max_tokens=4096):
        return GOLDEN


def sheet_photo() -> bytes:
    """A printed attendance sheet with the golden transcription's handwriting on it, so
    the reviewer really can compare the grid against the page."""
    width, height = 1240, 1754
    image = Image.new("RGB", (width, height), (252, 251, 247))
    draw = ImageDraw.Draw(image)
    draw.text((70, 46), "SMART CoMM-R  ·  MON-04 ATTENDANCE SHEET", fill="black")
    draw.text((70, 70), "Activity: Ward stakeholder dialogue        Date: 10/09/2026", fill="black")
    draw.text((70, 92), "Location: Gwarzo ward centre              TOTAL ATTENDEES: 7", fill="black")

    columns = [("Name", 250), ("Sex", 70), ("Community", 150), ("Organization", 250), ("Designation", 190), ("Phone", 160), ("Sign", 90)]
    rows = [
        ("Aisha Bello", "F", "Gwarzo", "Women's Health Group", "Volunteer", "08031234567"),
        ("Ibrahim Musa", "M", "Gwarzo", "Ward Development Cttee", "WDC Chairman", "08052345678"),
        ("Fatima Sani", "Female", "Kabo", "PHC Kabo", "CHEW", "0803456789"),
        ("Aisha Bello", "F", "Gwarzo", "Women's Health Group", "Volunteer", "08031234567"),
        ("Sani Abubakar", "M", "Kabo", "", "Youth leader", "07061234567"),
        ("Yusuf Garba", "M", "Gwarzo", "Youth Association", "Sec.", "09012345678"),
    ]

    top, row_height = 140, 62
    x = 60
    for label, span in columns:
        draw.rectangle([x, top, x + span, top + 40], outline="black", width=2)
        draw.text((x + 8, top + 14), label, fill="black")
        x += span
    for index in range(7):
        y = top + 40 + index * row_height
        x = 60
        for _, span in columns:
            draw.rectangle([x, y, x + span, y + row_height], outline="black", width=1)
            x += span
        if index < len(rows):
            name, sex, community, organization, designation, phone = rows[index]
            values = [name, sex, community, organization, designation, phone]
            # Row 5's name is the illegible one the model returned as null.
            if index == 4:
                values[0] = "S~ni Abu6akar"
            x = 60
            for value, (_, span) in zip(values, columns):
                draw.text((x + 8, y + 22), value, fill=(20, 20, 90))
                x += span
            draw.text((x - 82, y + 22), "~~~", fill=(20, 20, 90))
    draw.text((70, top + 40 + 7 * row_height + 20), "Prepared by: M. Sani (Supervisor)", fill="black")

    buffer = io.BytesIO()
    # Photographed, not scanned: slight rotation, warm cast, JPEG artefacts.
    image.rotate(1.2, expand=False, fillcolor=(252, 251, 247)).save(buffer, format="JPEG", quality=68)
    return buffer.getvalue()


def walkthrough_user() -> User:
    role, _ = Role.objects.get_or_create(
        name=ROLE,
        defaults={"permissions": ["manage_monitoring", "edit_community_mapping", "manage_projects", "view_dashboards", "review_submissions"]},
    )
    role.permissions = ["manage_monitoring", "edit_community_mapping", "manage_projects", "view_dashboards", "review_submissions"]
    role.save()
    user = User.objects.filter(email=EMAIL).first() or User.objects.create_user(email=EMAIL, password=PASSWORD, first_name="Phase 23", last_name="Reviewer")
    user.set_password(PASSWORD)
    user.is_active = True
    user.save()
    user.roles.add(role)
    return user


def place() -> Community:
    country, _ = Country.objects.get_or_create(code="WC", defaults={"name_en": "Walkthrough Country"})
    state, _ = State.objects.get_or_create(code="WS", defaults={"name_en": "Walkthrough State", "country": country})
    lga, _ = LGA.objects.get_or_create(code="WL", defaults={"name_en": "Walkthrough LGA", "state": state})
    ward, _ = Ward.objects.get_or_create(lga=lga, code="WW", defaults={"name_en": "Walkthrough Ward"})
    project, _ = Project.objects.get_or_create(name=PROJECT)
    community = Community.objects.filter(project=project).first()
    return community or Community.objects.create(project=project, state=state, lga=lga, ward=ward, settlement_name="Unguwar Rimi")


def upload(user) -> str:
    photo = sheet_photo()
    issued = MediaService.request_upload(user, {"kind": "image", "mime": "image/jpeg", "size": len(photo), "filename": "attendance_sheet.jpg"})
    assert issued["success"], issued
    import urllib.request

    request = urllib.request.Request(issued["data"]["upload_url"], data=photo, method="PUT", headers={"Content-Type": "image/jpeg"})
    with urllib.request.urlopen(request, timeout=30) as response:
        assert response.status in (200, 204)
    assert MediaService.confirm_upload(user, issued["data"]["id"])["success"]
    return issued["data"]["id"]


def clean() -> None:
    """Remove everything this script created (DB rows + bucket objects)."""
    from ai_gateway.models import AIDraftJob
    from django.conf import settings
    from media_svc.models import MediaObject
    from monitoring.models import AttendanceExtract, AttendanceSession

    projects = list(Project.objects.filter(name=PROJECT).values_list("id", flat=True))
    keys = []
    for extract in AttendanceExtract.objects.filter(community__project_id__in=projects):
        # Every page's image, since phase 41 — one bucket key per photograph.
        for media in MediaObject.objects.filter(id__in=extract.pages.values_list("source_image_id", flat=True)):
            keys += [media.bucket_key] + ([media.thumbnail_key] if media.thumbnail_key else [])
        AIDraftJob.objects.filter(subject_id=extract.id).delete()

    AttendanceSession.objects.filter(community__project_id__in=projects).delete()
    AttendanceExtract.objects.filter(community__project_id__in=projects).delete()
    MediaObject.objects.filter(created_by__email=EMAIL).delete()
    Community.objects.filter(project_id__in=projects).delete()
    Project.objects.filter(id__in=projects).delete()
    User.objects.filter(email=EMAIL).delete()
    Role.objects.filter(name=ROLE).delete()
    for model, code in ((Ward, "WW"), (LGA, "WL"), (State, "WS"), (Country, "WC")):
        try:
            model.objects.filter(code=code).delete()
        except Exception as exc:  # noqa: BLE001 — referenced elsewhere: leave it
            print(f"kept {model.__name__} {code}: {exc}")

    if keys:
        from minio import Minio

        client = Minio(settings.MINIO_ENDPOINT, access_key=settings.MINIO_ACCESS_KEY, secret_key=settings.MINIO_SECRET_KEY, secure=settings.MINIO_USE_TLS, region=settings.MINIO_REGION)
        for key in keys:
            try:
                client.remove_object(settings.MINIO_BUCKET, key)
            except Exception as exc:  # noqa: BLE001
                print(f"could not remove {key}: {exc}")
    print("Removed the seeded walkthrough data.")


if os.getenv("SEED_CLEAN"):
    clean()
    raise SystemExit(0)

user = walkthrough_user()
community = place()

with override_settings(AI_TIER="b", AI_VISION_MODEL="stub-vlm:7b"):
    import ai_gateway.services as gateway
    from ai_gateway import tasks as gateway_tasks
    from monitoring.services import AttendanceExtractService

    gateway.build_vision_client = lambda: StubVLM()
    gateway_tasks.run_extract_job.delay = lambda job_id: gateway.AIGatewayService.run_extract_job(job_id)

    seeded = []
    # One single-page sheet and one three-page bundle, so the review screen's page rail
    # has something real to step through (phase 41). The stub answers every page with the
    # same pinned rows, which is honest enough for looking at the UI by hand — what a
    # bundle exercises here is the rail, the dividers and the per-page state.
    for title, pages in (("Ward stakeholder dialogue", 1), ("Community entry meeting (3-page register)", 3)):
        seeded.append(
            AttendanceExtractService.request(
                user,
                {
                    "source_images": [upload(user) for _ in range(pages)],
                    "community": str(community.id),
                    "project": str(community.project_id),
                    "activity_title": title,
                    "activity_location": "Gwarzo ward centre",
                    "activity_start": "2026-09-10",
                },
            )["data"]
        )

print(f"LOGIN      {EMAIL} / {PASSWORD}")
print(f"COMMUNITY  http://localhost:8000/communities/{community.id}")
for extract in seeded:
    print(f"SHEET      {extract['activity_title']}: state={extract['state']} pages={extract['page_count']} rows={extract['row_count']} flags={extract['flag_count']}")
