import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { useAuth } from "@/features/auth/context";
import { DashboardWidgets } from "@/features/dashboard/DashboardWidgets";

import { EditProjectDialog } from "./ProjectsPage";
import { projectQueryOptions } from "@/features/projects/queries";

export function ProjectOverviewPage() {
  const { projectId = "" } = useParams();
  const navigate = useNavigate();
  const { hasPermission } = useAuth();
  const canViewDashboard = hasPermission("view_dashboards");
  const canManage = hasPermission("manage_projects");
  const [editing, setEditing] = useState(false);

  const projectQuery = useQuery(projectQueryOptions(projectId));

  const project = projectQuery.data;

  if (projectQuery.isError || (!projectQuery.isLoading && !project)) {
    return <ErrorState title="Couldn't load this project" onRetry={() => projectQuery.refetch()} />;
  }

  return (
    <div className="space-y-6">
      {canViewDashboard ? <DashboardWidgets projectId={projectId} /> : null}

      <Card>
        <CardContent className="grid gap-5 pt-6 sm:grid-cols-2">
          <Detail label="Programme type" value={project?.programme_type || "—"} />
          <Detail label="Start date" value={project?.start_date || "—"} />
          <Detail label="End date" value={project?.end_date || "—"} />
          {/* The states a project covers decide where its communities may be
              mapped (W-SYS-023), which made them the one field governing capture
              that the project's own page never showed. */}
          <Detail
            label="States covered"
            value={project?.states?.length ? project.states.map((s) => s.name).join(", ") : "—"}
            capitalize={false}
          />
        </CardContent>
      </Card>

      <div className="flex flex-wrap gap-2">
        <Button onClick={() => navigate(`/projects/${projectId}/communities`)}>View communities</Button>
        {hasPermission("edit_community_mapping") ? (
          <Button variant="secondary" onClick={() => navigate(`/projects/${projectId}/communities`)}>
            Map a community
          </Button>
        ) : null}
        {canManage ? (
          <Button variant="secondary" onClick={() => setEditing(true)}>
            Edit project
          </Button>
        ) : null}
      </div>

      <EditProjectDialog projectId={editing ? projectId : null} onClose={() => setEditing(false)} />
    </div>
  );
}

function Detail({ label, value, capitalize = true }: { label: string; value: string; capitalize?: boolean }) {
  return (
    <div>
      <div className="text-eyebrow uppercase text-muted-foreground">{label}</div>
      <div className={`mt-0.5 text-body text-foreground${capitalize ? " capitalize" : ""}`}>{value}</div>
    </div>
  );
}
