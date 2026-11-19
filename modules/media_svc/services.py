"""
MediaSvc service layer — the module's public interface (W-BE-001).

The upload flow keeps large bytes off the API process (P-ADR-008):
  1. request_upload → validate MIME/size, create a pending MediaObject, return a
     signed PUT URL (TTL ≤ 15 min, W-NFR-003);
  2. client PUTs the bytes straight to MinIO;
  3. confirm_upload → verify the object landed, mark uploaded, and (for images)
     enqueue EXIF-strip + thumbnail.

Other modules resolve a media id to a short-lived signed GET URL via
`resolve_download_urls` — they never touch the bucket or import this model.
"""

import io
import logging
from datetime import timedelta
from typing import Any, Iterable, Optional

from django.conf import settings

from common.mixins import uuid7

from .enums import MediaKind
from .models import MediaObject

logger = logging.getLogger(__name__)

# Per-kind MIME allow-lists (W-NFR-003).
ALLOWED_MIME = {
    MediaKind.IMAGE: {"image/jpeg", "image/png", "image/webp"},
    MediaKind.DOCUMENT: {"application/pdf", "image/jpeg", "image/png"},
    MediaKind.OTHER: {"image/jpeg", "image/png", "image/webp", "application/pdf"},
}
_EXT_BY_MIME = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "application/pdf": "pdf"}


def _client(endpoint: Optional[str] = None, *, secure: Optional[bool] = None):
    """A MinIO client from settings (created per call — the client is lightweight)."""
    from minio import Minio

    return Minio(
        endpoint or settings.MINIO_ENDPOINT,
        access_key=settings.MINIO_ACCESS_KEY,
        secret_key=settings.MINIO_SECRET_KEY,
        secure=settings.MINIO_USE_TLS if secure is None else secure,
        # Pinned rather than discovered. Without it the SDK asks the endpoint for the
        # bucket's region before signing — a network round trip on every presign, and an
        # outright failure when signing for a *public* host the API process cannot itself
        # resolve, which is the normal case in the compose stacks.
        region=getattr(settings, "MINIO_REGION", "") or "us-east-1",
    )


def _signing_client():
    """The client used to **presign URLs for browsers**, bound to the public endpoint.

    Signing and storage access are different jobs with different addresses: the API
    process reaches MinIO inside the network (`minio:9000` in compose), while the browser
    reaches it wherever the deployment publishes it. A presigned URL's SigV4 signature
    covers the Host header, so the URL cannot be rewritten afterwards — it must be signed
    for the host the client will actually request (P-ADR-008).

    The **scheme** is signed too, and it differs from the internal one in every real
    deployment: the API reaches storage over plain HTTP inside the Docker network while
    the browser must use HTTPS, or the page blocks the request as mixed content. Hence
    `MINIO_PUBLIC_USE_TLS` rather than reusing `MINIO_USE_TLS`.
    """
    return _client(
        getattr(settings, "MINIO_PUBLIC_ENDPOINT", "") or settings.MINIO_ENDPOINT,
        secure=getattr(settings, "MINIO_PUBLIC_USE_TLS", settings.MINIO_USE_TLS),
    )


def _ttl() -> timedelta:
    # Hard-clamp to ≤ 15 min regardless of env (W-NFR-003 / P-ADR-008) so a
    # misconfigured MINIO_SIGNED_URL_TTL_MINUTES can never widen the window.
    return timedelta(minutes=min(settings.MINIO_SIGNED_URL_TTL_MINUTES, 15))


def storage_ready() -> bool:
    """Can this instance reach its bucket? The readiness probe's storage check.

    Public because `/healthz` must answer for object storage without importing the
    client (P-ADR-008 keeps that here), and because "the bucket exists" is the only
    storage question worth asking before serving traffic — a media upload that cannot
    land is an outage the API would otherwise discover one user at a time.
    """
    try:
        return bool(_client().bucket_exists(settings.MINIO_BUCKET))
    except Exception:  # noqa: BLE001 — unreachable, misconfigured, or unauthorized
        logger.warning("object storage is not reachable", exc_info=True)
        return False


