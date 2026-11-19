"""Production settings — hardened defaults on top of base."""

import os

from .base import *  # noqa: F401,F403

DEBUG = False

ALLOWED_HOSTS = os.getenv("ALLOWED_HOSTS", "").split(",")

SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

# The refresh-token cookie must only travel over HTTPS in production.
JWT_COOKIE_SECURE = True
SECURE_SSL_REDIRECT = os.getenv("SECURE_SSL_REDIRECT", "True") in ("True", "true", "1")

# …but never for the readiness probe.
#
# `SECURE_PROXY_SSL_HEADER` lets Django recognise proxied traffic as secure from
# `X-Forwarded-Proto`, which the edge sets on everything it forwards. An **active
# health check is not forwarded traffic** — it is a synthetic request the edge makes
# on its own, carrying only the headers it was told to add. So the probe arrived
# looking insecure, Django answered `301` to https, the edge (which wants 2xx)
# concluded its only upstream was down, and every real request got a 503 while the
# application was perfectly healthy. Observed on a live deployment (2026-07-31).
#
# Exempting the probe fixes it for *any* edge — Caddy, the nginx profile, a load
# balancer, an uptime monitor on the internal network — rather than depending on each
# one remembering to spoof a header. Nothing is exposed by it: the endpoint is
# deliberately terse and unauthenticated, and the edge redirects http→https before a
# plain-HTTP request could ever reach Django.
SECURE_REDIRECT_EXEMPT = [r"^healthz$"]
SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "3600"))
SECURE_HSTS_INCLUDE_SUBDOMAINS = os.getenv("SECURE_HSTS_INCLUDE_SUBDOMAINS", "True") in ("True", "true", "1")
SECURE_HSTS_PRELOAD = os.getenv("SECURE_HSTS_PRELOAD", "True") in ("True", "true", "1")
