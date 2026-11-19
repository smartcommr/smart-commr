"""Reference-data routes under /api/v1/refdata/ (SRD §5.3)."""

from django.urls import path

from .endpoints import (
    GeoImportTemplateView,
    GeoImportView,
    GeoNodeActiveView,
    GeoNodeDetailView,
    LGAWardsView,
    OptionItemActiveView,
    OptionItemDetailView,
    OptionListDetailView,
    OptionListItemsView,
    OptionListReorderView,
    OptionListsView,
    RegistryActiveView,
    RegistryDetailView,
    RegistryImportTemplateView,
    RegistryImportView,
    RegistryView,
    StateLGAsView,
    StatesView,
    WardSettlementsView,
)

urlpatterns = [
    # Geo hierarchy
    path("states", StatesView.as_view(), name="refdata-states"),
    path("states/<uuid:state_id>/lgas", StateLGAsView.as_view(), name="refdata-state-lgas"),
    path("lgas/<uuid:lga_id>/wards", LGAWardsView.as_view(), name="refdata-lga-wards"),
    path("wards/<uuid:ward_id>/settlements", WardSettlementsView.as_view(), name="refdata-ward-settlements"),
    path("geo/<str:kind>/<uuid:node_id>", GeoNodeDetailView.as_view(), name="refdata-geo-detail"),
    path("geo/<str:kind>/<uuid:node_id>/<str:active>", GeoNodeActiveView.as_view(), name="refdata-geo-active"),
    path("import/<str:target>", GeoImportView.as_view(), name="refdata-import"),
    path("import/<str:target>/template.xlsx", GeoImportTemplateView.as_view(), name="refdata-import-template"),
    # Flat registries — the literal `import` segments precede the <uuid:entry_id> routes
    path("registries/<str:kind>", RegistryView.as_view(), name="refdata-registry"),
    path("registries/<str:kind>/import", RegistryImportView.as_view(), name="refdata-registry-import"),
    path("registries/<str:kind>/import/template.xlsx", RegistryImportTemplateView.as_view(), name="refdata-registry-import-template"),
    path("registries/<str:kind>/<uuid:entry_id>", RegistryDetailView.as_view(), name="refdata-registry-detail"),
    path("registries/<str:kind>/<uuid:entry_id>/<str:active>", RegistryActiveView.as_view(), name="refdata-registry-active"),
    # Option lists
    path("option-lists", OptionListsView.as_view(), name="refdata-option-lists"),
    path("option-lists/<uuid:list_id>", OptionListDetailView.as_view(), name="refdata-option-list-detail"),
    path("option-lists/<uuid:list_id>/items", OptionListItemsView.as_view(), name="refdata-option-list-items"),
    path("option-lists/<uuid:list_id>/reorder", OptionListReorderView.as_view(), name="refdata-option-list-reorder"),
    path("option-items/<uuid:item_id>", OptionItemDetailView.as_view(), name="refdata-option-item-detail"),
    path("option-items/<uuid:item_id>/<str:active>", OptionItemActiveView.as_view(), name="refdata-option-item-active"),
]
