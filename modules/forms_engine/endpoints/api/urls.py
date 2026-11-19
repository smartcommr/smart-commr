"""Forms-engine routes under /api/v1/forms/ (SRD §5.3)."""

from django.urls import path

from .endpoints import FormSchemaDetailView, FormSchemasView

urlpatterns = [
    path("", FormSchemasView.as_view(), name="form-schemas"),
    path("<str:code>", FormSchemaDetailView.as_view(), name="form-schema-latest"),
    path("<str:code>/<int:version>", FormSchemaDetailView.as_view(), name="form-schema-version"),
]
