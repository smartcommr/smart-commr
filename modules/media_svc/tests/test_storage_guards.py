"""
The storage-facing half of media_svc, without a storage server.

`test_uploads.py` covers the happy path against a real MinIO (`@requires_minio`,
skipped in CI). That left the branches that only fire when storage *disagrees with
the client* — which is exactly the phase-14 security control (W-NFR-003): bytes go
straight to MinIO, so the size and MIME checked at request time are the client's
claims, and `confirm_upload` re-verifies what was actually stored. A control nobody
tests is a control nobody has.

Everything here stubs the MinIO client at the seam, so it runs in the ordinary suite.
"""

import io
from itertools import count
from types import SimpleNamespace

import pytest
from django.conf import settings

from identity.tests.factories import UserFactory
from media_svc import services as media_services
from media_svc.models import MediaObject
from media_svc.services import MediaService

pytestmark = pytest.mark.django_db


class _StoredObject(SimpleNamespace):
    """What `stat_object` returns: the size and content type MinIO actually holds."""


class _Body:
    """A MinIO get_object response — `read`, then `close` + `release_conn`."""

    def __init__(self, data: bytes):
        self._data = data
        self.closed = False
        self.released = False

    def read(self):
        return self._data

    def close(self):
        self.closed = True

    def release_conn(self):
        self.released = True


class StubMinio:
    def __init__(self, *, stat=None, body=None, error=None):
        self._stat = stat
        self._body = body
        self._error = error
        self.put_calls: list = []

    def stat_object(self, bucket, key):
        if self._error:
            raise self._error
        return self._stat

    def get_object(self, bucket, key):
        if self._error:
            raise self._error
        return self._body

    def put_object(self, bucket, key, data, length, content_type):
        self.put_calls.append({"key": key, "length": length, "content_type": content_type, "data": data.read()})

    def presigned_get_object(self, bucket, key, expires=None):
        return f"https://storage.test/{bucket}/{key}?X-Amz-Expires={int(expires.total_seconds()) if expires else 0}"


@pytest.fixture
def stub_storage(monkeypatch):
    """Install a stub for both client seams; returns a setter the test drives."""

    def install(**kwargs) -> StubMinio:
        client = StubMinio(**kwargs)
        monkeypatch.setattr(media_services, "_client", lambda endpoint=None: client)
        monkeypatch.setattr(media_services, "_signing_client", lambda: client)
        return client

    return install


_key_sequence = count()


def _pending(**kwargs) -> MediaObject:
    # `bucket_key` is unique — one object is one key in the bucket.
    return MediaObject.objects.create(
        kind=kwargs.pop("kind", "image"),
        original_filename="photo.jpg",
        mime="image/jpeg",
        size=kwargs.pop("size", 1024),
        bucket_key=kwargs.pop("bucket_key", None) or f"image/pending-{next(_key_sequence)}.jpg",
        uploaded=kwargs.pop("uploaded", False),
    )


# --------------------------------------------------------------------------- #
# confirm_upload — re-verifying what storage actually holds (W-NFR-003)
# --------------------------------------------------------------------------- #
def test_confirm_rejects_an_object_larger_than_the_cap_whatever_the_client_claimed(stub_storage):
    """The request declared 1 KB; the bytes that landed are over the limit."""
    stub_storage(stat=_StoredObject(size=settings.MEDIA_MAX_UPLOAD_BYTES + 1, content_type="image/jpeg"))
    media = _pending()

    result = MediaService.confirm_upload(UserFactory(), media.id)

    assert result["error_code"] == "VALIDATION_ERROR"
    assert "maximum allowed size" in result["message"]
    media.refresh_from_db()
    assert media.uploaded is False  # nothing is confirmed on a refusal


def test_confirm_rejects_a_content_type_the_kind_does_not_allow(stub_storage):
    """The declared MIME was image/jpeg; what landed is an executable."""
    stub_storage(stat=_StoredObject(size=2048, content_type="application/x-msdownload"))
    media = _pending()

    result = MediaService.confirm_upload(UserFactory(), media.id)

    assert result["error_code"] == "VALIDATION_ERROR"
    assert "application/x-msdownload" in result["message"]
    media.refresh_from_db()
    assert media.uploaded is False


def test_confirm_accepts_a_matching_object_and_records_the_stored_size(stub_storage):
    stub_storage(stat=_StoredObject(size=4096, content_type="image/jpeg"))
    media = _pending(size=1024)

    result = MediaService.confirm_upload(UserFactory(), media.id)

    assert result["success"] is True
    media.refresh_from_db()
    assert media.uploaded is True
    assert media.size == 4096  # storage is the authority, not the client's claim


def test_confirm_survives_a_missing_broker(stub_storage, monkeypatch):
    """Image post-processing is best-effort: no broker must not fail the upload."""
    stub_storage(stat=_StoredObject(size=2048, content_type="image/jpeg"))
    from media_svc import tasks

    def explode(_media_id):
        raise OSError("connection refused")

    monkeypatch.setattr(tasks.process_image_task, "delay", explode)

    assert MediaService.confirm_upload(UserFactory(), _pending().id)["success"] is True


def test_confirm_requires_authentication_and_an_existing_record(stub_storage):
    from django.contrib.auth.models import AnonymousUser

    stub_storage(stat=_StoredObject(size=1, content_type="image/jpeg"))
    assert MediaService.confirm_upload(AnonymousUser(), _pending().id)["error_code"] == "UNAUTHORIZED"
    assert MediaService.confirm_upload(UserFactory(), "0192dead-beef-7000-8000-000000000000")["error_code"] == "NOT_FOUND"


