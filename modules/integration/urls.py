from django.urls import include, path

urlpatterns = [
    path("", include("integration.endpoints.api.urls")),
]
