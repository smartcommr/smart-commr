"""Root pytest fixtures shared across all module test suites."""

import pytest


@pytest.fixture(autouse=True)
def _clear_cache():
    """Reset the shared cache between tests so DRF throttle counters (W-NFR-003)
    don't leak across tests and flake the suite."""
    from django.core.cache import cache

    cache.clear()
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def _ai_tier_off(settings):
    """Pin the optional AI tier off for every test that does not explicitly enable it.

    `AI_TIER=none` is the default and the configuration most instances run, so it is
    also the baseline the suite must prove: phase 22's first acceptance item is that
    the whole reporting suite passes unchanged without the tier. Without this, a
    developer with `AI_TIER=a` in their own `envs/.env` would silently run those
    tests against a real inference server (P-ADR-006).
    """
    settings.AI_TIER = "none"


@pytest.fixture(autouse=True)
def _project_visibility(request, monkeypatch):
    """Relax phase-53 project visibility unless a test is marked `project_scoped`.

    Hundreds of tests predate it and build a user with the permissions an action
    needs and no project assignment — which used to mean nothing on the web and now
    means "sees nothing". Those tests are about the action, not about visibility, so
    they keep the instance-wide view they were written against. The rule itself is
    pinned by the `project_scoped` tests (identity, projects, and one per module),
    which run against the real `visible_project_ids`.

    Only web visibility is relaxed: `assigned_project_ids` — the handset sign-in and
    push gate — is untouched either way.
    """
    if request.node.get_closest_marker("project_scoped"):
        return
    import identity.services

    monkeypatch.setattr(identity.services, "visible_project_ids", lambda user: None)


@pytest.fixture
def api_client():
    from rest_framework.test import APIClient

    return APIClient()