# --------------------------------------------------------------------------- #
# read_bytes — the Tier-B seam (SAD §13)
# --------------------------------------------------------------------------- #
def test_read_bytes_returns_the_object_and_always_releases_the_connection(stub_storage):
    body = _Body(b"\xff\xd8jpeg-bytes")
    stub_storage(body=body)
    media = _pending(uploaded=True, bucket_key="image/sheet.jpg")

    assert MediaService.read_bytes(media.id) == b"\xff\xd8jpeg-bytes"
    assert body.closed and body.released


def test_read_bytes_answers_none_rather_than_raising_inside_a_worker(stub_storage):
    """A missing object is a state the extraction job records, not an exception."""
    stub_storage(error=OSError("storage unreachable"))
    media = _pending(uploaded=True)

    assert MediaService.read_bytes(media.id) is None
    assert MediaService.read_bytes("0192dead-beef-7000-8000-000000000000") is None
    assert MediaService.read_bytes(_pending(uploaded=False).id) is None  # never confirmed


# --------------------------------------------------------------------------- #
# The read helpers other modules compose with
# --------------------------------------------------------------------------- #
def test_resolve_download_urls_signs_only_uploaded_objects(stub_storage):
    stub_storage()
    uploaded = _pending(uploaded=True, bucket_key="image/one.jpg")
    unconfirmed = _pending(uploaded=False, bucket_key="image/two.jpg")

    urls = MediaService.resolve_download_urls([uploaded.id, unconfirmed.id])

    assert str(uploaded.id) in urls
    assert str(unconfirmed.id) not in urls
    assert MediaService.resolve_download_urls([]) == {}
    # W-NFR-003 / P-ADR-008: the signature is short-lived, always ≤ 15 minutes.
    assert "X-Amz-Expires=900" in urls[str(uploaded.id)]


def test_resolve_display_urls_signs_the_thumbnail_beside_the_original(stub_storage):
    """The picker's helper (W-REP-016): a sixteen-page register on one screen.

    `resolve_download_urls` signs the original and only the original, which is the
    wrong object for a grid — the thumbnail is 400px and the original is a
    several-megabyte photograph of a sheet. Both come back from one signing client,
    and an object still being processed has no thumbnail yet, so the caller falls
    back to the original rather than rendering a hole.
    """
    stub_storage()
    with_thumb = _pending(uploaded=True, bucket_key="image/sheet.jpg")
    with_thumb.thumbnail_key = "image/sheet-thumb.jpg"
    with_thumb.save(update_fields=["thumbnail_key"])
    processing = _pending(uploaded=True, bucket_key="image/fresh.jpg")
    unconfirmed = _pending(uploaded=False, bucket_key="image/never.jpg")

    urls = MediaService.resolve_display_urls([with_thumb.id, processing.id, unconfirmed.id])

    assert set(urls) == {str(with_thumb.id), str(processing.id)}
    assert "image/sheet.jpg" in urls[str(with_thumb.id)]["url"]
    assert "image/sheet-thumb.jpg" in urls[str(with_thumb.id)]["thumbnail_url"]
    # Mid-processing: the original, and no thumbnail key to fall back from.
    assert "thumbnail_url" not in urls[str(processing.id)]
    # W-NFR-003 / P-ADR-008: every signature is short-lived.
    assert "X-Amz-Expires=900" in urls[str(with_thumb.id)]["thumbnail_url"]
    assert MediaService.resolve_display_urls([]) == {}
    assert MediaService.resolve_display_urls([None, ""]) == {}


def test_get_size_reports_only_uploaded_objects(stub_storage):
    stub_storage()
    assert MediaService.get_size(_pending(uploaded=True, size=2048).id) == 2048
    assert MediaService.get_size(_pending(uploaded=False).id) is None


def test_put_bytes_stores_server_generated_output_and_returns_a_signed_url(stub_storage):
    """Rendered exports (PDF/XLSX) go to the bucket the same way uploads do."""
    client = stub_storage()

    url = MediaService.put_bytes("exports/weekly.pdf", b"%PDF-1.7", "application/pdf")

    assert client.put_calls == [{"key": "exports/weekly.pdf", "length": 8, "content_type": "application/pdf", "data": b"%PDF-1.7"}]
    assert url.startswith("https://storage.test/")
    assert MediaService.signed_url("exports/weekly.pdf").startswith("https://storage.test/")


def test_describe_reports_metadata_without_minting_a_url(stub_storage):
    """Some callers need the size/mime and must not be handed a signed URL for it."""
    stub_storage()
    media = _pending(uploaded=True, size=333)

    described = MediaService.describe(media.id)

    assert described["success"] is True
    assert described["data"]["size"] == 333
    assert "url" not in described["data"]
    assert MediaService.describe(_pending(uploaded=False).id)["error_code"] == "NOT_FOUND"


def test_process_image_strips_exif_but_keeps_capture_time(stub_storage):
    """architecture §10.3: orientation applied, capture time and GPS kept, the rest dropped."""
    from PIL import Image

    original = Image.new("RGB", (320, 240), (10, 80, 160))
    exif = Image.Exif()
    exif[0x9003] = "2026:08:03 09:15:00"  # DateTimeOriginal — kept
    exif[0x010F] = "SecretCameraMaker"  # Make — dropped
    buf = io.BytesIO()
    original.save(buf, format="JPEG", exif=exif.tobytes())

    client = stub_storage(body=_Body(buf.getvalue()))
    media = _pending(uploaded=True, bucket_key="image/exif.jpg")

    result = media_services.process_image(media.id)

    assert result["success"] is True
    assert (result["data"]["width"], result["data"]["height"]) == (320, 240)
    stored = Image.open(io.BytesIO(client.put_calls[0]["data"])).getexif()
    assert stored.get(0x9003) == "2026:08:03 09:15:00"
    assert 0x010F not in stored
