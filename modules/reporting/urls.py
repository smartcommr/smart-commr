from django.urls import include, path

urlpatterns = [
    path("", include("reporting.endpoints.api.urls")),
]
