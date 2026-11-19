"""
Refdata API endpoints — thin views only (no business logic).

Pattern: serializer validates → service does the work → APIResponse.from_service.
Reads are available to any authenticated session (dropdowns); writes are gated
inside the services by `manage_reference_data`.
"""

from django.http import HttpResponse
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from common.exceptions import APIResponse
from common.http import client_ip
from common.search import list_filters

from ...import_parse import parse_upload
from ...models import LGA, Settlement, State, Ward
from ...serializers import (
    OptionItemInputSerializer,
    OptionListInputSerializer,
    ReferenceEntryInputSerializer,
    ReorderSerializer,
)
from ...services import GeoImportService, GeoService, OptionListService, RegistryImportService, RegistryService

#: Per-registry attributes outside the shared entry body (`lga_id` is health facilities').
REGISTRY_EXTRA_FIELDS = ("acronym", "facility_type", "lga_id")

GEO_MODELS = {"states": State, "lgas": LGA, "wards": Ward, "settlements": Settlement}


class _Base(APIView):
    permission_classes = [IsAuthenticated]


def _stream(result: dict) -> HttpResponse:
    """Stream a rendered {bytes, content_type, filename} file, or the error envelope.

    A local copy of reporting's helper — `reporting` is a higher import-linter layer
    and must not be imported here.
    """
    if not result["success"]:
        return APIResponse.from_service(result)
    data = result["data"]
    response = HttpResponse(data["bytes"], content_type=data["content_type"])
    response["Content-Disposition"] = f'attachment; filename="{data["filename"]}"'
    return response


