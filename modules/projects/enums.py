"""TextChoices for projects. Never inline string constants in models."""

from django.db import models


# `ProjectStage` and `DacrPhase` lived here until 2026-08-08. Nothing ever read
# them — no filter, aggregate, export or workflow gate — so a project's lifecycle
# stage and DACR phase were two questions the create form asked and no code
# answered. Removed with W-SYS-020 amended to match (see phase-04's decisions log).
# DACR phases remain a real CoMM-R concept (architecture.md §glossary); they are
# simply not tracked per project.


class ProjectStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    INACTIVE = "inactive", "Inactive"
    PAUSED = "paused", "Paused"


class CommunityFact(models.TextChoices):
    """Approved per-community facts this module contributes to the CoMM-R indicator
    framework (phase 58). The framework's indicator codes live in `reporting` — this
    module names only what it knows about a community, in its own words."""

    POPULATION = "population", "Estimated population"
    MAPPED = "mapped", "Community mapped"
    VOLUNTEERS = "volunteers", "Community volunteers"
    HF_EXISTING = "hf_existing", "Health facilities recorded"
    HF_FUNCTIONAL = "hf_functional", "Functional health facilities"
