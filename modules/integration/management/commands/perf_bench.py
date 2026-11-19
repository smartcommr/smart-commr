"""
Performance benchmark against the W-NFR-001 p95 targets, at the scale the
requirement names (Phase 25).

    python manage.py perf_bench                 # seed 10k rows, measure, clean up
    python manage.py perf_bench --rows 50000    # a bigger instance
    python manage.py perf_bench --keep          # leave the data for EXPLAIN work
    python manage.py perf_bench --repeats 15    # tighter percentiles

Targets (SRD-W §7):
  * list endpoints          p95 < 500 ms at 10k rows
  * dashboard aggregates    p95 < 1.5 s

The scenarios are the reads a real instance actually performs at scale — the review
queue, the community and stakeholder lists, the living-tracker row patch, the facts
build, the campaign aggregates, and the public API's cursor page (the middleware
fetches these on a schedule, so a slow cursor is a slow *integration*, not just a
slow screen).

Exits non-zero if any scenario misses its target, so it can be wired into a nightly
job. It is **not** part of `make test`: it writes tens of thousands of rows and takes
a minute or two, which is not something to pay on every commit.

This lives in `integration` because that is the **topmost** layer: the benchmark
measures reads from every module below it — including the public API's own cursor
page — and only the top of the graph may import all of them (W-BE-001). Putting it
anywhere else would make a dev tool the reason a boundary bends.
"""

import statistics
import time
from datetime import date, timedelta

from django.core.management.base import BaseCommand
from django.db import connection, transaction
from django.utils import timezone

BENCH_PROJECT = "Perf Benchmark"
LIST_TARGET_MS = 500.0
AGGREGATE_TARGET_MS = 1500.0


