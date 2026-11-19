"""
Seed a self-contained demo project so dashboards, exports, and reviews have
realistic, approved content out of the box (Phase 14).

    python manage.py seed_demo          # create/refresh the "Dashboard Demo" project
    python manage.py seed_demo --wipe   # same (kept for symmetry / clarity)

Idempotent: re-running deletes the previous demo project (cascading its tool
rows) and rebuilds it, so counts stay stable. Boundary-respecting — cross-module
writes go through services (projects/refdata) and the superuser via
get_user_model(); mobilization owns its tool tables, so those rows are created
directly (a materialized row's existence *is* its approval, §7.5). created_at is
spread across recent months so the activity time-series has shape.

Login after seeding:  demo@commr.local  /  DashboardDemo!2026
"""

import datetime as dt

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from identity.services import UserService
from projects.services import CommunityService, ProjectService
from refdata.services import GeoService

from mobilization.enums import DIPStatus, Level, PlanStatus, ResourceStatus
from mobilization.models import (
    DIPDayPlan,
    DIPlan,
    MobilizerScreening,
    NeedPrioritization,
    NeedsAssessment,
    ResourceItem,
    ResourceMappingEntry,
    Stakeholder,
)
from mobilization.services import PlanService, StakeholderService, WeightSetService

DEMO_PROJECT = "Dashboard Demo"
DEMO_EMAIL = "demo@commr.local"
DEMO_PASSWORD = "DashboardDemo!2026"
#: A deliberately narrower second account — see `_report_author`.
REPORT_AUTHOR_EMAIL = "e2e.reader@commr.local"
REPORT_AUTHOR_PASSWORD = "E2eReader!2026"

# Community.created_at is only reachable through the projects app; resolve the
# model at runtime (no static cross-module import) purely to back-date the demo.
Community = apps.get_model("projects", "Community")

_LEVELS = [(Level.HIGH, Level.HIGH), (Level.HIGH, Level.LOW), (Level.LOW, Level.HIGH), (Level.LOW, Level.LOW)]
_PLAN_KINDS = ("action", "resource_mobilization", "advocacy", "deployment", "comms", "transition", "sustainability")


