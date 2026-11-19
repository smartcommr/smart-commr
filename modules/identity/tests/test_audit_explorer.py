"""Audit Explorer (W-SYS-041): gated search over the append-only log, with
actor/entity/verb/date filters. The pure query lives in audit.services; the
permission gate (VIEW_AUDIT) lives in identity.services.search_audit."""

import pytest

from audit.enums import AuditVerb
from audit.services import AuditService
from identity.enums import Permission
from identity.services import search_audit
from identity.tests.factories import UserFactory, user_with_permissions

pytestmark = pytest.mark.django_db


def _seed_events(actor):
    AuditService.record(actor=actor, verb=AuditVerb.CREATE, entity_type="projects.Project", entity_id="p1")
    AuditService.record(actor=actor, verb=AuditVerb.UPDATE, entity_type="projects.Project", entity_id="p1")
    AuditService.record(verb=AuditVerb.LOGIN_FAILED, entity_type="identity.User", metadata={"email": "x@y.z"})


def test_requires_view_audit_permission():
    _seed_events(UserFactory())
    nobody = UserFactory()  # no roles → no permissions
    result = search_audit(nobody, {})
    assert result["success"] is False
    assert result["error_code"] == "FORBIDDEN"


def test_admin_can_search_all_events():
    actor = UserFactory()
    _seed_events(actor)
    admin = user_with_permissions(Permission.VIEW_AUDIT)
    result = search_audit(admin, {})
    assert result["success"] is True
    assert result["data"]["count"] == 3
    assert len(result["data"]["results"]) == 3
    # Newest first (append-only ordering).
    assert result["data"]["results"][0]["verb"] == AuditVerb.LOGIN_FAILED


def test_filter_by_verb_and_entity():
    actor = UserFactory()
    _seed_events(actor)
    admin = user_with_permissions(Permission.VIEW_AUDIT)

    by_verb = search_audit(admin, {"verb": AuditVerb.UPDATE})
    assert by_verb["data"]["count"] == 1
    assert by_verb["data"]["results"][0]["verb"] == AuditVerb.UPDATE

    by_entity = search_audit(admin, {"entity_type": "projects.Project", "entity_id": "p1"})
    assert by_entity["data"]["count"] == 2


def test_filter_by_actor():
    actor = UserFactory()
    other = UserFactory()
    _seed_events(actor)
    AuditService.record(actor=other, verb=AuditVerb.EXPORT, entity_type="reporting.ExportJob", entity_id="e1")
    admin = user_with_permissions(Permission.VIEW_AUDIT)

    result = search_audit(admin, {"actor": str(actor.id)})
    assert result["data"]["count"] == 2  # the two events with an actor set to `actor`


def test_pagination_limit_and_offset():
    actor = UserFactory()
    for i in range(5):
        AuditService.record(actor=actor, verb=AuditVerb.CREATE, entity_type="projects.Community", entity_id=f"c{i}")
    admin = user_with_permissions(Permission.VIEW_AUDIT)

    page = search_audit(admin, {}, limit=2, offset=0)
    assert page["data"]["count"] == 5
    assert len(page["data"]["results"]) == 2
    assert page["data"]["limit"] == 2 and page["data"]["offset"] == 0
