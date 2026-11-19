from django.urls import include, path

urlpatterns = [
    path("", include("workflow.endpoints.api.urls")),
]
