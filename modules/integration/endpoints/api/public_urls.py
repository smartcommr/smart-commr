"""
The frozen machine surface under /api/v1/public/ — the DHIS2 middleware's build
contract (SAD §4.2: "the single most important interface in the programme").

Paths here are versioned by their base (`/api/v1/public/`) and documented in
`docs/integration-contract-v1.md`. Additive changes reserve new paths; a breaking
change bumps the base, exactly like the mobile sync contract.
"""

from django.urls import path

from .endpoints import PublicCampaignAggregatesView, PublicFormDefinitionsView, PublicIndicatorAggregatesView, PublicIndicatorMetadataView, PublicReportFactsView, PublicSubmissionsView

urlpatterns = [
    path("submissions", PublicSubmissionsView.as_view(), name="public-submissions"),
    path("report-facts", PublicReportFactsView.as_view(), name="public-report-facts"),
    path("aggregates/campaign", PublicCampaignAggregatesView.as_view(), name="public-campaign-aggregates"),
    path("aggregates/indicators", PublicIndicatorAggregatesView.as_view(), name="public-indicator-aggregates"),
    path("indicators/metadata", PublicIndicatorMetadataView.as_view(), name="public-indicator-metadata"),
    path("form-definitions", PublicFormDefinitionsView.as_view(), name="public-form-definitions"),
]
