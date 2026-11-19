"""Signed-URL issuance validation + the confirm/process integration flow (W-NFR-003, P-ADR-008)."""

import io
import urllib.request

import pytest
from django.conf import settings

from common.testing import requires_minio
from identity.tests.factories import UserFactory
from media_svc.models import MediaObject
from media_svc.services import MediaService, process_image
from media_svc.tests.factories import MediaObjectFactory

pytestmark = pytest.mark.django_db


def test_request_upload_issues_signed_url_within_ttl():
    res = MediaService.request_upload(UserFactory(), {"filename": "p.jpg", "mime": "image/jpeg", "size": 2048, "kind": "image"})
    assert res["success"] is True
    assert res["http_status"] == 201
    assert res["data"]["upload_url"].startswith("http")
    assert settings.MINIO_BUCKET in res["data"]["upload_url"]
    # W-NFR-003: TTL ≤ 15 min.
    assert res["data"]["expires_in"] <= 15 * 60


def test_signed_urls_are_signed_for_the_public_endpoint_not_the_internal_one(settings):
    """A URL the browser cannot resolve is not a URL (P-ADR-008).

    In the compose stacks the API reaches MinIO at `minio:9000` while the browser reaches
    a published host, and a presigned URL's SigV4 signature covers the Host header — so
    the address has to be chosen *at signing time*, not patched afterwards. Both the PUT
    the client uploads to and the GET it renders come from the public endpoint.
    """
    settings.MINIO_ENDPOINT = "minio:9000"
    settings.MINIO_PUBLIC_ENDPOINT = "storage.example.test:9000"
    user = UserFactory()

    issued = MediaService.request_upload(user, {"filename": "p.jpg", "mime": "image/jpeg", "size": 2048, "kind": "image"})
    assert "storage.example.test:9000" in issued["data"]["upload_url"]
    assert "minio:9000" not in issued["data"]["upload_url"]

    MediaObject.objects.filter(id=issued["data"]["id"]).update(uploaded=True)
    urls = MediaService.resolve_download_urls([issued["data"]["id"]])
    assert "storage.example.test:9000" in urls[issued["data"]["id"]]


def test_the_public_endpoint_defaults_to_the_internal_one(settings):
    """One host is the common case (a single machine), and it must need no configuration."""
    settings.MINIO_ENDPOINT = "127.0.0.1:9000"
    settings.MINIO_PUBLIC_ENDPOINT = ""

    issued = MediaService.request_upload(UserFactory(), {"filename": "p.jpg", "mime": "image/jpeg", "size": 2048, "kind": "image"})

    assert "127.0.0.1:9000" in issued["data"]["upload_url"]


def test_request_upload_rejects_disallowed_mime():
    res = MediaService.request_upload(UserFactory(), {"filename": "a.gif", "mime": "image/gif", "size": 2048, "kind": "image"})
    assert res["error_code"] == "VALIDATION_ERROR"


def test_request_upload_rejects_oversize():
    res = MediaService.request_upload(UserFactory(), {"filename": "big.jpg", "mime": "image/jpeg", "size": settings.MEDIA_MAX_UPLOAD_BYTES + 1, "kind": "image"})
    assert res["error_code"] == "VALIDATION_ERROR"


def test_request_upload_requires_auth():
    from django.contrib.auth.models import AnonymousUser

    assert MediaService.request_upload(AnonymousUser(), {"filename": "p.jpg", "mime": "image/jpeg", "size": 1, "kind": "image"})["error_code"] == "UNAUTHORIZED"


def test_confirm_before_upload_fails():
    media = MediaObject.objects.create(kind="image", original_filename="x.jpg", mime="image/jpeg", size=10, bucket_key="image/never-uploaded.jpg")
    res = MediaService.confirm_upload(UserFactory(), media.id)
    assert res["error_code"] == "VALIDATION_ERROR"  # object not in storage


