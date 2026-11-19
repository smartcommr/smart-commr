"""
Shared HTTP middleware.

SecurityHeadersMiddleware emits the Content-Security-Policy header (W-NFR-003).
Django's SecurityMiddleware covers HSTS / nosniff / referrer-policy, but has no
CSP knob, so we add one here from settings.CONTENT_SECURITY_POLICY. Kept as a
plain string so ops can override the whole policy via env without code changes.
"""

from django.conf import settings


class SecurityHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
        self.csp = getattr(settings, "CONTENT_SECURITY_POLICY", "")

    def __call__(self, request):
        response = self.get_response(request)
        if self.csp and "Content-Security-Policy" not in response:
            response["Content-Security-Policy"] = self.csp
        return response
