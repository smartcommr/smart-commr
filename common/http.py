"""Small request helpers shared by endpoints (services never see request objects)."""

from typing import Optional


def client_ip(request) -> Optional[str]:
    """Best-effort client IP, honouring the first X-Forwarded-For hop."""
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def stream_file(result: dict):
    """Stream a service's rendered `{bytes, content_type, filename}` file as an
    attachment, or its error envelope (phase 52 — the importers' templates)."""
    from django.http import HttpResponse

    from common.exceptions import APIResponse

    if not result["success"]:
        return APIResponse.from_service(result)
    data = result["data"]
    response = HttpResponse(data["bytes"], content_type=data["content_type"])
    response["Content-Disposition"] = f'attachment; filename="{data["filename"]}"'
    return response


def import_rows_from_request(request) -> tuple:
    """`(rows, commit, source, error_response)` for a template importer's POST.

    A multipart `file` is parsed (`.xlsx` or `.csv`); without one, JSON `rows` are
    taken as-is. `?commit=1` (or a JSON `commit`) writes; anything else is a dry run.
    """
    from common.exceptions import APIResponse
    from common.xlsx_import import parse_upload

    commit = str(request.query_params.get("commit", "")).lower() in ("1", "true", "yes")
    upload = request.FILES.get("file")
    if upload is not None:
        try:
            rows, source = parse_upload(upload)
        except ValueError as exc:
            return None, False, None, APIResponse.validation_error({"file": [str(exc)]})
        return rows, commit, source, None
    commit = commit or bool(request.data.get("commit"))
    return request.data.get("rows", []), commit, None, None
