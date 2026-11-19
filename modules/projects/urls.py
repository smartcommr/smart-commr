from django.urls import include, path

urlpatterns = [
    path("", include("projects.endpoints.api.urls")),
]
