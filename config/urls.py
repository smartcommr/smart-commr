from django.conf import settings
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView

from common.health import healthz

DJANGO_ADMIN = [
    path("admin/", admin.site.urls),
]

# Unauthenticated readiness probe for the reverse proxy, uptime monitors and the
# deploy runbook (SAD §8.3). Outside API_URLS on purpose: it is infrastructure, not
# part of the versioned API surface.
OPS_URLS = [
    path("healthz", healthz, name="healthz"),
]

# Route table follows SRD-W §5.3. Modules register here as their phase lands.
API_URLS = [
    path("api/v1/auth/", include("identity.urls")),
    path("api/v1/identity/", include("identity.endpoints.api.admin_urls")),
    path("api/v1/refdata/", include("refdata.urls")),
    path("api/v1/organization/", include("organization.urls")),
    path("api/v1/media/", include("media_svc.urls")),
    path("api/v1/projects/", include("projects.urls")),
    path("api/v1/communities/", include("projects.endpoints.api.community_urls")),
    path("api/v1/forms/", include("forms_engine.urls")),
    path("api/v1/review/", include("workflow.urls")),
    path("api/v1/", include("organization.endpoints.api.tor_urls")),  # tor, tor/versions (MOB-01)
    path("api/v1/", include("mobilization.urls")),  # communities/{id}/…, screenings, dip, plans
    path("api/v1/", include("monitoring.urls")),  # communities/{id}/trackers/…, dissemination-checklists
    path("api/v1/sync/", include("syncapi.urls")),
    path("api/v1/", include("reporting.urls")),  # exports/…, dashboards/…
    path("api/v1/ai/", include("ai_gateway.urls")),  # capabilities (optional tier, SAD §5.5)
    path("api/v1/integration/", include("integration.urls")),  # tokens, webhooks, delivery log
    path("api/v1/notifications/", include("notifications.urls")),  # the bell (phase 56)
    # The machine surface (SAD §4.2). Its own base path, not a sub-path of
    # /integration/, because it is a frozen external contract with a different
    # authentication scheme — see docs/integration-contract-v1.md.
    path("api/v1/public/", include("integration.endpoints.api.public_urls")),
    path("api/v1/audit/", include("audit.urls")),
]

API_DOCS = [
    path("api-auth/", include("rest_framework.urls", namespace="rest_framework")),
    path("api/docs/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/swagger/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("api/docs/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
]

# Catch-all: must come last so API and admin routes take priority.
FRONT_END = [
    path("", include("frontend.urls")),
]

urlpatterns = DJANGO_ADMIN + OPS_URLS + API_URLS + FRONT_END

if settings.DEBUG:
    urlpatterns = DJANGO_ADMIN + OPS_URLS + API_DOCS + API_URLS + FRONT_END
