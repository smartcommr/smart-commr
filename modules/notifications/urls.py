from django.urls import include, path

urlpatterns = [
    path("", include("notifications.endpoints.api.urls")),
]
