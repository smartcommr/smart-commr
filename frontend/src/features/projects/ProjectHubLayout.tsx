import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { Link, Outlet, useParams } from "react-router-dom";

import { AccessDenied } from "@/app/denied";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { TabNav } from "@/components/ui/tab-nav";
import { useAuth } from "@/features/auth/context";

import { projectQueryOptions } from "@/features/projects/queries";

const statusTone = (status?: string) => (status === "active" ? "success" : status === "paused" ? "warning" : "outline");

/**
 * Project workspace hub: a project is the container for its communities and
 * submissions, so everything project-scoped lives here behind a tab bar. The
 * Reviews tab only renders for users who can review submissions.
 */
export function ProjectHubLayout() {
  const { projectId = "" } = useParams();
  const { hasPermission } = useAuth();
  const projectQuery = useQuery(projectQueryOptions(projectId));
  const project = projectQuery.data;

  // One tab per CoMM-R component, so the hub reads the way the framework does
  // (Mobilization · Monitoring · Reporting) rather than as a flat list of tools.
  // Each opens a second bar of its own tools — see ProjectSections.
  //
  // Reviews stays top-level rather than filing under a component: it is the gate
  // every component's data passes through (architecture §7.5), it is the reviewer's
  // daily queue, and it is the only route to it.
  const tabs = [
    { to: `/projects/${projectId}`, label: "Overview", end: true },
    { to: `/projects/${projectId}/mobilization`, label: "Mobilization" },
    { to: `/projects/${projectId}/monitoring`, label: "Monitoring" },
    { to: `/projects/${projectId}/reporting`, label: "Reporting" },
    ...(hasPermission("review_submissions") ? [{ to: `/projects/${projectId}/review`, label: "Reviews" }] : []),
  ];

  // A project the caller is not assigned to (or that does not exist) → home.
  if (projectQuery.isError) return <AccessDenied error={projectQuery.error} />;

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <Link to="/projects" className="inline-flex items-center gap-1 text-small text-interactive hover:underline">
          <ArrowLeft className="h-3.5 w-3.5" /> Projects
        </Link>
        <div className="flex flex-wrap items-center gap-3">
          {project ? <h1 className="text-h1 text-foreground">{project.name}</h1> : <Skeleton className="h-8 w-56" />}
          {project ? (
            <div className="flex flex-wrap gap-1.5">
              <Badge variant={statusTone(project.status)}>{project.status}</Badge>
            </div>
          ) : null}
        </div>
      </div>

      <TabNav items={tabs} />

      <Outlet />
    </div>
  );
}
