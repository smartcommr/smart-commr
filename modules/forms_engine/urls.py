from django.urls import include, path

urlpatterns = [
    path("", include("forms_engine.endpoints.api.urls")),
]
