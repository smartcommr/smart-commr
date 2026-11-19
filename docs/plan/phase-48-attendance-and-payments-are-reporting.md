# Phase 48 — Attendance and the payment sheet are Reporting, not Monitoring

## Status: ☑ done (web only; the handset moved MON-04 on 2026-09-09 and needs no change)

## Goal
On the web, a community's attendance sheets and payment sheets sat under **Monitoring**, beside the living trackers. Neither is a tracker a team keeps current: an attendance sheet is the means of verification an Activity Report cites, and a payment sheet is validated against that very sheet before it can be finalized (W-REP-013). Both belong beside the reports a community files. Asked for 2026-09-20.

## Requirement IDs
W-SYS-021 (hub information architecture), W-MON-04-010, W-REP-006, W-REP-013. No API, no permission and no data change — this is where two existing tools are *mounted*.

## Depends on
28 (community hub IA), 39 (attendance anchored to its activity), 21 (payment sheets).

## Tasks
- [x] `CommunityReportingSection`: Reports · Attendance · Payment sheets, the last still gated on `manage_payments` or `manage_reports` (W-UI-006)
- [x] `CommunityMonitoringSection` keeps Implementation · Transition · Supervision
- [x] The hub's own tab reads **Reporting** at `/communities/:id/reporting`, the word and the shape the project hub already uses; `Reports` becomes the tool inside it
- [x] The three previous paths redirect rather than 404: `monitoring/attendance`, `monitoring/payments` and `reports`
- [x] The sidebar's note about where payment sheets went now says Reporting
- [x] e2e: flow 12's section table gains Reporting and loses Attendance from Monitoring, plus a redirect test; flow 9 reaches payment sheets through Reporting

## Acceptance
- [x] `tsc` clean, vitest 182, `12-community-hub-ia` and `09-project-hub-ia` green, axe audits unchanged
- [x] Manual (browser): the hub reads Community Profile · Mobilization · Monitoring · Reporting · Activity; Reporting opens on Reports with Attendance and Payment sheets beside it; an old `monitoring/attendance` link lands on `reporting/attendance` with the right tab lit

## Notes / decisions log
- **The workbook codes did not move.** The tools stay MON-04 and REP-03. A code is a tool's identity on both sides of the sync contract and in every stored submission; renaming one to match a tab would break the contract to buy a tidier prefix. This phase moves where a tool is *mounted*, nothing else.
- **The handset was already right.** `tools.dart` gave MON-04 a `categoryOverride` to Reporting on 2026-09-09, for this same reason. The web was the odd one out, so a worker filing a sheet and a reviewer reading it were looking in two differently-named places. They now agree.
- **Caught by looking, not by the test I wrote for it.** The first redirect used `..`, which from a route two segments deep (`:communityId` → `monitoring` → `attendance`) reaches `monitoring`, landing on `monitoring/reporting/attendance`. The e2e asserted a URL *suffix*, and the wrong answer ends the same way as the right one, so it passed. The redirect is `../..` and the assertion is now the whole path. Worth remembering for the next section move: a suffix match cannot tell these two apart.
