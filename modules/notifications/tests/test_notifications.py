"""Phase 56 — notifications: who is told, how a burst groups, what the bell reads."""

import uuid

import pytest
from django.db import transaction

from common import events
from identity.enums import Permission
from identity.services import assign_geo_scope, users_who_can
from identity.tests.factories import assign_to_project, make_super_admin, user_with_permissions
from notifications.enums import EmailMode, NotificationKind
from notifications.models import Notification
from notifications.services import NotificationService
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory
from workflow.services import WorkflowService
from workflow.tests.factories import SubmissionFactory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def fan_out_inline(monkeypatch):
    """Run the Celery fan-out in-process, so a test sees the rows it caused."""
    from notifications import tasks

    monkeypatch.setattr(tasks.fan_out, "delay", lambda event, payload: tasks.fan_out(event, payload))


@pytest.fixture(autouse=True)
def facts_inline(monkeypatch):
    from reporting import tasks
    from reporting.services import ReportService

    monkeypatch.setattr(tasks.build_report_facts, "delay", lambda report_id: ReportService.run_facts_build(report_id))


def _reviewer(project, **kw):
    user = user_with_permissions(Permission.REVIEW_SUBMISSIONS, **kw)
    assign_to_project(user, project.id)
    return user


def _bell(user):
    return list(Notification.objects.filter(recipient=user, in_app=True))


def _receive(submission, actor=None, *, captured):
    """Publish `submission.received` the way `create_submission` does, and commit."""
    with captured(execute=True):
        events.publish(
            "submission.received",
            {
                "submission": str(submission.id),
                "tool_code": submission.tool_code,
                "project": str(submission.project_id),
                "community": str(submission.community_id) if submission.community_id else None,
                "actor": str(actor.pk) if actor else None,
            },
        )


# --------------------------------------------------------------------------- #
# Who can — identity
# --------------------------------------------------------------------------- #
def test_users_who_can_needs_the_grant_and_the_project_but_not_for_a_super_admin():
    project = ProjectFactory()
    reviewer = _reviewer(project)
    elsewhere = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    assign_to_project(elsewhere, uuid.uuid4())
    no_grant = user_with_permissions(Permission.VIEW_DASHBOARDS)
    assign_to_project(no_grant, project.id)
    inactive = _reviewer(project, is_active=False)
    admin = make_super_admin()

    who = set(users_who_can(Permission.REVIEW_SUBMISSIONS, project_id=project.id))

    assert reviewer in who and admin in who
    assert elsewhere not in who and no_grant not in who and inactive not in who
    assert reviewer not in users_who_can(Permission.REVIEW_SUBMISSIONS, project_id=project.id, exclude=reviewer)
    # Unattributed work: only a super admin sees it, so only they are told.
    assert set(users_who_can(Permission.REVIEW_SUBMISSIONS)) == {admin}


# --------------------------------------------------------------------------- #
# Records awaiting review
# --------------------------------------------------------------------------- #
def test_a_burst_of_records_is_one_growing_notice_per_reviewer(django_capture_on_commit_callbacks):
    project = ProjectFactory(name="Kano Polio")
    community = make_community(project=project)
    reviewer = _reviewer(project)

    for _ in range(3):
        _receive(SubmissionFactory(project=project, community=community, tool_code="mob05_stakeholder"), captured=django_capture_on_commit_callbacks)

    bell = _bell(reviewer)
    assert len(bell) == 1
    assert bell[0].count == 3
    assert bell[0].title.startswith("3 new ") and bell[0].title.endswith("records awaiting review")
    assert bell[0].link == f"/projects/{project.id}/review?tool=mob05_stakeholder"
    assert bell[0].email_mode == EmailMode.DIGEST

    # Once read, the next arrival starts a fresh unread notice instead of reviving it.
    NotificationService.mark_read(reviewer, bell[0].id)
    _receive(SubmissionFactory(project=project, community=community), captured=django_capture_on_commit_callbacks)
    assert Notification.objects.filter(recipient=reviewer, read_at__isnull=True).count() == 1


