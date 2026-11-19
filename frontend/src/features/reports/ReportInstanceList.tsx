import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { AlertTriangle, FileBarChart, Loader2 } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DataTable, type Column } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { SearchFilterBar } from "@/components/ui/search-filter-bar";
import { queryKeys } from "@/lib/query-keys";

import {
  listReports,
  STATE_VARIANT,
  type ReportSource,
  type ReportSummary,
} from "./api";
import { scopeLabelOf } from "./rollup";

/** Where a report came from (W-REP-008/012) — so a weekly *generated* from activity
 * reports is never confused with one *filed* from the handset. */
export const SOURCE_LABELS: Record<ReportSource, string> = {
  web: "Generated",
  field: "Filed from the field",
  synthesis: "AI synthesis",
};
export const SOURCE_VARIANT: Record<
  ReportSource,
  "outline" | "default" | "gold"
> = { web: "outline", field: "default", synthesis: "gold" };

/** Instance list with state chips (W-REP-001), reused by the Studio and the
 * community hub's Reports tab. Facts still assembling shows as a live chip so the
 * user knows the figures are on their way (FR-W-070 step 1). */
export function ReportInstanceList({
  template,
  filters = {},
  onOpen,
  emptyAction,
}: {
  template: string;
  filters?: { project?: string; state?: string; community?: string };
  onOpen: (reportId: string) => void;
  emptyAction?: () => void;
}) {
  // Local rather than in the URL: a page can hold one of these per template tab, and
  // one search box per list must not drive the others (phase 52).
  const [search, setSearch] = useState<Record<string, string>>({});
  const effective = { ...filters, ...search };
  const key = JSON.stringify(effective);
  const query = useQuery({
    queryKey: queryKeys.reports(template, key),
    queryFn: async () => (await listReports(template, effective)).data ?? [],
    placeholderData: keepPreviousData,
    // While any instance is still assembling, keep polling so the chip settles.
    refetchInterval: (q) =>
      (q.state.data ?? []).some(
        (r) => r.facts_state === "pending" || r.facts_state === "building",
      )
        ? 2000
        : false,
  });

  const columns: Column<ReportSummary>[] = [
    {
      key: "period",
      header: "Period",
      render: (r) => (
        <div>
          <div className="font-medium text-foreground">
            {r.period_start} → {r.period_end}
          </div>
          {r.title ? (
            <div className="text-caption text-muted-foreground">{r.title}</div>
          ) : null}
          {(r.template === "weekly" || r.template === "monthly") &&
          scopeLabelOf(r.scope) ? (
            <div className="text-caption text-muted-foreground">
              {scopeLabelOf(r.scope)}
            </div>
          ) : null}
        </div>
      ),
    },
    { key: "project", header: "Project", render: (r) => r.project_name || "—" },
    {
      key: "source",
      header: "Source",
      render: (r) => (
        <Badge variant={SOURCE_VARIANT[r.source] ?? "outline"}>
          {SOURCE_LABELS[r.source] ?? r.source}
        </Badge>
      ),
    },
    {
      key: "state",
      header: "State",
      render: (r) => (
        <Badge variant={STATE_VARIANT[r.state]}>{r.state_label}</Badge>
      ),
    },
    {
      key: "facts",
      header: "Facts",
      render: (r) =>
        r.facts_state === "ready" ? (
          <span className="text-muted-foreground tabular-nums">
            v{r.facts_version}
          </span>
        ) : r.facts_state === "failed" ? (
          <Badge variant="destructive">Failed</Badge>
        ) : (
          <span className="inline-flex items-center gap-1.5 text-muted-foreground">
            <Loader2 className="h-3.5 w-3.5 animate-spin" /> Assembling
          </span>
        ),
    },
    {
      key: "flags",
      header: "Flags",
      className: "text-right",
      render: (r) =>
        r.open_flags ? (
          <Badge variant="warning" className="gap-1">
            <AlertTriangle className="h-3 w-3" /> {r.open_flags}
          </Badge>
        ) : (
          <span className="text-muted-foreground">—</span>
        ),
    },
    {
      key: "prepared_by",
      header: "Prepared by",
      render: (r) => r.prepared_by || "—",
    },
  ];

  return (
    <div className="space-y-3">
      <SearchFilterBar
        values={search}
        onChange={(patch) =>
          setSearch((prev) =>
            patch.search
              ? { search: patch.search }
              : Object.fromEntries(
                  Object.entries(prev).filter(([k]) => !(k in patch)),
                ),
          )
        }
        onClear={() => setSearch({})}
        placeholder="Search title, project, community or author…"
      />
      <DataTable
        columns={columns}
        rows={query.data ?? []}
        loading={query.isLoading}
        error={query.isError ? "Couldn't load reports." : null}
        onRetry={() => query.refetch()}
        onRowClick={(row) => onOpen(row.id)}
        emptyState={
          <EmptyState
            icon={FileBarChart}
            title={
              search.search ? "No reports match this search" : "No reports yet"
            }
            description="A report pulls its figures from the approved records in its period — a weekly or monthly from the approved activity reports in its scope. Create one for the period you want to report on."
            action={
              emptyAction ? (
                <Button onClick={emptyAction}>New report</Button>
              ) : undefined
            }
          />
        }
      />
    </div>
  );
}
