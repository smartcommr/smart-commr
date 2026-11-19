import { useQuery } from "@tanstack/react-query";
import { CalendarCheck } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Spinner } from "@/components/ui/spinner";
import { queryKeys } from "@/lib/query-keys";

import { getCampaignDashboard, type PlanVsActual } from "./api";

const STATUS_LABELS: Record<string, string> = { achieved: "Achieved", partially_achieved: "Partially achieved", not_achieved: "Not achieved", not_reported: "Not reported", upcoming: "Upcoming" };

/** What the team recorded about the day (W-MOB13-060), with the reason when there is
 * one. Neutral tones: "not achieved" is not a sync state. */
function StatusCell({ row }: { row: PlanVsActual }) {
  const status = row.implementation_status || "";
  if (!status) return <span className="text-muted-foreground">—</span>;
  const variant = status === "achieved" ? "success" : status === "not_achieved" ? "destructive" : status === "partially_achieved" ? "warning" : "outline";
  return (
    <span className="flex flex-col gap-0.5">
      <Badge variant={variant}>{STATUS_LABELS[status] ?? status}</Badge>
      {row.outcome?.reason_code ? <span className="text-caption text-muted-foreground">{row.outcome.reason_code.replace(/_/g, " ")}</span> : null}
    </span>
  );
}

/** DIP day plan targets against approved tally actuals (W-REP-007). A planned day
 * with no approved tally shows as zero actuals — that gap is the manager's signal,
 * not a hole in the table. */
export function PlanVsActualTable({ projectId, limit }: { projectId: string; limit?: number }) {
  const query = useQuery({
    queryKey: queryKeys.dashboardCampaign(projectId),
    queryFn: async () => (await getCampaignDashboard(projectId)).data,
    enabled: !!projectId,
  });

  if (query.isLoading) return <Spinner />;
  if (query.isError) return <ErrorState onRetry={() => query.refetch()} />;
  const rows = query.data?.plan_vs_actual ?? [];
  if (rows.length === 0) {
    return (
      <EmptyState
        icon={CalendarCheck}
        title="No approved DIP days yet"
        description="Plan-vs-actual compares an approved DIP day's targets with the approved tallies captured against it."
      />
    );
  }

  const shown = limit ? rows.slice(0, limit) : rows;
  return (
    <div className="overflow-x-auto rounded-lg border border-border bg-card shadow-xs">
      <table className="w-full min-w-[760px] text-body">
        <thead className="border-b border-border bg-muted/40 text-left">
          <tr>
            <th className="px-4 py-3 text-eyebrow uppercase text-muted-foreground">Day</th>
            <th className="px-4 py-3 text-eyebrow uppercase text-muted-foreground">Settlement</th>
            <th className="px-4 py-3 text-eyebrow uppercase text-muted-foreground">Team</th>
            <th className="px-4 py-3 text-eyebrow uppercase text-muted-foreground">Status</th>
            <th className="px-4 py-3 text-right text-eyebrow uppercase text-muted-foreground">Households planned</th>
            <th className="px-4 py-3 text-right text-eyebrow uppercase text-muted-foreground">Visited</th>
            <th className="px-4 py-3 text-right text-eyebrow uppercase text-muted-foreground">Variance</th>
            <th className="px-4 py-3 text-right text-eyebrow uppercase text-muted-foreground">Vials given / used</th>
            <th className="px-4 py-3 text-right text-eyebrow uppercase text-muted-foreground">Immunized</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {shown.map((row: PlanVsActual) => (
            <tr key={row.dip_day ?? `${row.day_date}-${row.settlement}`}>
              <td className="px-4 py-3 text-foreground">{row.day_date ?? "—"}</td>
              <td className="px-4 py-3">{row.settlement || "—"}</td>
              <td className="px-4 py-3"><StatusCell row={row} /></td>
              <td className="px-4 py-3 text-right tabular-nums">{row.households_planned}</td>
              <td className="px-4 py-3 text-right tabular-nums">{row.households_visited}</td>
              <td className="px-4 py-3 text-right tabular-nums">
                {row.tally_count === 0 ? <Badge variant="outline">no tally</Badge> : <span className={row.households_variance < 0 ? "text-warning" : "text-success"}>{row.households_variance}</span>}
              </td>
              <td className="px-4 py-3 text-right tabular-nums">
                {row.vials_given} / {row.vials_used}
              </td>
              <td className="px-4 py-3 text-right tabular-nums">{row.children_immunized}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
