"""The startup guard on the browser's route to object storage (P-ADR-008).

These assert on a deployment mistake that produces *no* server-side symptom: the
API is healthy, the bucket is fine, the object is intact, and every photograph is a
broken icon because the presigned URL names a host only the server can reach. It
reached real users before it was caught, which is why it is now a check rather than
a paragraph in the runbook.
"""

import pytest
from django.test import override_settings

from media_svc.checks import check_media_public_endpoint


def _ids(messages):
    return sorted(m.id for m in messages)


@override_settings(DEBUG=True, MINIO_ENDPOINT="127.0.0.1:9000", MINIO_PUBLIC_ENDPOINT="")
def test_a_dev_run_is_left_alone():
    """One host, one browser, `localhost` reaches storage — the fallback is correct here."""
    assert check_media_public_endpoint(None) == []


@override_settings(DEBUG=False, MINIO_ENDPOINT="minio:9000", MINIO_PUBLIC_ENDPOINT="", MINIO_PUBLIC_USE_TLS=True)
def test_an_unset_public_endpoint_is_an_error_in_production():
    messages = check_media_public_endpoint(None)
    assert _ids(messages) == ["media_svc.E001"]
    # The message has to name the variable and the consequence: the whole point is
    # that the symptom (broken images) does not point at the cause.
    assert "MINIO_PUBLIC_ENDPOINT" in messages[0].msg
    assert "broken image" in messages[0].hint


@override_settings(DEBUG=False, MINIO_ENDPOINT="minio:9000", MINIO_PUBLIC_ENDPOINT="minio:9000", MINIO_PUBLIC_USE_TLS=True)
def test_a_public_endpoint_equal_to_the_internal_one_is_the_same_mistake():
    """base.py defaults one to the other, so "unset" arrives here as "identical"."""
    assert _ids(check_media_public_endpoint(None)) == ["media_svc.E001"]


@override_settings(DEBUG=False, MINIO_ENDPOINT="minio:9000", MINIO_PUBLIC_ENDPOINT="127.0.0.1:9000", MINIO_PUBLIC_USE_TLS=True)
def test_a_loopback_public_endpoint_is_an_error():
    messages = check_media_public_endpoint(None)
    assert _ids(messages) == ["media_svc.E002"]
    assert "loopback" in messages[0].msg


@override_settings(DEBUG=False, MINIO_ENDPOINT="minio:9000", MINIO_PUBLIC_ENDPOINT="media.commr.example.org", MINIO_PUBLIC_USE_TLS=False)
def test_plain_http_media_on_a_split_host_warns_about_mixed_content():
    assert _ids(check_media_public_endpoint(None)) == ["media_svc.W001"]


@override_settings(DEBUG=False, MINIO_ENDPOINT="minio:9000", MINIO_PUBLIC_ENDPOINT="media.commr.example.org", MINIO_PUBLIC_USE_TLS=True)
def test_a_correctly_configured_deployment_is_silent():
    assert check_media_public_endpoint(None) == []


@override_settings(DEBUG=False, MINIO_ENDPOINT="minio:9000", MINIO_PUBLIC_ENDPOINT="media.localhost", MINIO_PUBLIC_USE_TLS=True)
def test_the_deployment_drill_host_still_passes():
    """`docker/caddy/Caddyfile` documents DOMAIN=localhost + media.localhost as the
    way to rehearse this stack against Caddy's internal CA — that must not trip the
    loopback rule, which looks at the host, not at what it resolves to."""
    assert check_media_public_endpoint(None) == []


@pytest.mark.parametrize(
    "endpoint,expected",
    [("media.example.org:9000", "media.example.org"), ("media.example.org", "media.example.org"), ("127.0.0.1:9000", "127.0.0.1")],
)
def test_host_parsing_drops_the_port(endpoint, expected):
    from media_svc.checks import _host_of

    assert _host_of(endpoint) == expected
