from django.urls import include, path

urlpatterns = [
    path("", include("media_svc.endpoints.api.urls")),
]
