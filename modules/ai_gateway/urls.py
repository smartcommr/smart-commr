from django.urls import include, path

urlpatterns = [
    path("", include("ai_gateway.endpoints.api.urls")),
]
