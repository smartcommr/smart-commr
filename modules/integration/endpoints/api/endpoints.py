"""
Integration API endpoints — thin views only (no business logic).

Two surfaces, deliberately kept apart:

  * `/api/v1/integration/*` — the operator's administration of the seam (issue,
    rotate, revoke, register webhooks, read the delivery log). Ordinary session
    auth, gated by `manage_integrations` at the service layer.
  * `/api/v1/public/*` — the machine surface the DHIS2 middleware consumes. These
    views authenticate with `IntegrationTokenAuthentication` **only**: a browser
    session cannot reach them at all, which keeps "scoped token" a fact about the
    endpoint rather than a convention.
"""

from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from common.exceptions import APIResponse
from common.http import client_ip
from common.search import list_filters

from ...authentication import IntegrationTokenAuthentication, token_scopes
from ...serializers import FormDefinitionSerializer, TokenIssueSerializer, WebhookPatchSerializer, WebhookSerializer
from ...services import FormReplicationService, IndicatorPushService, PublicReadService, TokenService, WebhookService


class PublicAPIView(APIView):
    """Base for the machine surface: token auth only, throttled as one bucket.

    The rate limit is the platform's own floor; operators are still expected to put
    limits on the reverse proxy (SAD §4.2 — "scoped token, reverse proxy, rate
    limits, identical to a BI tool").
    """

    authentication_classes = [IntegrationTokenAuthentication]
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public_api"


# --------------------------------------------------------------------------- #
# Administration — /api/v1/integration/
# --------------------------------------------------------------------------- #
class TokensView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["integration"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(TokenService.list_tokens(request.user, list_filters(request.query_params, ("search",))))

    @extend_schema(tags=["integration"], request=TokenIssueSerializer, responses={201: None})
    def post(self, request):
        serializer = TokenIssueSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(TokenService.issue(request.user, serializer.validated_data, ip=client_ip(request)))


class TokenDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["integration"], responses={200: None})
    def delete(self, request, token_id):
        return APIResponse.from_service(TokenService.revoke(request.user, token_id, ip=client_ip(request)))


class TokenRotateView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["integration"], request=None, responses={201: None})
    def post(self, request, token_id):
        return APIResponse.from_service(TokenService.rotate(request.user, token_id, ip=client_ip(request)))


class WebhooksView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["integration"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(WebhookService.list_webhooks(request.user, list_filters(request.query_params, ("search",))))

    @extend_schema(tags=["integration"], request=WebhookSerializer, responses={201: None})
    def post(self, request):
        serializer = WebhookSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(WebhookService.create(request.user, serializer.validated_data, ip=client_ip(request)))


class WebhookDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["integration"], request=WebhookPatchSerializer, responses={200: None})
    def patch(self, request, webhook_id):
        serializer = WebhookPatchSerializer(data=request.data, partial=True)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(WebhookService.update(request.user, webhook_id, serializer.validated_data, ip=client_ip(request)))

    @extend_schema(tags=["integration"], responses={200: None})
    def delete(self, request, webhook_id):
        return APIResponse.from_service(WebhookService.delete(request.user, webhook_id, ip=client_ip(request)))


class WebhookRotateSecretView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["integration"], request=None, responses={200: None})
    def post(self, request, webhook_id):
        return APIResponse.from_service(WebhookService.rotate_secret(request.user, webhook_id, ip=client_ip(request)))


class DeliveriesView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["integration"], responses={200: None})
    def get(self, request):
        filters = {key: request.query_params.get(key) for key in ("webhook", "status", "event", "limit") if request.query_params.get(key)}
        return APIResponse.from_service(WebhookService.list_deliveries(request.user, filters))


class DeliveryRetryView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["integration"], request=None, responses={200: None})
    def post(self, request, delivery_id):
        return APIResponse.from_service(WebhookService.retry(request.user, delivery_id, ip=client_ip(request)))


