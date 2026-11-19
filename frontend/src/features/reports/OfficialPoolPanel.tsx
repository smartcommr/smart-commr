import { useQuery } from "@tanstack/react-query";
import { Download, FileCheck2 } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DataTable, type Column } from "@/components/ui/data-table";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { EmptyState } from "@/components/ui/empty-state";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { SummaryChips } from "@/components/ui/summary-chips";
import { queryKeys } from "@/lib/query-keys";

import { exportOfficialPool, getReportChips, listOfficialPool, STATE_VARIANT, type PoolFilters, type ReportSummary, type TemplateCard } from "./api";
import { useExportJob } from "./useExportJob";

/**
 * The official pool (ADD-REP §1.1): approved reports across every template, with
 * the chips that say how much of the pipeline is still unsigned. Approved-only by
 * default — the pool is exactly the set of reports that may leave the platform, and
 * its export stays approved-only whatever is filtered here.
 */
export function OfficialPoolPanel({ templates, projectFilter }: { templates: TemplateCard[]; projectFilter: string }) {
  const navigate = useNavigate();
  const [filters, setFilters] = useState<PoolFilters>({ state: "approved" });

  const applied: PoolFilters = { ...filters, ...(projectFilter ? { project: projectFilter } : {}) };
  const pool = useQuery({
    queryKey: queryKeys.reportPool(JSON.stringify(applied)),
    queryFn: async () => (await listOfficialPool(applied)).data,
  });
  const chips = useQuery({
    queryKey: queryKeys.reportChips(projectFilter),
    queryFn: async () => (await getReportChips(projectFilter || undefined)).data,
  });

  const columns: Column<ReportSummary>[] = [
    {
      key: "template",
      header: "Report",
      render: (report) => (
        <div>
          <div className="font-medium text-foreground">{report.title || report.template_label}</div>
          {/* Only when the author gave it a title — otherwise the name IS the template. */}
          {report.title ? <div className="text-caption text-muted-foreground">{report.template_label}</div> : null}
        </div>
      ),
    },
    { key: "project", header: "Project", render: (report) => report.project_name || "—" },
    { key: "period", header: "Period", render: (report) => `${report.period_start} → ${report.period_end}` },
    { key: "state", header: "State", render: (report) => <Badge variant={STATE_VARIANT[report.state]}>{report.state_label}</Badge> },
    {
      key: "approved_by",
      header: "Signed off",
      render: (report) => report.approvals.map((a) => a.user_name).filter(Boolean).join(", ") || "—",
    },
    { key: "facts", header: "Facts", className: "text-right", render: (report) => <span className="tabular-nums text-muted-foreground">v{report.facts_version}</span> },
  ];

  // Same-origin download through the API — never the presigned media URL.
  const exporter = useExportJob({ fallbackName: (job) => `official-pool.${job.format}` });
  const startExport = (format: "csv" | "xlsx") => exporter.run(() => exportOfficialPool(format, applied));

  return (
    <div className="space-y-4">
      {chips.data ? (
        <SummaryChips
          chips={[
            { label: "Approved", value: chips.data.by_state.approved, variant: "success" },
            { label: "In review", value: chips.data.by_state.in_review, variant: chips.data.by_state.in_review ? "warning" : "outline" },
            { label: "Drafting", value: chips.data.by_state.drafting },
            ...chips.data.by_template.filter((row) => row.total).map((row) => ({ label: row.label, value: row.total })),
          ]}
        />
      ) : null}

      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex flex-wrap items-end gap-3">
          <div className="w-52">
            <Field label="Template" htmlFor="pool-template">
              <Select value={filters.template || "all"} onValueChange={(v) => setFilters((f) => ({ ...f, template: v === "all" ? undefined : v }))}>
                <SelectTrigger id="pool-template">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All templates</SelectItem>
                  {templates.map((card) => (
                    <SelectItem key={card.template} value={card.template}>
                      {card.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
          </div>
          <div className="w-44">
            <Field label="State" htmlFor="pool-state">
              <Select value={filters.state ?? "approved"} onValueChange={(v) => setFilters((f) => ({ ...f, state: v }))}>
                <SelectTrigger id="pool-state">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="approved">Approved</SelectItem>
                  <SelectItem value="in_review">In review</SelectItem>
                  <SelectItem value="drafting">Drafting</SelectItem>
                  <SelectItem value="all">Any state</SelectItem>
                </SelectContent>
              </Select>
            </Field>
          </div>
          <div className="w-40">
            <Field label="Period from" htmlFor="pool-from">
              <Input id="pool-from" type="date" value={filters.period_from ?? ""} onChange={(e) => setFilters((f) => ({ ...f, period_from: e.target.value || undefined }))} />
            </Field>
          </div>
          <div className="w-40">
            <Field label="Period to" htmlFor="pool-to">
              <Input id="pool-to" type="date" value={filters.period_to ?? ""} onChange={(e) => setFilters((f) => ({ ...f, period_to: e.target.value || undefined }))} />
            </Field>
          </div>
        </div>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="secondary" size="sm" disabled={exporter.busy}>
              <Download className="mr-1.5 h-4 w-4" /> {exporter.busy ? "Exporting…" : "Export"}
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem onClick={() => void startExport("xlsx")}>Excel (.xlsx)</DropdownMenuItem>
            <DropdownMenuItem onClick={() => void startExport("csv")}>CSV</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      <p className="text-caption text-muted-foreground">
        The export always carries approved reports only, whatever is filtered above — an export leaves the platform, and only reviewed figures may do that.
      </p>

      <DataTable
        columns={columns}
        rows={pool.data?.reports ?? []}
        loading={pool.isLoading}
        error={pool.isError ? "Couldn't load the official pool." : null}
        onRetry={() => pool.refetch()}
        onRowClick={(report) => navigate(`/reports/${report.template}/${report.id}`)}
        emptyState={
          <EmptyState
            icon={FileCheck2}
            title="Nothing in the pool yet"
            description="A report joins the official pool when every sign-off gate it declares has been recorded."
          />
        }
      />
    </div>
  );
}
