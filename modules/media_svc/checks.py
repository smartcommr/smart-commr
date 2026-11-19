"""Deployment checks for the browser's route to object storage (P-ADR-008).

Media is PUT and GET **directly between the browser and MinIO** over presigned
URLs, so the signature is minted for `MINIO_PUBLIC_ENDPOINT` — the host the
*browser* will request, which in every real deployment differs from the
`MINIO_ENDPOINT` the API process uses. Leave it unset and it falls back to the
internal endpoint, which is correct for a single-host dev run and silently wrong
everywhere else: URLs get signed for `127.0.0.1:9000`.

The failure that causes is unusually expensive to diagnose, because it does not
look like a configuration problem from either side. The browser cannot reach the
signed host, so **every upload fails and every photograph already stored renders
as a broken icon** — while the API is healthy, the bucket is fine, the object is
intact, and the server log records nothing at all. `img-src`/`connect-src` are
derived from the same setting, so the CSP is wrong in the same breath. A user
testing session reported exactly this ("I can't upload an organization photo, and
yesterday's is now broken") and it cost a round trip to place.

So it is checked at startup instead: under `DEBUG=False` a loopback signing host
is never right, and saying so by name beats letting the instance serve broken
images. Registered in `MediaSvcConfig.ready()`; runs on `manage.py check`, which
CI and the deploy runbook both invoke.
"""

from django.conf import settings
from django.core.checks import Error, Warning

#: `deployment` so `manage.py check --deploy` includes these; they are also
#: registered unconditionally, because a broken media host is not a hardening
#: nicety — nothing involving a photograph works without it.
_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "0.0.0.0", "[::1]", "::1")


def _host_of(endpoint: str) -> str:
    """Bare host from a `host:port` endpoint (MinIO endpoints carry no scheme)."""
    return endpoint.rsplit(":", 1)[0].strip() if ":" in endpoint else endpoint.strip()


def check_media_public_endpoint(app_configs, **kwargs):
    if settings.DEBUG:
        return []

    public = (getattr(settings, "MINIO_PUBLIC_ENDPOINT", "") or "").strip()
    internal = (getattr(settings, "MINIO_ENDPOINT", "") or "").strip()
    errors = []

    if not public or public == internal:
        # base.py defaults MINIO_PUBLIC_ENDPOINT to MINIO_ENDPOINT, so "unset" and
        # "same as internal" are the same mistake and get the same message.
        errors.append(
            Error(
                "MINIO_PUBLIC_ENDPOINT is not set, so presigned media URLs are signed "
                f"for the API's own storage address ({internal or 'unset'}).",
                hint=(
                    "Set MINIO_PUBLIC_ENDPOINT to the host the browser reaches object storage at "
                    "(MEDIA_DOMAIN in docker-compose.prod.yml), MINIO_PUBLIC_USE_TLS=True, and "
                    "CSP_MEDIA_ORIGINS to that origin. Without it every upload fails and every "
                    "stored photograph renders as a broken image. See docs/deployment.md §media."
                ),
                id="media_svc.E001",
            )
        )
    elif _host_of(public) in _LOOPBACK_HOSTS:
        errors.append(
            Error(
                f"MINIO_PUBLIC_ENDPOINT is a loopback address ({public}), which no browser "
                "other than one on the server itself can reach.",
                hint="Use the public media hostname (MEDIA_DOMAIN), not the address the API uses internally.",
                id="media_svc.E002",
            )
        )

    if public and public != internal and not getattr(settings, "MINIO_PUBLIC_USE_TLS", False):
        errors.append(
            Warning(
                f"MINIO_PUBLIC_USE_TLS is off, so media URLs are signed as http:// for {public}.",
                hint=(
                    "An HTTPS page blocks those as mixed content (and the CSP refuses them first). "
                    "Set MINIO_PUBLIC_USE_TLS=True unless the site itself is served over plain HTTP."
                ),
                id="media_svc.W001",
            )
        )

    return errors
