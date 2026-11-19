import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { Link, Outlet, useParams } from "react-router-dom";

import { AccessDenied, isAccessError } from "@/app/denied";
import { ErrorState } from "@/components/ui/error-state";
import { Skeleton } from "@/components/ui/skeleton";
import { TabNav } from "@/components/ui/tab-nav";
import { groupDigits } from "@/components/ui/number-input";
import { communityQueryOptions } from "@/features/projects/queries";

/**
 * Community hub (W-SYS-021).
 *
 * This was a flat row of ten tabs, seven of which were Mobilization tools sitting
 * at the same rank as the Monitoring component. It is now one tab per CoMM-R
 * component — the same restructure the project hub already made — each opening its
 * own tools. Activity stays top-level because an audit trail cuts across every
 * component rather than belonging to one, exactly as Reviews does in the project
 * hub.
 *
 * Route-driven, so every tool is addressable: the tabs used to be `useState`, which
 * meant a reload always landed back on Profile and "the attendance sheet for this
 * community" was a thing you could describe but not send anyone.
 */
export function CommunityHubLayout() {
  const { communityId = "" } = useParams();
  const query = useQuery(communityQueryOptions(communityId));
  const community = query.data;

  if (isAccessError(query.error)) return <AccessDenied error={query.error} />;
  if (query.isError) return <ErrorState title="Community not found" onRetry={() => query.refetch()} />;

  const base = `/communities/${communityId}`;
  const tabs = [
    { to: `${base}/profile`, label: "Community Profile" },
    { to: `${base}/mobilization`, label: "Mobilization" },
    { to: `${base}/monitoring`, label: "Monitoring" },
    // "Reporting" rather than "Reports" since 2026-09-20: the tab is a component
    // holding three tools now, and "Reports" is the name of one of them — the same
    // shape, and the same word, the project hub already uses.
    { to: `${base}/reporting`, label: "Reporting" },
    { to: `${base}/activity`, label: "Activity" },
  ];

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        {community ? (
          <Link to={`/projects/${community.project}/communities`} className="inline-flex items-center gap-1 text-small text-interactive hover:underline">
            <ArrowLeft className="h-3.5 w-3.5" /> Communities
          </Link>
        ) : (
          <Skeleton className="h-4 w-28" />
        )}
        {community ? <h1 className="text-h1 text-foreground">{community.settlement_name}</h1> : <Skeleton className="h-8 w-56" />}
        {community ? (
          <p className="text-small text-muted-foreground">
            {community.accessibility_status || "—"} · {groupDigits(community.estimated_population) || "—"} people
          </p>
        ) : (
          <Skeleton className="h-4 w-40" />
        )}
      </div>

      <TabNav items={tabs} />

      <Outlet />
    </div>
  );
}
