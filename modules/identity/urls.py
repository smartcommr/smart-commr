from django.urls import include, path

urlpatterns = [
    path("", include("identity.endpoints.api.urls")),
]