# --------------------------------------------------------------------------- #
# Geo hierarchy
# --------------------------------------------------------------------------- #
class StatesView(_Base):
    @extend_schema(tags=["refdata-geo"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(GeoService.list_states(request.user))


class StateLGAsView(_Base):
    @extend_schema(tags=["refdata-geo"], responses={200: None})
    def get(self, request, state_id):
        return APIResponse.from_service(GeoService.list_lgas(request.user, state_id))

    @extend_schema(tags=["refdata-geo"], request=ReferenceEntryInputSerializer, responses={201: None})
    def post(self, request, state_id):
        s = ReferenceEntryInputSerializer(data=request.data)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(GeoService.create_lga(request.user, state_id, s.validated_data, ip=client_ip(request)))


class LGAWardsView(_Base):
    @extend_schema(tags=["refdata-geo"], responses={200: None})
    def get(self, request, lga_id):
        return APIResponse.from_service(GeoService.list_wards(request.user, lga_id))

    @extend_schema(tags=["refdata-geo"], request=ReferenceEntryInputSerializer, responses={201: None})
    def post(self, request, lga_id):
        s = ReferenceEntryInputSerializer(data=request.data)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(GeoService.create_ward(request.user, lga_id, s.validated_data, ip=client_ip(request)))


class WardSettlementsView(_Base):
    @extend_schema(tags=["refdata-geo"], responses={200: None})
    def get(self, request, ward_id):
        return APIResponse.from_service(GeoService.list_settlements(request.user, ward_id))

    @extend_schema(tags=["refdata-geo"], request=ReferenceEntryInputSerializer, responses={201: None})
    def post(self, request, ward_id):
        s = ReferenceEntryInputSerializer(data=request.data)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(GeoService.create_settlement(request.user, ward_id, s.validated_data, ip=client_ip(request)))


class GeoNodeDetailView(_Base):
    def _model(self, kind):
        return GEO_MODELS.get(kind)

    @extend_schema(tags=["refdata-geo"], request=ReferenceEntryInputSerializer, responses={200: None})
    def patch(self, request, kind, node_id):
        model = self._model(kind)
        if not model:
            return APIResponse.not_found("Unknown geo level.")
        s = ReferenceEntryInputSerializer(data=request.data, partial=True)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(GeoService.update_node(request.user, model, node_id, s.validated_data, ip=client_ip(request)))

    @extend_schema(tags=["refdata-geo"], responses={200: None})
    def delete(self, request, kind, node_id):
        model = self._model(kind)
        if not model:
            return APIResponse.not_found("Unknown geo level.")
        return APIResponse.from_service(GeoService.delete_node(request.user, model, node_id, ip=client_ip(request)))


class GeoNodeActiveView(_Base):
    @extend_schema(tags=["refdata-geo"], request=None, responses={200: None})
    def post(self, request, kind, node_id, active):
        model = GEO_MODELS.get(kind)
        if not model:
            return APIResponse.not_found("Unknown geo level.")
        return APIResponse.from_service(GeoService.set_active(request.user, model, node_id, active == "activate", ip=client_ip(request)))


class GeoImportView(_Base):
    @extend_schema(tags=["refdata-geo"], request=None, responses={200: None})
    def post(self, request, target):
        commit = str(request.query_params.get("commit", "")).lower() in ("1", "true", "yes")
        upload = request.FILES.get("file")
        source = None
        if upload is not None:
            try:
                rows, source = parse_upload(upload)
            except ValueError as exc:
                return APIResponse.validation_error({"file": [str(exc)]})
        else:
            rows = request.data.get("rows", [])
            commit = commit or bool(request.data.get("commit"))
        return APIResponse.from_service(GeoImportService.import_rows(request.user, target, rows, commit, ip=client_ip(request), source=source))


class GeoImportTemplateView(_Base):
    @extend_schema(tags=["refdata-geo"], responses={200: None})
    def get(self, request, target):
        parent_id = request.query_params.get("parent") or None
        return _stream(GeoImportService.build_template(request.user, target, parent_id=parent_id))


# --------------------------------------------------------------------------- #
# Flat registries
# --------------------------------------------------------------------------- #
class RegistryView(_Base):
    @extend_schema(tags=["refdata-registry"], responses={200: None})
    def get(self, request, kind):
        return APIResponse.from_service(RegistryService.list_entries(request.user, kind, list_filters(request.query_params, ("search", "status"))))

    @extend_schema(tags=["refdata-registry"], request=ReferenceEntryInputSerializer, responses={201: None})
    def post(self, request, kind):
        s = ReferenceEntryInputSerializer(data=request.data)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        data = {**s.validated_data, **{k: v for k, v in request.data.items() if k in REGISTRY_EXTRA_FIELDS}}
        return APIResponse.from_service(RegistryService.create_entry(request.user, kind, data, ip=client_ip(request)))


class RegistryDetailView(_Base):
    @extend_schema(tags=["refdata-registry"], request=ReferenceEntryInputSerializer, responses={200: None})
    def patch(self, request, kind, entry_id):
        s = ReferenceEntryInputSerializer(data=request.data, partial=True)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        data = {**s.validated_data, **{k: v for k, v in request.data.items() if k in REGISTRY_EXTRA_FIELDS}}
        return APIResponse.from_service(RegistryService.update_entry(request.user, kind, entry_id, data, ip=client_ip(request)))

    @extend_schema(tags=["refdata-registry"], responses={200: None})
    def delete(self, request, kind, entry_id):
        return APIResponse.from_service(RegistryService.delete_entry(request.user, kind, entry_id, ip=client_ip(request)))


class RegistryActiveView(_Base):
    @extend_schema(tags=["refdata-registry"], request=None, responses={200: None})
    def post(self, request, kind, entry_id, active):
        return APIResponse.from_service(RegistryService.set_active(request.user, kind, entry_id, active == "activate", ip=client_ip(request)))


class RegistryImportView(_Base):
    @extend_schema(tags=["refdata-registry"], request=None, responses={200: None})
    def post(self, request, kind):
        commit = str(request.query_params.get("commit", "")).lower() in ("1", "true", "yes")
        upload = request.FILES.get("file")
        source = None
        if upload is not None:
            try:
                rows, source = parse_upload(upload)
            except ValueError as exc:
                return APIResponse.validation_error({"file": [str(exc)]})
        else:
            rows = request.data.get("rows", [])
            commit = commit or bool(request.data.get("commit"))
        return APIResponse.from_service(RegistryImportService.import_rows(request.user, kind, rows, commit, ip=client_ip(request), source=source))


class RegistryImportTemplateView(_Base):
    @extend_schema(tags=["refdata-registry"], responses={200: None})
    def get(self, request, kind):
        parent_id = request.query_params.get("parent") or None
        return _stream(RegistryImportService.build_template(request.user, kind, parent_id=parent_id))


# --------------------------------------------------------------------------- #
# Option lists
# --------------------------------------------------------------------------- #
class OptionListsView(_Base):
    @extend_schema(tags=["refdata-options"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(OptionListService.list_lists(request.user))

    @extend_schema(tags=["refdata-options"], request=OptionListInputSerializer, responses={201: None})
    def post(self, request):
        s = OptionListInputSerializer(data=request.data)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(OptionListService.create_list(request.user, s.validated_data, ip=client_ip(request)))


class OptionListDetailView(_Base):
    @extend_schema(tags=["refdata-options"], responses={200: None})
    def get(self, request, list_id):
        return APIResponse.from_service(OptionListService.get_list(request.user, list_id))

    @extend_schema(tags=["refdata-options"], request=OptionListInputSerializer, responses={200: None})
    def patch(self, request, list_id):
        s = OptionListInputSerializer(data=request.data, partial=True)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(OptionListService.update_list(request.user, list_id, s.validated_data, ip=client_ip(request)))

    @extend_schema(tags=["refdata-options"], responses={200: None})
    def delete(self, request, list_id):
        return APIResponse.from_service(OptionListService.delete_list(request.user, list_id, ip=client_ip(request)))


class OptionListItemsView(_Base):
    @extend_schema(tags=["refdata-options"], request=OptionItemInputSerializer, responses={201: None})
    def post(self, request, list_id):
        s = OptionItemInputSerializer(data=request.data)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(OptionListService.add_item(request.user, list_id, s.validated_data, ip=client_ip(request)))


class OptionListReorderView(_Base):
    @extend_schema(tags=["refdata-options"], request=ReorderSerializer, responses={200: None})
    def post(self, request, list_id):
        s = ReorderSerializer(data=request.data)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(OptionListService.reorder_items(request.user, list_id, s.validated_data["ids"], ip=client_ip(request)))


class OptionItemDetailView(_Base):
    @extend_schema(tags=["refdata-options"], request=OptionItemInputSerializer, responses={200: None})
    def patch(self, request, item_id):
        s = OptionItemInputSerializer(data=request.data, partial=True)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(OptionListService.update_item(request.user, item_id, s.validated_data, ip=client_ip(request)))

    @extend_schema(tags=["refdata-options"], responses={200: None})
    def delete(self, request, item_id):
        return APIResponse.from_service(OptionListService.delete_item(request.user, item_id, ip=client_ip(request)))


class OptionItemActiveView(_Base):
    @extend_schema(tags=["refdata-options"], request=None, responses={200: None})
    def post(self, request, item_id, active):
        return APIResponse.from_service(OptionListService.set_item_active(request.user, item_id, active == "activate", ip=client_ip(request)))
