import { Navigate, Outlet, useParams } from "react-router-dom";

import { TabNav } from "@/components/ui/tab-nav";
import { useAuth } from "@/features/auth/context";

/**
 * The second tab bar inside a project: one section per CoMM-R component, each
 * holding the tools that belong to it.
 *
 * The tools themselves did not move — these are the same pages, mounted where the
 * work happens instead of in a flat sidebar. Their old top-level paths still
 * resolve, so bookmarks and existing links keep working; they are simply no longer
 * offered in the nav.
 *
 * Each section's index redirects to its first tool rather than rendering a landing
 * page, because a section is a grouping, not a destination.
 */
function SectionTabs({ items }: { items: { to: string; label: string }[] }) {
  return (
    <div className="space-y-4">
      <TabNav items={items} />
      <Outlet />
    </div>
  );
}

export function MobilizationSection() {
  const { projectId = "" } = useParams();
  const base = `/projects/${projectId}/mobilization`;
  return (
    <SectionTabs
      items={[
        { to: `${base}/communities`, label: "Communities" },
        { to: `${base}/screenings`, label: "Screenings" },
        { to: `${base}/tor`, label: "Terms of Reference" },
      ]}
    />
  );
}

export function MonitoringSection() {
  const { projectId = "" } = useParams();
  const base = `/projects/${projectId}/monitoring`;
  return (
    <SectionTabs
      items={[
        { to: `${base}/dip`, label: "DIP" },
        { to: `${base}/dissemination`, label: "Dissemination" },
      ]}
    />
  );
}

export function ReportingSection() {
  const { projectId = "" } = useParams();
  const { hasPermission } = useAuth();
  const base = `/projects/${projectId}/reporting`;
  return (
    <SectionTabs
      items={[
        // Project reports first (decided 2026-09-06): the Studio is where the field's
        // activity reports and the roll-ups generated from them live; the campaign
        // dashboard is the narrower, campaign-only view. Named "Project reports"
        // rather than "Reports": inside a project, the unqualified word would read
        // as the whole pool, which is what the studio shows everywhere else.
        ...(canSeeReports(hasPermission) ? [{ to: `${base}/reports`, label: "Project reports" }] : []),
        { to: `${base}/campaign`, label: "Campaign" },
      ]}
    />
  );
}

function canSeeReports(hasPermission: (p: string) => boolean): boolean {
  return hasPermission("manage_reports") || hasPermission("approve_reports");
}

/** Where `/projects/:id/reporting` lands: the Studio when the user may see it,
 * otherwise the campaign dashboard — never a permission wall on a bare section URL. */
export function ReportingIndexRedirect() {
  const { hasPermission } = useAuth();
  return <Navigate to={canSeeReports(hasPermission) ? "reports" : "campaign"} replace />;
}
