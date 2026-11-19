import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { EmptyState } from "@/components/ui/empty-state";
import { Field } from "@/components/ui/field";
import { PageHeader } from "@/components/ui/page-header";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { listProjects } from "@/features/projects/api";
import { queryKeys } from "@/lib/query-keys";

import { CampaignWidgets } from "./CampaignWidgets";
import { DashboardWidgets } from "./DashboardWidgets";
import { MonitoringWidgets } from "./MonitoringWidgets";

/**
 * Mobilization dashboards (W-DASH-010/040). Dashboards are project-scoped, so the
 * page picks a project then renders its approved-only overview; managers can flip
 * the operational (unreviewed) toggle inside the widgets. Gated by view_dashboards
 * (donors reach this and only this — the payload is PII-free by construction).
 */
export function DashboardsPage() {
  const [params, setParams] = useSearchParams();
  const projectsQuery = useQuery({ queryKey: queryKeys.projects, queryFn: async () => (await listProjects()).data ?? [] });
  const projects = projectsQuery.data ?? [];

  const urlProject = params.get("project") ?? "";
  const [selected, setSelected] = useState(urlProject);

  // Default to the first project once loaded (unless the URL pinned one).
  useEffect(() => {
    if (!selected && projects.length) setSelected(urlProject || projects[0].id);
  }, [projects, selected, urlProject]);

  const choose = (id: string) => {
    setSelected(id);
    setParams(id ? { project: id } : {}, { replace: true });
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Dashboards"
        description="Approved mobilization figures by project. Click any number to trace its contributing records."
        actions={
          <div className="w-64">
            <Field label="Project" htmlFor="dash-project">
              {projectsQuery.isLoading ? (
                <Skeleton className="h-9 w-full" />
              ) : (
                <Select value={selected} onValueChange={choose}>
                  <SelectTrigger id="dash-project">
                    <SelectValue placeholder="Select a project" />
                  </SelectTrigger>
                  <SelectContent>
                    {projects.map((p) => (
                      <SelectItem key={p.id} value={p.id}>
                        {p.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
            </Field>
          </div>
        }
      />

      {!projectsQuery.isLoading && projects.length === 0 ? (
        <EmptyState title="No projects yet" description="Dashboards appear once a project has mapped communities and approved tools." />
      ) : selected ? (
        <div className="space-y-8">
          <DashboardWidgets projectId={selected} />
          <MonitoringWidgets projectId={selected} />
          <CampaignWidgets projectId={selected} />
        </div>
      ) : null}
    </div>
  );
}
