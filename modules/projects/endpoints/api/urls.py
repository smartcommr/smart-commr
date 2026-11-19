"""Project routes under /api/v1/projects/ (SRD §5.3)."""

from django.urls import path

from .endpoints import CommunityImportTemplateView, CommunityImportView, ProjectCommunitiesView, ProjectDetailView, ProjectsView

urlpatterns = [
    path("", ProjectsView.as_view(), name="projects"),
    path("<uuid:project_id>", ProjectDetailView.as_view(), name="project-detail"),
    path("<uuid:project_id>/communities", ProjectCommunitiesView.as_view(), name="project-communities"),
    path("<uuid:project_id>/communities/import", CommunityImportView.as_view(), name="project-communities-import"),
    path("<uuid:project_id>/communities/import/template.xlsx", CommunityImportTemplateView.as_view(), name="project-communities-import-template"),
]
