from django.urls import re_path

from .views import FrontendView

urlpatterns = [
    re_path(r"^(?!static/|media/).*$", FrontendView.as_view(), name="frontend"),
]