def test_a_reviewer_is_told_only_about_records_their_queue_shows(django_capture_on_commit_callbacks):
    project = ProjectFactory()
    here, there = WardFactory(), WardFactory()
    community = make_community(project=project, ward=here)
    inside = _reviewer(project)
    assign_geo_scope(inside, lga_id=here.lga_id)
    outside = _reviewer(project)
    assign_geo_scope(outside, lga_id=there.lga_id)
    capturer = _reviewer(project)

    _receive(SubmissionFactory(project=project, community=community), actor=capturer, captured=django_capture_on_commit_callbacks)

    assert len(_bell(inside)) == 1
    assert _bell(outside) == []
    assert _bell(capturer) == []  # nobody is notified of their own action


def test_a_rolled_back_transaction_notifies_nobody(django_capture_on_commit_callbacks):
    project = ProjectFactory()
    reviewer = _reviewer(project)
    submission = SubmissionFactory(project=project, community=make_community(project=project))

    with django_capture_on_commit_callbacks(execute=True):
        try:
            with transaction.atomic():
                events.publish("submission.received", {"submission": str(submission.id), "tool_code": submission.tool_code, "project": str(project.id)})
                raise RuntimeError("the batch failed")
        except RuntimeError:
            pass

    assert _bell(reviewer) == []


def test_the_capturer_hears_the_verdict(django_capture_on_commit_callbacks):
    # No community: the stakeholder materializer skips such a record, so approval
    # here exercises only the verdict and its notice.
    project = ProjectFactory()
    capturer = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    reviewer = make_super_admin()
    approved = [SubmissionFactory(project=project, created_by=capturer) for _ in range(2)]
    redo = SubmissionFactory(project=project, created_by=capturer)

    with django_capture_on_commit_callbacks(execute=True):
        for s in approved:
            assert WorkflowService.review(reviewer, s.id, "approve")["success"]
        assert WorkflowService.review(reviewer, redo.id, "request_redo", reason_code="INCOMPLETE", reason="The GPS point is missing.")["success"]

    titles = sorted(n.title for n in _bell(capturer))
    assert any(t.startswith("2 of your ") and t.endswith("records were approved") for t in titles)
    redo_notice = next(n for n in _bell(capturer) if "redone" in n.title)
    assert redo_notice.body == "The GPS point is missing."
    assert _bell(reviewer) == []


# --------------------------------------------------------------------------- #
# Report Studio
# --------------------------------------------------------------------------- #
PERIOD = {"period_start": "2026-03-02", "period_end": "2026-03-08"}


def _weekly(author, project):
    from reporting.services import ReportService

    created = ReportService.create_report(author, "weekly", {"project": str(project.id), **PERIOD})
    assert created["success"], created
    return created["data"]["id"]


def test_report_review_sign_off_and_comments_reach_the_right_people(django_capture_on_commit_callbacks):
    from reporting.services import ReportService

    project = ProjectFactory()
    author = user_with_permissions(Permission.MANAGE_REPORTS)
    approver = user_with_permissions(Permission.APPROVE_REPORTS, Permission.MANAGE_REPORTS)
    stranger = user_with_permissions(Permission.APPROVE_REPORTS)
    for u in (author, approver):
        assign_to_project(u, project.id)
    assign_to_project(stranger, uuid.uuid4())

    report_id = _weekly(author, project)
    with django_capture_on_commit_callbacks(execute=True):
        assert ReportService.submit_for_review(author, report_id, template="weekly")["success"]

    waiting = _bell(approver)
    assert [n.kind for n in waiting] == [NotificationKind.REPORT_SUBMITTED]
    assert waiting[0].link == f"/reports/weekly/{report_id}"
    assert _bell(stranger) == [] and _bell(author) == []

    with django_capture_on_commit_callbacks(execute=True):
        assert ReportService.add_comment(approver, report_id, {"body": "Please   add the\nward totals."}, template="weekly")["success"]
    comment = next(n for n in _bell(author) if n.kind == NotificationKind.REPORT_COMMENTED)
    assert comment.body == "Please add the ward totals."
    assert not any(n.kind == NotificationKind.REPORT_COMMENTED for n in _bell(approver))

    with django_capture_on_commit_callbacks(execute=True):
        assert ReportService.approve(approver, report_id, template="weekly")["success"]
    assert any(n.kind == NotificationKind.REPORT_APPROVED for n in _bell(author))
    assert not any(n.kind == NotificationKind.REPORT_APPROVED for n in _bell(approver))


