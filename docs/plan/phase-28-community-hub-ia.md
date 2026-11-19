# Phase 28 — Community hub IA + community profile document

## Status: ☑ done

## Goal
The community hub reads the way CoMM-R does — one tab per component, each opening
its own tools — and the community's own record becomes a document a programme team
can send. Discovered work (2026-08-26): the hub had been a flat row of ten tabs,
seven of them Mobilization tools ranked equal to the Monitoring component, which is
exactly the shape the *project* hub was fixed out of in phase 25. Alongside it, the
Profile tab was found to render less than MOB-04 captures, and there was no way to
get a community's record out of the platform at all.

## Requirement IDs
W-SYS-021 (revised), W-MOB04-030 (revised), **W-MOB04-050** (new), **W-SYS-033**
(new), W-SYS-030, W-DASH-020, W-UI-006, **FR-W-072** (new); arch §7.5.

## Depends on
Phases 4 (communities), 7–12 (the Mobilization tools), 17 (the hub's Monitoring
tab), 19 (the hub's Reports tab), 21 (payment sheets on the hub).

## Tasks
- [x] `CommunityHubLayout` replaces `CommunityHubPage`: back-link, heading, a
      `TabNav` of five component tabs, `<Outlet/>` — the same shape
      `ProjectHubLayout` already had
- [x] `CommunitySections` holds the two second-level bars
      (`CommunityMobilizationSection`, `CommunityMonitoringSection`) and the thin
      route wrappers for the tools that still take props
- [x] Router: `communities/:communityId` becomes a nested tree; `/communities/:id`
      index-redirects to `profile` and each section index-redirects to its first
      tool. The payments route carries the same
      `RequirePermission(["manage_payments","manage_reports"])` guard the
      project-level one does, so a copied URL gets no further than the hidden tab
- [x] The six community-only tabs read `:communityId` from the route and dropped
      their `communityId` prop; `PaymentsPage` and `ReportsTab` keep theirs behind
      a one-line wrapper, being genuinely dual-use
- [x] `MonitoringTab` dissolved into `TrackerGrid` (the file was renamed to match
      what it now holds); its five branches are routes, its tab bar is the
      Monitoring section's
- [x] `CommunityProfileTab`: the whole MOB-04 record — geo hierarchy by name,
      profile fields, accessibility & transport, **structures & institutions**,
      **catchment area**, **priority needs**, gatekeepers, CBOs/FBOs — plus the
      at-a-glance roll-up and an Export menu
- [x] `CommunityService._serialize` gains `state_name`/`lga_name`/`ward_name` on
      detail responses, with `select_related` so list views pay nothing
- [x] `MobilizationDashboardService.community_summary` — the roll-up, approved-only,
      plans counted FINAL-only; `reporting.DashboardService.community` gates it on
      `VIEW_DASHBOARDS` and `GET /dashboards/community/<id>` serves it
- [x] `ExportService.render_community_profile` + `reporting/profile_render.py` +
      `templates/reporting/community_profile.html`;
      `GET /communities/<id>/profile/export?format=pdf|docx`
- [x] `python-docx==1.2.0` promoted from dev-only to a runtime dependency
- [x] Tests: `modules/reporting/tests/test_community_profile_export.py` (22),
      `CommunityProfileTab.test.tsx` (5), e2e `12-community-hub-ia.spec.ts`
- [x] Five existing e2e specs and `fixtures.ts` moved off `getByRole("tab")` for
      hub tabs — see Notes
- [x] `make openapi`; `make test`, `make lint`, `make lint-imports` green

## Acceptance
- [x] The hub shows five component tabs; every Mobilization and Monitoring tool is
      reachable at its own URL and survives a reload
- [x] `/communities/:id` redirects to Community Profile; each section index
      redirects to its first tool
- [x] The Community Profile tab renders every field MOB-04 captures
- [x] Both exports download, branded, with the settlement in the filename, and are
      audited
- [x] The roll-up and the document's at-a-glance section appear on the same terms
- [x] SRD + FRD amended; this phase logged in the overview table

## Notes / decisions log

- **"Community Profile", not "Assessment" (2026-08-26).** The tab was going to be
  renamed "Assessment", which reads well until you notice that *assessment* is
  already taken: MOB-09 is the Community Needs Assessment, it is the
  Needs & Priorities tool, and `W-MOB04-030` listed the hub's tools as
  "stakeholders, matrix, resources, **assessment**, plans" meaning exactly that. An
  Assessment tab would have sat one level *above* a tool with the better claim to
  the name. "Community Profile" keeps the SRD's own vocabulary and cannot be
  misread; the export, which was the point of the rename, landed regardless.

- **The SRD said this would not happen.** §8 read "the community hub gains
  Monitoring and Reports tabs … no navigation restructuring anticipated". It was
  wrong in the same way it was wrong about the project hub, and for the same
  reason: tools accumulate at whatever rank they were added, and nothing in a flat
  tab row ever pushes back. Both `W-SYS-021` and that line are amended rather than
  quietly outgrown.

- **Routes, not `useState`.** The hub's tab was component state, so no tool was
  linkable, every reload landed back on Profile, and back/forward did nothing.
  That was survivable at one level and would not have been at two — "the
  attendance sheet for this community" is a thing a supervisor says and could not
  send. `TabNav` already existed for this; the project hub had already paid for it.

- **The e2e suite had to move with it.** `TabNav` renders `NavLink`s, so every
  `getByRole("tab", …)` aimed at a hub tab stopped matching — five specs plus
  `fixtures.ts`. Worth noting *which* assertions survived: the `role="tab"` calls
  in `07-reporting-and-payments` are genuine in-page tab bars (the campaign's
  "plan vs actual", the Studio's "official pool") and stayed exactly as they were.
  The distinction is the useful one: a tab that is a place gets a URL, a tab that
  is a view of the same place does not.

- **`PlanService.export_count` cannot answer "plans finalized".** It counts a
  plan's *rows*, whatever its status, because it exists to size a spreadsheet. Used
  for the roll-up it would have reported a community of seven drafts as fully
  planned — the exact class of leak architecture §7.5 exists to prevent. The
  roll-up counts FINAL plans itself, and there is a test that fails if someone
  swaps it back.

- **The roll-up is gated once, and the document honours the gate.** The
  at-a-glance chips are `VIEW_DASHBOARDS` (`W-DASH-020` is a dashboard
  requirement, and `MobilizationDashboardService`'s helpers geo-scope but never
  authorize). The export calls the same gated service and simply omits the section
  when it fails, rather than failing the whole document — so a reader without the
  permission gets the profile, and the paper never states what the screen withheld.

- **Three MOB-04 fields had been captured and never shown.** `structures`,
  `nearby_communities` and `priority_needs` have been written into
  `Community.profile` since the tool shipped (`projects/services.py`, the
  materializer) and were rendered nowhere; `state`/`lga`/`ward` were serialized as
  bare uuids, so the hub identified a community without saying which ward it is in.
  A document that omitted the ward would have been worse than no document, which is
  how this surfaced. `functional` arrives as a bool *or* a string depending on the
  capture version, and `priority_needs` as a dict *or* a list — normalized once in
  the service so the PDF and the Word file cannot disagree.

- **No letterhead image in the Word file.** The PDF path lets WeasyPrint fetch
  `org.logo_url` itself; doing the same for .docx would mean pulling image bytes
  over the network mid-request to embed them. The organization name carries the
  letterhead instead. Recorded in `W-SYS-033` so nobody reads it as an oversight.

- **`python-docx` is a runtime dependency now.** It arrived as a dev-only tool for
  `scripts/build_docx.py` (docs → .docx) and its comment said "not imported by the
  app". It is now. MIT, so `make licences` is unaffected, and pure Python, so no
  Dockerfile changed. The script keeps its own copy of the OOXML helpers rather
  than importing from `reporting`: it is a docs tool and stays outside the app.

- **The Word export 500'd on a stale image, and had no business doing so
  (2026-08-26).** `python-docx` moved into `requirements.txt`, but a dev container
  built before that still held the old site-packages, so the first real request
  raised `ModuleNotFoundError: No module named 'docx'` as a Django debug page.
  Rebuilding the image is the operational half. The defect is the other half: the
  PDF path has always funnelled a missing or broken renderer through `_weasy_pdf`
  into a `SERVICE_UNAVAILABLE` envelope, and the docx path imported and called its
  renderer inline with no guard at all — so the one format that depended on a
  brand-new dependency was the one with no way to say so. `_profile_docx` now
  mirrors `_weasy_pdf` exactly, including the reason the two must fail
  independently: they share no renderer, so WeasyPrint being fine says nothing
  about python-docx. Pinned by
  `test_word_export_degrades_when_python_docx_is_missing`, which also asserts the
  PDF still renders while the Word path is broken.

  Worth naming what the test suite could not have caught: `test_docx_bytes` fails
  the moment the dependency is absent, so CI covers a *missing* dependency. What
  slipped through was a **stale image** — the dependency present in the repo and
  absent from the container. Anything that adds a runtime dependency needs
  `docker compose -f docker-compose.dev.yml build web` before it is exercised
  through the containers, and the images rebuild from `requirements.txt` so the
  changed file invalidates the pip layer on its own.

- **Reporting was deliberately left out of scope.** The original request also
  asked for a community-scoped Reporting tab bringing the project-level reporting
  down per community, and it was deferred. Worth recording what the groundwork
  found, because it is most of the work: `ReportService.list_reports` and
  `official_pool` already filter on `scope__community`, and the endpoints already
  whitelist the `community` query param — so the report *lists* are nearly free.
  What is not free is anything chart-shaped: every `DashboardService` method
  (`mobilization`, `monitoring`, `campaign`, `reports`, `timeseries`, `provenance`)
  takes `project_id` only. Two known gaps if it is picked up:
  `ReportService._export_qs` ignores a `community` filter, so a community-scoped
  pool export silently returns the project's rows; and `PoolFilters` in
  `features/reports/api.ts` has no `community` field. The hub's existing Reports
  tab (weekly only, `W-REP-001`) was left exactly where it was.
