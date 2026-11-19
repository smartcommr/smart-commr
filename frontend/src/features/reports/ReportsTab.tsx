import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { Tabs } from "@/components/ui/tabs";
import { useAuth } from "@/features/auth/context";
import { queryKeys } from "@/lib/query-keys";

import { listReportTemplates } from "./api";
import { FieldReportsPanel } from "./FieldReportsPanel";
import { NewReportDialog } from "./NewReportDialog";
import { ReportInstanceList } from "./ReportInstanceList";

/**
 * Community-hub Reports tab (W-REP-001): the weekly reports scoped to this
 * community. Creating one here pins its scope to the community, so every figure
 * in the facts document is narrowed to it.
 */
export function ReportsTab({ communityId, projectId }: { communityId: string; projectId: string }) {
  const navigate = useNavigate();
  const { hasPermission } = useAuth();
  const [creating, setCreating] = useState(false);
  const [view, setView] = useState<"weekly" | "field">("weekly");

  const templates = useQuery({ queryKey: queryKeys.reportTemplates, queryFn: async () => (await listReportTemplates()).data ?? [] });
  const weekly = (templates.data ?? []).find((t) => t.template === "weekly");
  const canEdit = hasPermission("manage_reports");

  if (templates.isLoading) return <Spinner />;
  if (!weekly?.available) return <p className="text-small text-muted-foreground">No report templates are available yet.</p>;

  return (
    <div className="space-y-4">
      <Tabs
        tabs={[
          { key: "weekly", label: "Weekly reports" },
          { key: "field", label: "Field reports" },
        ]}
        active={view}
        onChange={(key) => setView(key as "weekly" | "field")}
      />
      {view === "field" ? (
        <FieldReportsPanel templates={templates.data ?? []} projectId={projectId} communityId={communityId} onOpen={(report) => navigate(`/reports/${report.template}/${report.id}`)} />
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-small text-muted-foreground">Weekly reports for this community — generated from its approved activity reports for the chosen week.</p>
            {canEdit ? (
              <Button size="sm" onClick={() => setCreating(true)}>
                <Plus className="mr-1.5 h-4 w-4" /> Generate weekly report
              </Button>
            ) : null}
          </div>
          <ReportInstanceList
            template="weekly"
            filters={{ project: projectId, community: communityId }}
            onOpen={(reportId) => navigate(`/reports/weekly/${reportId}`)}
            emptyAction={canEdit ? () => setCreating(true) : undefined}
          />
        </>
      )}
      {creating ? (
        <NewReportDialog
          template={weekly}
          open
          onOpenChange={setCreating}
          fixedProject={projectId}
          fixedCommunity={communityId}
          onCreated={(reportId) => navigate(`/reports/weekly/${reportId}`)}
        />
      ) : null}
    </div>
  );
}
