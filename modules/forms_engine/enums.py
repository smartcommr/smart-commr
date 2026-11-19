"""TextChoices for forms_engine. Never inline string constants in models."""

from django.db import models


class ToolCategory(models.TextChoices):
    """CoMM-R component a tool belongs to. Mobilization first; the others land
    with the Monitoring & Reporting SRDs."""

    MOBILIZATION = "mobilization", "Mobilization"
    MONITORING = "monitoring", "Monitoring"
    REPORTING = "reporting", "Reporting"