class Command(BaseCommand):
    help = "Seed a demo project with approved mobilization data across recent months. Idempotent."

    def add_arguments(self, parser):
        parser.add_argument("--wipe", action="store_true", help="Delete and rebuild the demo project (default behaviour).")
        parser.add_argument("--mobilization-only", action="store_true", help="Skip the Monitoring/Reporting seeders (faster; Mobilization component only).")

    @transaction.atomic
    def handle(self, *args, **options):
        now = timezone.now()
        # Six monthly anchors, oldest → newest, for time-series shape.
        anchors = [now - dt.timedelta(days=30 * i) for i in range(5, -1, -1)]

        admin = self._superuser()
        reader = self._report_author()
        WeightSetService.current()  # self-seeds weight-set v1 if absent

        state_id, lga_id, ward_id = self._geo(admin)
        self._reset(admin)

        proj = ProjectService.create_project(
            admin,
            # The demo project covers the one state it seeds communities into
            # (W-SYS-023) — a project must declare its geography before anything
            # can be mapped into it.
            {"name": DEMO_PROJECT, "programme_type": "Immunization", "status": "active", "state_ids": [state_id]},
        )["data"]
        project_id = proj["id"]
        # …and the demo login is assigned to it, or the seeded account could not
        # sign in from a handset at all (W-SYS-025).
        UserService.set_project_assignments(admin, admin.id, [project_id])
        # The report author is no super admin, so it sees only the projects it is
        # assigned to (phase 53) — without this, an empty platform.
        UserService.set_project_assignments(admin, reader.id, [project_id])

        communities = self._communities(admin, project_id, state_id, lga_id, ward_id, anchors)
        self._stakeholders(admin, communities, anchors)
        self._needs_and_resources(communities, anchors)
        self._plans(admin, communities, anchors)
        self._dips(admin, project_id, state_id, lga_id, ward_id, anchors)
        self._screenings(state_id, lga_id, ward_id, anchors)

        # The Monitoring and Reporting halves live in their own apps: they sit *above*
        # mobilization in the layering, so this command cannot touch their tables
        # (W-BE-001). `call_command` is a runtime dispatch, not an import — each app
        # seeds what it owns and the boundary survives a piece of dev tooling.
        if not options.get("mobilization_only"):
            call_command("seed_demo_monitoring", project=project_id, email=DEMO_EMAIL)
            call_command("seed_demo_reporting", project=project_id, email=DEMO_EMAIL)

        self.stdout.write(self.style.SUCCESS(f"Seeded '{DEMO_PROJECT}' ({project_id}) with {len(communities)} communities."))
        self.stdout.write(self.style.SUCCESS(f"Login: {DEMO_EMAIL} / {DEMO_PASSWORD}"))
        self.stdout.write(self.style.SUCCESS(f"Report author (no financial PII): {REPORT_AUTHOR_EMAIL} / {REPORT_AUTHOR_PASSWORD}"))

    # -- helpers ------------------------------------------------------------- #
    def _superuser(self):
        User = get_user_model()
        admin, _ = User.objects.get_or_create(email=DEMO_EMAIL, defaults={"first_name": "Demo"})
        admin.is_superuser = admin.is_staff = admin.is_active = True
        admin.set_password(DEMO_PASSWORD)
        admin.save()
        return admin

    def _report_author(self):
        """A second demo account that can read reports but **not** payment PII.

        Role-based masking (W-REP-006) is invisible on a one-account demo: the
        superuser sees everything, so a reviewer looking at the instance would never
        learn that account numbers are hidden from anyone. This account is how the
        behaviour shows itself — and it is what the e2e suite drives to prove the
        masking is the API's decision rather than a CSS class over real digits.
        """
        from django.apps import apps

        from identity.enums import Permission

        # identity's tables through the app registry, not an import: the boundary
        # applies to management commands as much as to services (W-BE-001), and
        # `enums` is the part of identity that is public.
        Role = apps.get_model("identity", "Role")
        UserRole = apps.get_model("identity", "UserRole")
        User = get_user_model()
        user, _ = User.objects.get_or_create(email=REPORT_AUTHOR_EMAIL, defaults={"first_name": "Demo", "last_name": "Report author"})
        user.is_active = True
        user.set_password(REPORT_AUTHOR_PASSWORD)
        user.save()

        role, _ = Role.objects.get_or_create(name="Report author (demo)", defaults={"description": "Reads reports and dashboards; no financial PII."})
        role.permissions = [
            Permission.MANAGE_REPORTS,
            Permission.APPROVE_REPORTS,
            Permission.VIEW_DASHBOARDS,
            Permission.MANAGE_MONITORING,
            Permission.EDIT_COMMUNITY_MAPPING,
        ]
        role.save()
        UserRole.objects.get_or_create(user=user, role=role)
        return user

    def _geo(self, admin):
        """Ensure Nigeria geo is seeded and a demo Ward exists; return (state_id, lga_id, ward_id)."""
        states = GeoService.list_states(admin)["data"]
        if not states:
            call_command("seed_geo", skip_settlements=True)  # the demo makes its own ward; the ~300k MLoS rows are not needed
            states = GeoService.list_states(admin)["data"]
        state_id = states[0]["id"]
        lga_id = GeoService.list_lgas(admin, state_id)["data"][0]["id"]

        wards = GeoService.list_wards(admin, lga_id)["data"]
        if wards:
            ward = wards[0]  # any existing ward is fine for the demo
        else:
            ward = GeoService.create_ward(admin, lga_id, {"name_en": "Demo Ward", "code": "DEMO-WARD"})["data"]
        return state_id, lga_id, ward["id"]

    def _reset(self, admin):
        """Delete any prior demo project (+ its communities and cascaded tool rows).

        The campaign rows go first, and from the app that owns them: an executed DIP
        day is PROTECTed by its tally (W-REP-007), so the project cannot be torn down
        while those rows exist — and `monitoring` sits above this module, so the purge
        is a dispatch rather than a delete we could write here.
        """
        for p in [p for p in ProjectService.list_projects(admin)["data"] if p["name"] == DEMO_PROJECT]:
            call_command("seed_demo_monitoring", project=p["id"], purge=True)
            call_command("seed_demo_reporting", project=p["id"], purge=True)
            for c in CommunityService.list_communities(admin, project_id=p["id"])["data"]:
                CommunityService.delete_community(admin, c["id"])
            ProjectService.delete_project(admin, p["id"])

    @staticmethod
    def _backdate(cls, pk, when):
        cls.objects.filter(pk=pk).update(created_at=when)

    def _communities(self, admin, project_id, state_id, lga_id, ward_id, anchors):
        out = []
        for i in range(6):
            c = CommunityService.create_community(
                admin,
                project_id,
                {
                    "state": state_id, "lga": lga_id, "ward": ward_id,
                    "settlement_name": f"Demo Settlement {i + 1}",
                    "estimated_population": 1000 * (i + 3),
                    "accessibility_status": "accessible",
                    "geo_latitude": 5.1 + i * 0.01, "geo_longitude": 7.3 + i * 0.01,
                },
            )["data"]
            self._backdate(Community, c["id"], anchors[i])
            out.append(c["id"])
        return out

    def _stakeholders(self, admin, communities, anchors):
        for mi, cid in enumerate(communities):
            for k in range(4 + mi):  # rising volume over time
                inf, intr = _LEVELS[k % 4]
                s = StakeholderService.create_stakeholder(
                    admin, cid,
                    {"name": f"Stakeholder {mi}-{k}", "influence_level": inf, "interest_level": intr, "reason": "Community leader"},
                )["data"]
                self._backdate(Stakeholder, s["id"], anchors[mi])

    def _needs_and_resources(self, communities, anchors):
        # Mobilization owns these tables; the typed row IS the approved record.
        for mi, cid in enumerate(communities[:4]):
            na = NeedsAssessment.objects.create(community_id=cid, weightset_version=1)
            self._backdate(NeedsAssessment, na.id, anchors[mi])
            npz = NeedPrioritization.objects.create(community_id=cid, items=[])
            self._backdate(NeedPrioritization, npz.id, anchors[mi])
        for mi, cid in enumerate(communities[:5]):
            entry = ResourceMappingEntry.objects.create(community_id=cid)
            self._backdate(ResourceMappingEntry, entry.id, anchors[mi])
            for st in (ResourceStatus.FUNCTIONAL, ResourceStatus.FUNCTIONAL, ResourceStatus.NON_FUNCTIONAL):
                ResourceItem.objects.create(entry=entry, resource_type_name="Health facility", status=st, available=True)

    def _plans(self, admin, communities, anchors):
        # Every plan family, finalized, spread across the communities (one family per
        # community table, so a community may host several). Created directly
        # (mobilization owns these tables) so each lands FINAL without row fixtures.
        for i, kind in enumerate(_PLAN_KINDS):
            cid = communities[i % len(communities)]
            model = PlanService._MODELS[kind]
            plan = model.objects.create(community_id=cid, status=PlanStatus.FINAL)
            self._backdate(model, plan.id, anchors[min(i, len(anchors) - 1)])

    def _dips(self, owner, project_id, state_id, lga_id, ward_id, anchors):
        # Every day belongs to a field user (W-MOB13-070); the demo has one account,
        # so its days are the admin's — which is also what makes them appear on a
        # handset signed in as the admin, since My Schedule shows only the owner's.
        for mi in range(5):
            d = DIPlan.objects.create(
                project_id=project_id, round_type="ipd", year=timezone.now().year,
                status=DIPStatus.APPROVED, state_id=state_id, lga_id=lga_id, ward_id=ward_id,
            )
            self._backdate(DIPlan, d.id, anchors[mi])
            # Day plans, because a DIP without days has no execution: REP-06/07 capture
            # runs *against a day*, and the campaign dashboard's plan-vs-actual panel
            # has nothing to compare without them (W-MOB13-040).
            for offset in range(2):
                DIPDayPlan.objects.create(
                    dip=d,
                    day_date=(anchors[mi] + dt.timedelta(days=offset)).date(),
                    settlement_name=f"Demo Settlement {mi + 1}",
                    households_planned=40 + offset * 5,
                    vaccine_doses_required=120,
                    vials_given=20,
                    safety_boxes=2,
                    transport="walk",
                    assigned_to=owner,
                )

    def _screenings(self, state_id, lga_id, ward_id, anchors):
        for mi in range(6):
            for k in range(2 + mi):
                sc = MobilizerScreening.objects.create(
                    name=f"Screenee {mi}-{k}", phone=f"0803{mi}{k:04d}",
                    experience_band="5-10", state_id=state_id, lga_id=lga_id, ward_id=ward_id,
                )
                self._backdate(MobilizerScreening, sc.id, anchors[mi])