@requires_minio
def test_full_upload_confirm_and_process_image():
    user = UserFactory()
    img_bytes = _jpeg_bytes()
    issued = MediaService.request_upload(user, {"filename": "photo.jpg", "mime": "image/jpeg", "size": len(img_bytes), "kind": "image"})
    _put(issued["data"]["upload_url"], img_bytes, "image/jpeg")

    confirmed = MediaService.confirm_upload(user, issued["data"]["id"])
    assert confirmed["success"] is True
    assert confirmed["data"]["uploaded"] is True
    assert "url" in confirmed["data"]

    processed = process_image(issued["data"]["id"])
    assert processed["success"] is True
    assert processed["data"]["width"] == 320
    assert processed["data"]["height"] == 240
    assert "thumbnail_url" in processed["data"]


def _jpeg_bytes() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (320, 240), (10, 80, 160)).save(buf, format="JPEG")
    return buf.getvalue()


def _put(url: str, data: bytes, content_type: str) -> None:
    req = urllib.request.Request(url, data=data, method="PUT", headers={"Content-Type": content_type})
    urllib.request.urlopen(req)


# --- Public vs internal endpoint (P-ADR-008, phase 25 deployment drill) ------ #
def test_signed_urls_use_the_public_scheme_not_the_internal_one(settings):
    """The browser's scheme and the API's differ in every real deployment.

    The API reaches MinIO over plain HTTP inside the Docker network; the browser must
    use HTTPS or the page — served over TLS — blocks the request as mixed content, and
    the instance's own CSP blocks it first. A single `MINIO_USE_TLS` could not express
    both, and the consequence was not subtle: production had no working media at all,
    uploads failing and every photograph rendering as a broken icon.
    """
    settings.MINIO_ENDPOINT = "minio:9000"
    settings.MINIO_USE_TLS = False  # API → storage, inside the network
    settings.MINIO_PUBLIC_ENDPOINT = "media.example.org"
    settings.MINIO_PUBLIC_USE_TLS = True  # browser → storage, through the edge

    issued = MediaService.request_upload(UserFactory(), {"filename": "p.jpg", "mime": "image/jpeg", "size": 2048, "kind": "image"})

    url = issued["data"]["upload_url"]
    assert url.startswith("https://media.example.org/"), url
    assert "minio:9000" not in url


def test_the_public_tls_flag_defaults_to_the_internal_one(settings):
    """Single-host development, where both are the same address, needs no extra config."""
    settings.MINIO_ENDPOINT = "127.0.0.1:9000"
    settings.MINIO_PUBLIC_ENDPOINT = "127.0.0.1:9000"
    settings.MINIO_USE_TLS = False
    settings.MINIO_PUBLIC_USE_TLS = False

    issued = MediaService.request_upload(UserFactory(), {"filename": "p.jpg", "mime": "image/jpeg", "size": 2048, "kind": "image"})

    assert issued["data"]["upload_url"].startswith("http://127.0.0.1:9000/")


def test_the_csp_names_the_media_origin_the_browser_will_actually_use(settings):
    """A media origin missing from the CSP renders every photograph as a broken icon
    with nothing in the logs — the Tier-B review screen, whose whole job is comparing
    a transcription against a photograph, is unusable that way."""
    from django.conf import settings as live

    assert live.MINIO_PUBLIC_ENDPOINT in live.CONTENT_SECURITY_POLICY


def test_describe_many_batches_metadata_without_signing(django_assert_num_queries):
    """The display seam wants filenames, not bytes: a review drawer must render
    even when object storage is unreachable, so this never mints a URL."""
    first = MediaObjectFactory(original_filename="clinic.jpg")
    second = MediaObjectFactory(original_filename="signature.png")

    with django_assert_num_queries(1):
        got = MediaService.describe_many([first.id, second.id, first.id])

    assert got[str(first.id)]["original_filename"] == "clinic.jpg"
    assert got[str(second.id)]["original_filename"] == "signature.png"
    assert "url" not in got[str(first.id)]


def test_describe_many_skips_unconfirmed_and_unknown_ids():
    pending = MediaObjectFactory(uploaded=False)
    assert MediaService.describe_many([]) == {}
    assert MediaService.describe_many([pending.id]) == {}
    assert MediaService.describe_many(["0190f3a1-77c4-7a3d-9f10-b2e5cc001111"]) == {}
