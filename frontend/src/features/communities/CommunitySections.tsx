import { useQuery } from "@tanstack/react-query";
import { Layers } from "lucide-react";
import { Outlet, useParams } from "react-router-dom";

import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { TabNav } from "@/components/ui/tab-nav";
import { useAuth } from "@/features/auth/context";
import { AttendancePanel } from "@/features/monitoring/AttendancePanel";
import { SupervisionPanel } from "@/features/monitoring/SupervisionPanel";
import { TrackerGrid } from "@/features/monitoring/TrackerGrid";
import { PaymentsPage } from "@/features/payments/PaymentsPage";
import { ReportsTab } from "@/features/reports/ReportsTab";
import { communityQueryOptions } from "@/features/projects/queries";

/**
 * The second tab bar inside a community: one section per CoMM-R component, each
 * holding the tools that belong to it — the same shape `ProjectSections` gives a
 * project one level up.
 *
 * The tools themselves did not move; these are the same components, mounted where
 * the work happens instead of in a flat ten-tab row. Each section's index
 * redirects to its first tool rather than rendering a landing page, because a
 * section is a grouping, not a destination.
 */
function SectionTabs({ items }: { items: { to: string; label: string }[] }) {
  return (
    <div className="space-y-4">
      <TabNav items={items} />
      <Outlet />
    </div>
  );
}

export function CommunityMobilizationSection() {
  const { communityId = "" } = useParams();
  const base = `/communities/${communityId}/mobilization`;
  return (
    <SectionTabs
      items={[
        { to: `${base}/stakeholders`, label: "Stakeholders" },
        { to: `${base}/matrix`, label: "Matrix" },
        { to: `${base}/resources`, label: "Resources" },
        { to: `${base}/needs`, label: "Needs & Priorities" },
        { to: `${base}/problems`, label: "Problems" },
        { to: `${base}/plans`, label: "Plans" },
      ]}
    />
  );
}

export function CommunityMonitoringSection() {
  const { communityId = "" } = useParams();
  const base = `/communities/${communityId}/monitoring`;
  return (
    <SectionTabs
      items={[
        { to: `${base}/implementation`, label: "Implementation" },
        { to: `${base}/transition`, label: "Transition" },
        { to: `${base}/supervision`, label: "Supervision" },
      ]}
    />
  );
}

/**
 * Reporting: what this community *files*, as against what Monitoring maintains.
 *
 * Attendance and the payment sheet moved here from Monitoring (2026-09-20, on
 * request). The workbook codes stay MON-04 and REP-03 — a code is a tool's identity
 * on both sides of the sync contract — but neither is a tracker a team keeps
 * current. An attendance sheet is the means of verification an Activity Report
 * cites, and a payment sheet is validated against that very sheet, so both belong
 * beside the reports rather than beside the trackers. The handset moved them for
 * the same reason a fortnight ago (`tools.dart`, MON-04's `categoryOverride`);
 * this is the web catching up, so a worker and a reviewer now find them in the
 * same place.
 */
export function CommunityReportingSection() {
  const { communityId = "" } = useParams();
  const { hasPermission } = useAuth();
  const base = `/communities/${communityId}/reporting`;
  // REP-03 is role-isolated (W-UI-006): the tab only appears for the roles the
  // endpoint would answer, so nobody is offered a view that will 403. The route
  // is guarded too, and the server decides masking per request either way.
  const canSeePayments = hasPermission("manage_payments") || hasPermission("manage_reports");
  return (
    <SectionTabs
      items={[
        { to: `${base}/reports`, label: "Reports" },
        { to: `${base}/attendance`, label: "Attendance" },
        ...(canSeePayments ? [{ to: `${base}/payments`, label: "Payment sheets" }] : []),
      ]}
    />
  );
}

// -- tool routes ------------------------------------------------------------- //
// `named()` in the router hands each route a prop-less component, so the tools
// that still take props are reached through a one-line wrapper. Everything else
// reads `:communityId` from the route itself.

export function ImplementationTrackerRoute() {
  const { communityId = "" } = useParams();
  return <TrackerGrid communityId={communityId} kind="implementation" />;
}

export function TransitionTrackerRoute() {
  const { communityId = "" } = useParams();
  return <TrackerGrid communityId={communityId} kind="transition" />;
}

export function SupervisionRoute() {
  const { communityId = "" } = useParams();
  return <SupervisionPanel communityId={communityId} />;
}

export function AttendanceRoute() {
  const { communityId = "" } = useParams();
  // The attendance form needs the project as well as the community: the activity
  // anchor's plan rows are a project's (W-MON-04-040). Same shape the reports tab
  // already uses — the hub has the community in the URL and the project one level up.
  const query = useQuery(communityQueryOptions(communityId));
  return <AttendancePanel communityId={communityId} projectId={query.data?.project} />;
}

export function CommunityPaymentsRoute() {
  const { communityId = "" } = useParams();
  // The sheets paid for this community. Same component as the pool page, so a
  // sheet reads and masks identically whichever door it was opened from.
  return <PaymentsPage communityId={communityId} />;
}

export function CommunityReportsRoute() {
  const { communityId = "" } = useParams();
  const query = useQuery(communityQueryOptions(communityId));
  const projectId = query.data?.project;
  // The reports tab needs the project as well as the community; the hub already
  // fetched the community, so this reads the same cache entry rather than refetching.
  if (!projectId) return null;
  return <ReportsTab communityId={communityId} projectId={projectId} />;
}

export function CommunityActivityRoute() {
  return (
    <Card>
      <EmptyState icon={Layers} title="Activity" description="This tool arrives in a later phase of the rollout." />
    </Card>
  );
}
