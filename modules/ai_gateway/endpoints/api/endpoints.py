"""
AI Gateway API endpoints — thin views only (no business logic).

One route: what can this instance do. Everything else about the AI tier is reached
through the surface that uses it (the Reports Studio drafts a section by calling
`reporting`, which calls down into this module), so there is no general-purpose
"prompt a model" endpoint — and there is not meant to be one.
"""

from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from common.exceptions import APIResponse

from ...services import AIGatewayService


class AICapabilitiesView(APIView):
    """`GET /api/v1/ai/capabilities` — drives every AI affordance in the frontend
    (W-UI-006-style gating). With `AI_TIER=none` it answers 200 with everything
    false: absence of the tier is a supported configuration, not an error."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["ai"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(AIGatewayService.capabilities(request.user))