# --------------------------------------------------------------------------- #
# Preferences and the bell
# --------------------------------------------------------------------------- #
def test_preferences_silence_the_bell_or_everything():
    project = ProjectFactory()
    quiet, email_only = _reviewer(project), _reviewer(project)
    NotificationService.set_preferences(quiet, [{"kind": NotificationKind.SUBMISSION_RECEIVED, "in_app": False, "email_mode": EmailMode.OFF}])
    NotificationService.set_preferences(email_only, [{"kind": NotificationKind.SUBMISSION_RECEIVED, "in_app": False, "email_mode": EmailMode.IMMEDIATE}])

    NotificationService.notify(NotificationKind.SUBMISSION_RECEIVED, [quiet, email_only], title=lambda n: "x")

    assert not Notification.objects.filter(recipient=quiet).exists()
    row = Notification.objects.get(recipient=email_only)
    assert row.in_app is False and row.email_mode == EmailMode.IMMEDIATE
    assert NotificationService.unread_summary(email_only)["data"]["count"] == 0

    prefs = {i["kind"]: i for i in NotificationService.get_preferences(email_only)["data"]["items"]}
    assert prefs[NotificationKind.SUBMISSION_RECEIVED]["email_mode"] == EmailMode.IMMEDIATE
    assert prefs[NotificationKind.REPORT_COMMENTED]["email_mode"] == EmailMode.IMMEDIATE  # the default


def test_the_bell_counts_reads_and_marks_only_your_own(django_capture_on_commit_callbacks):
    me, other = user_with_permissions(), user_with_permissions()
    with django_capture_on_commit_callbacks(execute=True):
        NotificationService.notify(NotificationKind.REPORT_APPROVED, [me], title=lambda n: "a")
        NotificationService.notify(NotificationKind.REPORT_APPROVED, [me], title=lambda n: "b")
        NotificationService.notify(NotificationKind.REPORT_APPROVED, [other], title=lambda n: "c")

    assert NotificationService.unread_summary(me)["data"]["count"] == 2
    first = Notification.objects.filter(recipient=me).first()
    assert NotificationService.mark_read(other, first.id)["error_code"] == "NOT_FOUND"
    assert NotificationService.mark_read(me, first.id)["success"]
    assert NotificationService.unread_summary(me)["data"]["count"] == 1  # the cache was invalidated
    assert NotificationService.mark_all_read(me)["data"]["updated"] == 1
    assert NotificationService.unread_summary(me)["data"]["count"] == 0
    assert NotificationService.unread_summary(other)["data"]["count"] == 1

    listed = NotificationService.list_notifications(me, {"unread": "true"})["data"]
    assert listed["count"] == 0
    assert NotificationService.list_notifications(me, {})["data"]["count"] == 2


def test_the_endpoints_speak_the_envelope(api_client):
    me = user_with_permissions()
    NotificationService.notify(NotificationKind.REPORT_APPROVED, [me], title=lambda n: "Approved: Week 10")
    api_client.force_authenticate(me)

    count = api_client.get("/api/v1/notifications/unread-count").json()
    assert count["status"] is True and count["data"]["count"] == 1
    items = api_client.get("/api/v1/notifications/").json()["data"]["items"]
    assert items[0]["title"] == "Approved: Week 10"
    assert api_client.post(f"/api/v1/notifications/{items[0]['id']}/read").json()["data"]["read"] is True
    bad = api_client.put("/api/v1/notifications/preferences", {"items": [{"kind": "nope", "in_app": True, "email_mode": "off"}]}, format="json")
    assert bad.status_code == 400