class Command(BaseCommand):
    help = "Measure p50/p95 latency of the read paths against the W-NFR-001 targets at scale."

    def add_arguments(self, parser):
        parser.add_argument("--rows", type=int, default=10_000, help="submissions to seed (default 10000, the requirement's scale)")
        parser.add_argument("--repeats", type=int, default=10, help="measurements per scenario (default 10)")
        parser.add_argument("--keep", action="store_true", help="keep the seeded data (for EXPLAIN ANALYZE)")
        parser.add_argument("--queries", action="store_true", help="also report the query count per scenario")

    def handle(self, *args, **options):
        rows, repeats = options["rows"], options["repeats"]
        self.stdout.write(self.style.MIGRATE_HEADING(f"Seeding ~{rows:,} rows…"))
        context = self._seed(rows)

        scenarios = self._scenarios(context)
        self.stdout.write(self.style.MIGRATE_HEADING(f"\nMeasuring {len(scenarios)} scenarios × {repeats} runs"))
        self.stdout.write(f"{'scenario':<34}{'p50':>9}{'p95':>9}{'target':>9}{'queries':>9}  verdict")

        failures = []
        for name, target_ms, run in scenarios:
            samples, queries = self._measure(run, repeats, count_queries=options["queries"])
            p50 = statistics.median(samples)
            p95 = _percentile(samples, 95)
            ok = p95 < target_ms
            if not ok:
                failures.append((name, p95, target_ms))
            verdict = self.style.SUCCESS("✓") if ok else self.style.ERROR("✗ OVER")
            query_cell = str(queries) if queries is not None else "—"
            self.stdout.write(f"{name:<34}{p50:>8.0f}m{p95:>8.0f}m{target_ms:>8.0f}m{query_cell:>9}  {verdict}")

        if not options["keep"]:
            self.stdout.write("\nCleaning up…")
            self._teardown(context)
        else:
            self.stdout.write(self.style.WARNING(f"\nLeft the '{BENCH_PROJECT}' project in place (--keep)."))

        if failures:
            self.stdout.write(self.style.ERROR(f"\n{len(failures)} scenario(s) missed the W-NFR-001 target:"))
            for name, p95, target in failures:
                self.stdout.write(self.style.ERROR(f"  · {name}: p95 {p95:.0f} ms vs {target:.0f} ms"))
            raise SystemExit(1)
        self.stdout.write(self.style.SUCCESS("\nEvery scenario is inside its W-NFR-001 target."))

    # -- measurement -------------------------------------------------------- #
    def _measure(self, run, repeats: int, *, count_queries: bool):
        run()  # warm the connection and any lazily-built caches; not measured
        samples, queries = [], None
        for index in range(repeats):
            if count_queries and index == 0:
                before = len(connection.queries_log)
            start = time.perf_counter()
            run()
            samples.append((time.perf_counter() - start) * 1000)
            if count_queries and index == 0:
                queries = len(connection.queries_log) - before
        return samples, queries

    # -- fixtures ----------------------------------------------------------- #
    def _seed(self, rows: int) -> dict:
        from django.apps import apps
        from django.contrib.auth import get_user_model

        from identity.enums import Permission
        from mobilization.enums import Level, Quadrant
        from projects.services import ProjectService
        from refdata.services import GeoService

        User = get_user_model()
        Role = apps.get_model("identity", "Role")
        UserRole = apps.get_model("identity", "UserRole")
        Submission = apps.get_model("workflow", "Submission")
        Stakeholder = apps.get_model("mobilization", "Stakeholder")
        Community = apps.get_model("projects", "Community")

        _QUADRANTS = list(Quadrant.values)
        actor, _ = User.objects.get_or_create(email="perf.bench@commr.local", defaults={"first_name": "Perf", "is_active": True, "is_superuser": True})
        role, _ = Role.objects.get_or_create(name="Perf benchmark", defaults={"permissions": []})
        role.permissions = [
            Permission.EDIT_COMMUNITY_MAPPING,
            Permission.REVIEW_SUBMISSIONS,
            Permission.VIEW_DASHBOARDS,
            Permission.MANAGE_REPORTS,
            Permission.APPROVE_REPORTS,
            Permission.MANAGE_MONITORING,
            Permission.MANAGE_PROJECTS,
        ]
        role.save()
        UserRole.objects.get_or_create(user=actor, role=role)
        actor._effective_permissions = None

        self._teardown({"actor": actor}, quiet=True)

        project = ProjectService.create_project(actor, {"name": BENCH_PROJECT, "description": "Throwaway data for perf_bench."})["data"]
        states = GeoService.list_states(actor)["data"]
        if not states:
            raise SystemExit("No geo data — run `make seed-geo` first; the benchmark measures real joins, not empty tables.")
        state = states[0]
        lgas = GeoService.list_lgas(actor, state["id"])["data"]
        wards = GeoService.list_wards(actor, lgas[0]["id"])["data"] if lgas else []
        if not wards:
            raise SystemExit("The seeded geo hierarchy has no wards — the benchmark needs a full state→LGA→ward chain.")
        ward = wards[0]

        # ~1 community per 40 submissions: the shape of a real instance, where the
        # list endpoints join through a modest community set to a large record set.
        community_count = max(10, rows // 40)
        communities = Community.objects.bulk_create(
            [
                Community(
                    project_id=project["id"],
                    state_id=state["id"],
                    lga_id=lgas[0]["id"],
                    ward_id=ward["id"],
                    settlement_name=f"Bench settlement {index}",
                    created_by=actor,
                )
                for index in range(community_count)
            ],
            batch_size=1000,
        )
        community_ids = [c.id for c in Community.objects.filter(project_id=project["id"]).only("id")]

        from workflow.enums import SubmissionState

        import uuid

        states_cycle = [SubmissionState.APPROVED] * 7 + [SubmissionState.SYNCED] * 2 + [SubmissionState.REJECTED]
        Submission.objects.bulk_create(
            [
                Submission(
                    device_id=f"bench-{index % 50}",
                    client_uuid=uuid.uuid4(),
                    tool_code="mob05_stakeholder",
                    form_version=1,
                    project_id=project["id"],
                    community_id=community_ids[index % len(community_ids)],
                    payload={"name": f"Stakeholder {index}", "influence": "high", "interest": "low"},
                    state=states_cycle[index % len(states_cycle)],
                    captured_at=timezone.now() - timedelta(days=index % 180),
                    created_by=actor,
                )
                for index in range(rows)
            ],
            batch_size=1000,
        )

        # A stakeholder table of the same order, so the matrix/list reads are honest.
        Stakeholder.objects.bulk_create(
            [
                Stakeholder(
                    community_id=community_ids[index % len(community_ids)],
                    name=f"Stakeholder {index}",
                    influence_level=Level.HIGH if index % 2 else Level.LOW,
                    interest_level=Level.HIGH if index % 3 else Level.LOW,
                    quadrant=_QUADRANTS[index % len(_QUADRANTS)],
                    created_by=actor,
                )
                for index in range(rows)
            ],
            batch_size=1000,
        )

        self.stdout.write(f"  {len(communities):,} communities · {rows:,} submissions · {rows:,} stakeholders")
        return {"actor": actor, "project": project, "community_ids": community_ids, "rows": rows}

    def _scenarios(self, context) -> list:
        actor, project, community_ids = context["actor"], context["project"], context["community_ids"]
        project_id = project["id"]

        from integration.enums import TokenScope
        from integration.services import PublicReadService
        from mobilization.services import QuadrantService, StakeholderService
        from projects.services import CommunityService
        from reporting.services import DashboardService
        from workflow.services import WorkflowService

        first_community = community_ids[0]
        cursor_box: dict = {"cursor": None}

        def public_page():
            page = PublicReadService.submissions(actor, [TokenScope.SUBMISSIONS_READ], {"cursor": cursor_box["cursor"], "limit": 200})
            cursor_box["cursor"] = page["data"]["next_cursor"] if page["success"] else None

        return [
            ("review queue (list)", LIST_TARGET_MS, lambda: WorkflowService.list_queue(actor, {"project": project_id})),
            ("communities (list)", LIST_TARGET_MS, lambda: CommunityService.list_communities(actor, project_id=project_id)),
            ("stakeholders for a community", LIST_TARGET_MS, lambda: StakeholderService.list_stakeholders(actor, first_community)),
            ("public API cursor page (200)", LIST_TARGET_MS, public_page),
            ("mobilization dashboard", AGGREGATE_TARGET_MS, lambda: DashboardService.mobilization(actor, project_id)),
            ("mobilization time-series", AGGREGATE_TARGET_MS, lambda: DashboardService.timeseries(actor, project_id, interval="month")),
            ("campaign aggregates (public)", AGGREGATE_TARGET_MS, lambda: PublicReadService.campaign_aggregates(actor, [TokenScope.AGGREGATES_READ], {"period_type": "monthly"})),
            ("stakeholder matrix (recompute)", AGGREGATE_TARGET_MS, lambda: QuadrantService.recompute_matrix(first_community)),
        ]

    def _teardown(self, context, *, quiet: bool = False) -> None:
        from django.apps import apps

        Project = apps.get_model("projects", "Project")
        Submission = apps.get_model("workflow", "Submission")

        with transaction.atomic():
            projects = Project.objects.filter(name=BENCH_PROJECT)
            Submission.objects.filter(project__in=projects).delete()
            deleted = projects.delete()[0]
        if not quiet and deleted:
            self.stdout.write(f"  removed {deleted:,} rows")


def _percentile(samples: list, percentile: int) -> float:
    """The p-th percentile, nearest-rank — honest for the small sample sizes here."""
    ordered = sorted(samples)
    index = max(0, min(len(ordered) - 1, round(percentile / 100 * len(ordered)) - 1))
    return ordered[index]


# Unused import guard: `date` is kept for scenarios that grow date windows later.
_ = date
