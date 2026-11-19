from django.urls import include, path

urlpatterns = [
    path("", include("audit.endpoints.api.urls")),
]
