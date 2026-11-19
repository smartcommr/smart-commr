from django.urls import include, path

urlpatterns = [
    path("", include("syncapi.endpoints.api.urls")),
]
