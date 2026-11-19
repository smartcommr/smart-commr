import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, MessageSquare, Smartphone, Sparkles } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DataTable, type Column } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { PaginationBar } from "@/components/ui/pagination-bar";
import { useAuth } from "@/features/auth/context";
import { queryKeys } from "@/lib/query-keys";

import { listFieldReports, startFieldReportBundle, STATE_VARIANT, type ReportSummary, type TemplateCard } from "./api";
import { FactsStateCell } from "./cells";
import { FieldReportFilterBar } from "./FieldReportFilterBar";
import { FieldReportSelectionToolbar } from "./FieldReportSelectionToolbar";
import { GenerateSynthesisDialog } from "./GenerateSynthesisDialog";
import { useAiCapabilities } from "./useAi";
import { useExportJob } from "./useExportJob";
import { useFieldReportFilters } from "./useFieldReportFilters";

const PAGE_SIZE = 25;

/**
 * The Field Reports view (W-REP-009, FR-W-073): who filed what, where and for which
 * period — the reports that arrived from handsets and are reviewed in the Studio.
 * Rows can be selected across pages and exported as a zip of Word documents
 * (W-REP-010, approved only).
 */
export function FieldReportsPanel({
  templates,
  projectId,
  communityId,
  onOpen,
  onSynthesisCreated,
}: {
  templates: TemplateCard[];
  projectId?: string;
  communityId?: string;
  onOpen: (report: ReportSummary) => void;
  /** Where to go once a synthesis instance exists (W-REP-011). Absent → no button. */
  onSynthesisCreated?: (reportId: string) => void;
}) {
  const { hasPermission } = useAuth();
  const ai = useAiCapabilities();
  const [generating, setGenerating] = useState(false);
  const synthesis = templates.find((t) => t.template === "project_synthesis");
  const canSynthesise = Boolean(onSynthesisCreated) && hasPermission("manage_reports") && ai.drafting && Boolean(synthesis?.available);
  const { filters, period, page, set, setPeriod, setPage } = useFieldReportFilters({ project: projectId, community: communityId });
  // Rows, not just ids: "n selected · k approved" must survive paging away.
  const [selected, setSelected] = useState<Record<string, ReportSummary>>({});

  const list = useQuery({
    queryKey: queryKeys.fieldReports(JSON.stringify({ ...filters, page })),
    queryFn: async () => (await listFieldReports(filters, { limit: PAGE_SIZE, offset: page * PAGE_SIZE })).data,
    refetchInterval: (q) => ((q.state.data?.results ?? []).some((r) => r.facts_state === "pending" || r.facts_state === "building") ? 2000 : false),
  });
  const rows = list.data?.results ?? [];
  const total = list.data?.count ?? 0;

  const exporter = useExportJob({ fallbackName: (job) => `field-reports-${new Date().toISOString().slice(0, 10)}.${job.format}` });
  const canExport = hasPermission("manage_reports");

  const columns: Column<ReportSummary>[] = [
    {
      key: "submitted_by",
      header: "Submitted by",
      render: (r) => (
        <div>
          <div className="font-medium text-foreground">{r.submitted_by?.name || r.prepared_by || "—"}</div>
          {r.submitted_by?.email ? <div className="text-caption text-muted-foreground">{r.submitted_by.email}</div> : null}
        </div>
      ),
    },
    {
      key: "report",
      header: "Report",
      render: (r) => (
        <div>
          <Badge variant="outline">{r.template_label}</Badge>
          {r.title ? <div className="mt-1 text-caption text-muted-foreground">{r.title}</div> : null}
        </div>
      ),
    },
    {
      key: "community",
      header: "Community",
      render: (r) =>
        r.community ? (
          <div>
            <div className="text-foreground">{r.community.name}</div>
            <div className="text-caption text-muted-foreground">{[r.community.lga_name, r.community.state_name].filter(Boolean).join(" · ")}</div>
          </div>
        ) : (
          <span className="text-muted-foreground">Project-level</span>
        ),
    },
    {
      key: "period",
      header: "Period",
      render: (r) => (
        <span className="tabular-nums">
          {r.period_start} → {r.period_end}
        </span>
      ),
    },
    {
      key: "state",
      header: "State",
      render: (r) => (
        <div className="flex items-center gap-1.5">
          <Badge variant={STATE_VARIANT[r.state]}>{r.state_label}</Badge>
          {r.open_flags ? (
            <Badge variant="warning" className="gap-1">
              <AlertTriangle className="h-3 w-3" /> {r.open_flags}
            </Badge>
          ) : null}
        </div>
      ),
    },
    { key: "facts", header: "Facts", render: (r) => <FactsStateCell report={r} /> },
    {
      key: "comments",
      header: "Comments",
      className: "text-right",
      render: (r) => (
        <span className="inline-flex items-center gap-1 text-muted-foreground tabular-nums">
          <MessageSquare className="h-3.5 w-3.5" /> {r.comment_count}
        </span>
      ),
    },
    { key: "submitted", header: "Submitted", render: (r) => new Date(r.created_at).toLocaleDateString() },
  ];

  const selectedRows = Object.values(selected);

  return (
    <div className="space-y-4">
      <FieldReportFilterBar filters={filters} period={period} templates={templates} hideProject={!!projectId} hideGeo={!!communityId} onChange={set} onPeriodChange={setPeriod} />

      {canSynthesise ? (
        <div className="flex justify-end">
          <Button size="sm" variant="secondary" title={ai.reachable ? "Draft one narrative over the approved field reports these filters match" : ai.message} disabled={!ai.reachable} onClick={() => setGenerating(true)}>
            <Sparkles className="mr-1.5 h-3.5 w-3.5" /> Generate project report (AI)
          </Button>
        </div>
      ) : null}

      {canExport ? (
        <FieldReportSelectionToolbar
          selected={selectedRows}
          totalMatching={total}
          busy={exporter.busy}
          onClear={() => setSelected({})}
          onExportSelected={() => void exporter.run(() => startFieldReportBundle({ ids: selectedRows.map((r) => r.id) }))}
          onExportAll={() => void exporter.run(() => startFieldReportBundle({ filters }))}
        />
      ) : null}

      <DataTable
        columns={columns}
        rows={rows}
        loading={list.isLoading}
        error={list.isError ? "Couldn't load field reports." : null}
        onRetry={() => list.refetch()}
        onRowClick={onOpen}
        selectable={canExport}
        selectedIds={Object.keys(selected)}
        selectionLabel={(r) => `Select ${r.template_label} by ${r.submitted_by?.name || r.prepared_by || "unknown"} for ${r.period_start}`}
        onSelectionChange={(ids) => {
          const keep = new Set(ids);
          setSelected((prev) => {
            const next: Record<string, ReportSummary> = {};
            for (const id of ids) {
              const row = prev[id] ?? rows.find((r) => r.id === id);
              if (row) next[id] = row;
            }
            for (const id of Object.keys(prev)) if (!keep.has(id)) delete next[id];
            return next;
          });
        }}
        emptyState={
          <EmptyState
            icon={Smartphone}
            title="No field reports match"
            description="Reports filed from the handset land here the moment they sync. Widen the filters, or check that the field team has synced."
          />
        }
      />

      <PaginationBar page={page} pageSize={PAGE_SIZE} total={total} onPage={setPage} noun="field reports" />

      {generating && onSynthesisCreated ? (
        <GenerateSynthesisDialog open onOpenChange={(open) => !open && setGenerating(false)} filters={filters} period={period} templates={templates} projectId={projectId} onCreated={onSynthesisCreated} />
      ) : null}
    </div>
  );
}
