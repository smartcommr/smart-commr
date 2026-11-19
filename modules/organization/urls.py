from django.urls import include, path

urlpatterns = [
    path("", include("organization.endpoints.api.urls")),
]
