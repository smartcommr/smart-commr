from django.urls import include, path

urlpatterns = [
    path("", include("refdata.endpoints.api.urls")),
]