class CatalogueView(APIView):
    """Scope + event registry — what the settings UI offers when issuing a token."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["integration"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(WebhookService.catalogue(request.user))


class IndicatorPushOverviewView(APIView):
    """The Indicators tab: catalogue, subscribers, last and next push (phase 58)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["integration"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(IndicatorPushService.overview(request.user))


class IndicatorPushNowView(APIView):
    """`POST /indicators/push` — the "Push indicators now" button."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["integration"], request=None, responses={200: None})
    def post(self, request):
        return APIResponse.from_service(IndicatorPushService.push_now(request.user, ip=client_ip(request)))


class WebhookSendIndicatorsView(APIView):
    """`POST /webhooks/<id>/send-indicators` — push the snapshot to one endpoint."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["integration"], request=None, responses={200: None})
    def post(self, request, webhook_id):
        return APIResponse.from_service(IndicatorPushService.send_now(request.user, webhook_id, ip=client_ip(request)))


# --------------------------------------------------------------------------- #
# Machine surface — /api/v1/public/
# --------------------------------------------------------------------------- #
class PublicSubmissionsView(PublicAPIView):
    """`GET /api/v1/public/submissions` — approved submissions, checkpoint-cursored."""

    @extend_schema(tags=["public"], responses={200: None})
    def get(self, request):
        filters = {key: request.query_params.get(key) for key in ("cursor", "limit", "tool_code", "project") if request.query_params.get(key)}
        return APIResponse.from_service(PublicReadService.submissions(request.user, token_scopes(request), filters))


class PublicReportFactsView(PublicAPIView):
    """`GET /api/v1/public/report-facts` — approved reports' stamped facts documents."""

    @extend_schema(tags=["public"], responses={200: None})
    def get(self, request):
        filters = {key: request.query_params.get(key) for key in ("cursor", "limit", "template", "project") if request.query_params.get(key)}
        return APIResponse.from_service(PublicReadService.report_facts(request.user, token_scopes(request), filters))


class PublicCampaignAggregatesView(PublicAPIView):
    """`GET /api/v1/public/aggregates/campaign` — dataValueSets-friendly tally aggregates."""

    @extend_schema(tags=["public"], responses={200: None})
    def get(self, request):
        filters = {key: request.query_params.get(key) for key in ("project", "period_type", "date_from", "date_to") if request.query_params.get(key)}
        return APIResponse.from_service(PublicReadService.campaign_aggregates(request.user, token_scopes(request), filters))


class PublicIndicatorAggregatesView(PublicAPIView):
    """`GET /api/v1/public/aggregates/indicators` — the CoMM-R indicator snapshot for a
    monthly range (`period_from`/`period_to`, `yyyyMM`; at most 12 months), optionally
    narrowed by `indicator`, `project`, `state_code`, `lga_code` (phase 60), `ward_code` (phase 61)."""

    @extend_schema(tags=["public"], responses={200: None})
    def get(self, request):
        keys = ("period_from", "period_to", "indicator", "project", "state_code", "lga_code", "ward_code")
        filters = {key: request.query_params.get(key) for key in keys if request.query_params.get(key)}
        return APIResponse.from_service(PublicReadService.indicator_aggregates(request.user, token_scopes(request), filters))


class PublicIndicatorMetadataView(PublicAPIView):
    """`GET /api/v1/public/indicators/metadata` — the catalogue, category codes, option
    lists, org-unit codes and projects the middleware builds its mapping from."""

    @extend_schema(tags=["public"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(PublicReadService.indicator_metadata(request.user, token_scopes(request)))


class PublicFormDefinitionsView(PublicAPIView):
    """`POST /api/v1/public/form-definitions` — the one inbound path (SAD §5.4)."""

    @extend_schema(tags=["public"], request=FormDefinitionSerializer, responses={201: None})
    def post(self, request):
        serializer = FormDefinitionSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(FormReplicationService.receive(request.user, token_scopes(request), serializer.validated_data, ip=client_ip(request)))
