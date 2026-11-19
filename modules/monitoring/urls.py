from django.urls import include, path

urlpatterns = [
    path("", include("monitoring.endpoints.api.urls")),
]
