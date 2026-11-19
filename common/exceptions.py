"""
Common Exceptions and API Response Utilities

Provides:
- APIResponse: Standardized API response builder used across all endpoints.

Response format:
    {
        "status": bool,        # True for success, False for error
        "message": str,        # Human-readable message
        "data": Any,           # Response payload (None on errors)
        "error_code": str      # Machine-readable code (errors only)
    }

Service layer convention:
    Services return plain dicts:
        {"success": True, "message": "...", "data": {...}}
        {"success": False, "message": "...", "error_code": "NOT_FOUND"}
    Endpoints convert them with APIResponse.from_service(result).
"""

from typing import Any, Dict, Optional

from rest_framework import status
from rest_framework.response import Response


class APIResponse:
    @staticmethod
    def success(message: str, data: Any = None, http_status: int = status.HTTP_200_OK) -> Response:
        return Response(
            data={"status": True, "message": message, "data": data},
            status=http_status,
        )

    @staticmethod
    def created(message: str, data: Any = None) -> Response:
        return APIResponse.success(message, data, status.HTTP_201_CREATED)

    @staticmethod
    def error(
        message: str,
        data: Any = None,
        error_code: Optional[str] = None,
        http_status: int = status.HTTP_400_BAD_REQUEST,
    ) -> Response:
        response_data: Dict[str, Any] = {"status": False, "message": message, "data": data}
        if error_code:
            response_data["error_code"] = error_code
        return Response(data=response_data, status=http_status)

    @staticmethod
    def validation_error(errors: Dict[str, Any]) -> Response:
        return APIResponse.error("Validation failed", data=errors, error_code="VALIDATION_ERROR")

    @staticmethod
    def not_found(message: str = "Resource not found") -> Response:
        return APIResponse.error(message, error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

    @staticmethod
    def unauthorized(message: str = "Unauthorized") -> Response:
        return APIResponse.error(message, error_code="UNAUTHORIZED", http_status=status.HTTP_401_UNAUTHORIZED)

    @staticmethod
    def forbidden(message: str = "Forbidden") -> Response:
        return APIResponse.error(message, error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

    @staticmethod
    def rate_limited(message: str = "Too many requests") -> Response:
        return APIResponse.error(message, error_code="RATE_LIMIT_EXCEEDED", http_status=status.HTTP_429_TOO_MANY_REQUESTS)

    @staticmethod
    def server_error(message: str = "An error occurred") -> Response:
        return APIResponse.error(message, error_code="INTERNAL_ERROR", http_status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @staticmethod
    def from_service(result: Dict[str, Any]) -> Response:
        """Convert a service layer result dict to an HTTP response."""
        success = result.get("success", False)
        message = result.get("message", "")
        data = result.get("data")
        error_code = result.get("error_code")

        if success:
            http_status = result.get("http_status", status.HTTP_200_OK)
            return APIResponse.success(message=message, data=data, http_status=http_status)

        error_status_map = {
            "NOT_FOUND": status.HTTP_404_NOT_FOUND,
            "UNAUTHORIZED": status.HTTP_401_UNAUTHORIZED,
            "INVALID_TOKEN": status.HTTP_401_UNAUTHORIZED,
            "TOKEN_EXPIRED": status.HTTP_401_UNAUTHORIZED,
            "INVALID_CREDENTIALS": status.HTTP_401_UNAUTHORIZED,
            "ACCOUNT_LOCKED": status.HTTP_403_FORBIDDEN,
            "FORBIDDEN": status.HTTP_403_FORBIDDEN,
            "VALIDATION_ERROR": status.HTTP_400_BAD_REQUEST,
            "DUPLICATE": status.HTTP_409_CONFLICT,
            "INVALID_TRANSITION": status.HTTP_409_CONFLICT,
            # A commit refused because a mandatory human review is unfinished
            # (P-ADR-007 — the Tier-B attendance path's full-sheet review lock).
            "REVIEW_INCOMPLETE": status.HTTP_409_CONFLICT,
            "STALE_ROW_VERSION": status.HTTP_409_CONFLICT,
            "STALE_PLAN_VERSION": status.HTTP_409_CONFLICT,
            # Asked for the result of something still being produced — a large tabular
            # export rendering on a worker (W-SYS-031). Distinct from a failure on
            # purpose: told "failed", a user starts the whole export again.
            "NOT_READY": status.HTTP_409_CONFLICT,
            "RATE_LIMIT_EXCEEDED": status.HTTP_429_TOO_MANY_REQUESTS,
            "SERVICE_UNAVAILABLE": status.HTTP_503_SERVICE_UNAVAILABLE,
            "INTERNAL_ERROR": status.HTTP_500_INTERNAL_SERVER_ERROR,
        }
        http_status = error_status_map.get(error_code, status.HTTP_400_BAD_REQUEST)
        return APIResponse.error(message=message, data=data, error_code=error_code, http_status=http_status)
