from django.urls import include, path

urlpatterns = [
    path("", include("mobilization.endpoints.api.urls")),
]
