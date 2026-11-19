"""
DRF authentication for machine tokens (SAD §4.2).

Thin by design — the same discipline as an endpoint: it pulls the credential out of
the request and hands it to `TokenService.resolve`, which owns lookup, constant-time
comparison, the principal's active check, the last-used stamp and the audit event.

The scheme keyword is `Token`, deliberately not `Bearer`: `Bearer` belongs to the
SPA's JWT (W-SYS-001), and a JWT authenticator that sees an opaque machine secret
raises before this class is ever consulted. Two schemes, no ambiguity:

    Authorization: Bearer <access-jwt>       ← humans, 15-minute lifetime
    Authorization: Token  commr_<id>_<secret>  ← machines, revocable, scoped

The authenticated principal is the *user* the token speaks for, so every service
below sees an ordinary requester and applies its ordinary permission and geo-scope
gates; `request.auth` carries the token, whose scopes narrow that further.
"""

from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed

from common.http import client_ip

KEYWORD = b"token"


class IntegrationTokenAuthentication(BaseAuthentication):
    """Authenticate `Authorization: Token commr_…` as the token's principal."""

    def authenticate(self, request):
        header = get_authorization_header(request).split()
        if not header or header[0].lower() != KEYWORD:
            return None  # not ours — let the next authenticator look
        if len(header) != 2:
            raise AuthenticationFailed("Malformed Token header. Expected 'Authorization: Token <token>'.")

        from .services import TokenService

        token = TokenService.resolve(
            header[1].decode("utf-8", "ignore"),
            path=request.path,
            method=request.method,
            ip=client_ip(request),
        )
        if token is None:
            # One message for unknown, revoked, inactive-principal and mistyped:
            # a caller learns nothing about which tokens exist.
            raise AuthenticationFailed("Invalid or revoked integration token.")
        return (token.principal, token)

    def authenticate_header(self, request):
        return 'Token realm="api"'


def token_scopes(request) -> list:
    """The scopes on the presented token, or `None` for a non-token session.

    Endpoint-layer extraction, like `client_ip`: services take the scope list as
    plain data and never see a request object.
    """
    auth = getattr(request, "auth", None)
    scopes = getattr(auth, "scopes", None)
    return list(scopes) if scopes is not None else None