def _serialize(media: MediaObject, *, with_url: bool = False) -> dict:
    data = {
        "id": str(media.id),
        "kind": media.kind,
        "original_filename": media.original_filename,
        "mime": media.mime,
        "size": media.size,
        "uploaded": media.uploaded,
        "processed": media.processed,
        "width": media.width,
        "height": media.height,
    }
    if with_url and media.uploaded:
        client = _signing_client()
        data["url"] = client.presigned_get_object(settings.MINIO_BUCKET, media.bucket_key, expires=_ttl())
        if media.thumbnail_key:
            data["thumbnail_url"] = client.presigned_get_object(settings.MINIO_BUCKET, media.thumbnail_key, expires=_ttl())
    return data


class MediaService:
    @staticmethod
    def request_upload(requester: Any, data: dict) -> dict:
        if requester is None or not getattr(requester, "is_authenticated", False):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}

        kind = data.get("kind", MediaKind.IMAGE)
        mime = data.get("mime", "")
        size = int(data.get("size", 0))
        filename = data.get("filename", "upload")

        allowed = ALLOWED_MIME.get(kind, set())
        if mime not in allowed:
            return {"success": False, "message": f"MIME type '{mime}' is not allowed for {kind}.", "error_code": "VALIDATION_ERROR"}
        if size <= 0 or size > settings.MEDIA_MAX_UPLOAD_BYTES:
            return {"success": False, "message": f"File size must be between 1 byte and {settings.MEDIA_MAX_UPLOAD_BYTES} bytes.", "error_code": "VALIDATION_ERROR"}

        ext = _EXT_BY_MIME.get(mime, "bin")
        bucket_key = f"{kind}/{uuid7()}.{ext}"
        media = MediaObject.objects.create(
            kind=kind,
            original_filename=filename[:255],
            mime=mime,
            size=size,
            sha256=data.get("sha256", ""),
            bucket_key=bucket_key,
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        upload_url = _signing_client().presigned_put_object(settings.MINIO_BUCKET, bucket_key, expires=_ttl())
        return {
            "success": True,
            "message": "Upload URL issued.",
            "http_status": 201,
            "data": {
                "id": str(media.id),
                "upload_url": upload_url,
                "bucket_key": bucket_key,
                "expires_in": int(_ttl().total_seconds()),
            },
        }

    @staticmethod
    def confirm_upload(requester: Any, media_id: Any) -> dict:
        if requester is None or not getattr(requester, "is_authenticated", False):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        media = MediaObject.objects.filter(id=media_id).first()
        if not media:
            return {"success": False, "message": "Media not found.", "error_code": "NOT_FOUND"}

        try:
            stat = _client().stat_object(settings.MINIO_BUCKET, media.bucket_key)
        except Exception:  # noqa: BLE001 — object not present / not yet uploaded
            return {"success": False, "message": "Upload not found in storage. PUT the file before confirming.", "error_code": "VALIDATION_ERROR"}

        # Re-verify against what was actually stored — the request-time checks trust
        # a client-declared size/MIME, but bytes are PUT straight to MinIO (W-NFR-003).
        if stat.size and stat.size > settings.MEDIA_MAX_UPLOAD_BYTES:
            return {"success": False, "message": "Uploaded file exceeds the maximum allowed size.", "error_code": "VALIDATION_ERROR"}
        stored_type = getattr(stat, "content_type", None)
        allowed = ALLOWED_MIME.get(media.kind, set())
        if stored_type and allowed and stored_type not in allowed:
            return {"success": False, "message": f"Stored content type '{stored_type}' is not allowed for {media.kind}.", "error_code": "VALIDATION_ERROR"}

        media.size = stat.size or media.size
        media.uploaded = True
        media.save(update_fields=["size", "uploaded", "updated_at"])

        if media.kind == MediaKind.IMAGE:
            from .tasks import process_image_task

            try:
                process_image_task.delay(str(media.id))
            except Exception:  # noqa: BLE001 — no broker in some envs; processing is best-effort
                logger.warning("Could not enqueue image processing for %s", media.id)

        return {"success": True, "message": "Upload confirmed.", "data": _serialize(media, with_url=True)}

    @staticmethod
    def get(media_id: Any) -> dict:
        media = MediaObject.objects.filter(id=media_id, uploaded=True).first()
        if not media:
            return {"success": False, "message": "Media not found.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "Media retrieved.", "data": _serialize(media, with_url=True)}

    @staticmethod
    def describe(media_id: Any) -> dict:
        """Metadata for an uploaded object **without** minting a signed URL.

        `get()` always signs, which means a caller that only needs to know "does this
        file exist, and what is it called?" pays a round trip to object storage and
        fails when storage is unreachable. Citing a file as report evidence is exactly
        that kind of caller: the URL is only needed when somebody opens the file.
        """
        media = MediaObject.objects.filter(id=media_id, uploaded=True).first()
        if not media:
            return {"success": False, "message": "Media not found.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "Media retrieved.", "data": _serialize(media)}

    @staticmethod
    def describe_many(media_ids: Iterable[Any]) -> dict[str, dict]:
        """Batch `describe` — {id: metadata}, one query, no signed URLs.

        `forms_engine.display` calls this to name the media a submission's
        `photo`/`voice_note`/`signature` answers point at. A review drawer wants
        the filename, not the bytes, and signing per object would put a round
        trip to storage on a screen that must render even when MinIO is down.
        """
        ids = [str(m) for m in (media_ids or []) if m]
        if not ids:
            return {}
        return {str(media.id): _serialize(media) for media in MediaObject.objects.filter(id__in=ids, uploaded=True)}

    @staticmethod
    def resolve_download_urls(media_ids: Iterable[Any]) -> dict[str, str]:
        """Map each uploaded media id to a short-lived signed GET URL (public helper)."""
        ids = [str(m) for m in media_ids]
        urls: dict[str, str] = {}
        if not ids:
            return urls
        client = _signing_client()
        for media in MediaObject.objects.filter(id__in=ids, uploaded=True):
            urls[str(media.id)] = client.presigned_get_object(settings.MINIO_BUCKET, media.bucket_key, expires=_ttl())
        return urls

    @staticmethod
    def resolve_display_urls(media_ids: Iterable[Any]) -> dict[str, dict]:
        """`{id: {"url", "thumbnail_url"}}` — one signing client for the whole batch.

        `resolve_download_urls` signs the original and nothing else, which is the wrong
        object for a screen showing a sixteen-page register at once: the thumbnail is
        400px and the original is a several-megabyte photograph of a sheet. Both come
        back, because the thumbnail is what a picker displays and the original is what
        opening one has to fetch.

        An object still being processed has no thumbnail yet; the caller falls back to
        the original rather than showing a hole.
        """
        ids = [str(m) for m in (media_ids or []) if m]
        if not ids:
            return {}
        client = _signing_client()
        found: dict[str, dict] = {}
        for media in MediaObject.objects.filter(id__in=ids, uploaded=True):
            entry = {"url": client.presigned_get_object(settings.MINIO_BUCKET, media.bucket_key, expires=_ttl())}
            if media.thumbnail_key:
                entry["thumbnail_url"] = client.presigned_get_object(settings.MINIO_BUCKET, media.thumbnail_key, expires=_ttl())
            found[str(media.id)] = entry
        return found

    @staticmethod
    def get_size(media_id: Any) -> Optional[int]:
        """Byte size of an uploaded object, or None — used to enforce e.g. the 2 MB logo cap."""
        media = MediaObject.objects.filter(id=media_id, uploaded=True).first()
        return media.size if media else None

    @staticmethod
    def read_bytes(media_id: Any) -> Optional[bytes]:
        """The stored object's bytes, or None if there is no such uploaded object.

        For the callers that must actually process a file rather than hand a URL to a
        browser — the Tier-B extraction job reads the photographed sheet this way
        (SAD §13). Returns None rather than raising: a missing object is a state the
        caller records on its job, not an exception in a worker.
        """
        media = MediaObject.objects.filter(id=media_id, uploaded=True).first()
        if not media:
            return None
        response = None
        try:
            response = _client().get_object(settings.MINIO_BUCKET, media.bucket_key)
            return response.read()
        except Exception:  # noqa: BLE001 — storage unreachable or object vanished
            logger.warning("Could not read media %s from storage", media_id, exc_info=True)
            return None
        finally:
            if response is not None:
                response.close()
                response.release_conn()

    @staticmethod
    def put_bytes(key: str, data: bytes, content_type: str) -> str:
        """Store server-generated bytes (e.g. a rendered PDF/export) and return a signed GET URL."""
        _client().put_object(settings.MINIO_BUCKET, key, io.BytesIO(data), length=len(data), content_type=content_type)
        return _signing_client().presigned_get_object(settings.MINIO_BUCKET, key, expires=_ttl())

    @staticmethod
    def signed_url(key: str) -> str:
        """A fresh short-lived signed GET URL for an arbitrary stored object key."""
        return _signing_client().presigned_get_object(settings.MINIO_BUCKET, key, expires=_ttl())

    @staticmethod
    def read_key_bytes(key: str) -> Optional[bytes]:
        """The bytes behind a server-generated object key, or None if unreadable.

        The counterpart to `put_bytes`: server-generated artefacts (rendered exports)
        are stored under a bare key with no `MediaObject` row, so `read_bytes` — which
        starts from a media id — cannot reach them.

        This exists so the API can *stream* such an artefact instead of handing the
        browser a presigned URL to a different origin. A cross-origin download needs
        the media host, its CORS headers and the page's `connect-src` all to line up,
        and when any of them does not the fetch rejects with nothing to show the user
        (W-SYS-031). Same-origin is one moving part instead of four.
        """
        response = None
        try:
            response = _client().get_object(settings.MINIO_BUCKET, key)
            return response.read()
        except Exception:  # noqa: BLE001 — storage unreachable or object vanished
            logger.warning("Could not read object %s from storage", key, exc_info=True)
            return None
        finally:
            if response is not None:
                response.close()
                response.release_conn()


def process_image(media_id: Any) -> dict:
    """
    EXIF-strip (keep capture time + intentional geotag per architecture §10.3) and
    generate a thumbnail. Synchronous core so it is testable without a broker.
    """
    from PIL import Image, ImageOps

    media = MediaObject.objects.filter(id=media_id, uploaded=True).first()
    if not media:
        return {"success": False, "message": "Media not found.", "error_code": "NOT_FOUND"}

    client = _client()
    response = client.get_object(settings.MINIO_BUCKET, media.bucket_key)
    try:
        raw = response.read()
    finally:
        response.close()
        response.release_conn()

    src = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))  # apply orientation, then drop EXIF
    media.width, media.height = src.size

    # Keep only capture time + GPS from the original EXIF; drop everything else.
    kept_exif = Image.Exif()
    try:
        original = Image.open(io.BytesIO(raw)).getexif()
        for tag in (0x0132, 0x9003, 0x9004):  # DateTime, DateTimeOriginal, DateTimeDigitized
            if tag in original:
                kept_exif[tag] = original[tag]
        gps_ifd = original.get_ifd(0x8825)  # GPSInfo
        if gps_ifd:
            kept_exif[0x8825] = gps_ifd
    except Exception:  # noqa: BLE001 — missing/malformed EXIF is fine
        pass

    fmt = "PNG" if media.mime == "image/png" else ("WEBP" if media.mime == "image/webp" else "JPEG")
    clean = io.BytesIO()
    save_kwargs = {} if fmt == "PNG" else {"exif": kept_exif.tobytes()}
    to_save = src.convert("RGB") if fmt == "JPEG" else src
    to_save.save(clean, format=fmt, **save_kwargs)
    clean_bytes = clean.getvalue()
    client.put_object(settings.MINIO_BUCKET, media.bucket_key, io.BytesIO(clean_bytes), length=len(clean_bytes), content_type=media.mime)

    thumb = src.copy()
    thumb.thumbnail((400, 400))
    thumb_io = io.BytesIO()
    thumb.convert("RGB").save(thumb_io, format="JPEG", quality=82)
    thumb_bytes = thumb_io.getvalue()
    thumb_key = f"thumbnails/{media.id}.jpg"
    client.put_object(settings.MINIO_BUCKET, thumb_key, io.BytesIO(thumb_bytes), length=len(thumb_bytes), content_type="image/jpeg")

    media.thumbnail_key = thumb_key
    media.size = len(clean_bytes)
    media.processed = True
    media.save(update_fields=["width", "height", "thumbnail_key", "size", "processed", "updated_at"])
    return {"success": True, "message": "Image processed.", "data": _serialize(media, with_url=True)}
