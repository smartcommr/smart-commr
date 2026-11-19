import { useQuery } from "@tanstack/react-query";

import { Card, CardContent } from "@/components/ui/card";
import { SummaryCards } from "@/components/ui/summary-cards";
import { getCampaignDashboard } from "@/features/campaign/api";
import { queryKeys } from "@/lib/query-keys";

import { HBar, type BarRow } from "./ChartKit";
import { useChartTheme } from "./palette";

const pct = (rate: number | null | undefined) => (rate === null || rate === undefined ? "—" : `${Math.round(rate * 1000) / 10}%`);

/**
 * Campaign-execution widgets (W-REP-007) — approved REP-07 tally aggregates and
 * REP-06 revisit resolution. Counts only, so donor-safe like the other dashboard
 * sections. Immunized-by-settlement and -by-team use the shared HBar; the vials
 * accountability table stays a table because its four columns are the point.
 */
export function CampaignWidgets({ projectId }: { projectId: string }) {
  const theme = useChartTheme();
  const query = useQuery({
    queryKey: queryKeys.dashboardCampaign(projectId),
    queryFn: async () => (await getCampaignDashboard(projectId)).data,
    enabled: !!projectId,
  });
  const d = query.data;

  // Colour follows the entity, never its rank: settlements and teams each take one
  // fixed categorical slot rather than a per-row hue that would repaint on reorder.
  const bars = (rows: { label: string; value: number }[], slot: number): BarRow[] =>
    rows.map((r) => ({ key: r.label, label: r.label, value: r.value, color: theme.categorical[slot] }));

  const bySettlement = bars((d?.by_settlement ?? []).map((s) => ({ label: s.settlement, value: s.children_immunized })), 0);
  const byTeam = bars((d?.by_team ?? []).map((t) => ({ label: t.team_code, value: t.children_immunized })), 1);

  return (
    <section className="space-y-3">
      <h2 className="text-h2 text-foreground">Campaign execution</h2>
      <SummaryCards
        loading={query.isLoading}
        stats={[
          { label: "Days achieved", value: `${d?.days?.achieved ?? 0} / ${d?.days?.planned ?? 0}`, highlight: true },
          { label: "Days not reported", value: d?.days?.not_reported ?? 0 },
          { label: "Approved tallies", value: d?.tally_count ?? 0 },
          { label: "Households visited", value: d?.totals.households_visited ?? 0 },
          { label: "Children immunized", value: d?.totals.children_immunized ?? 0, highlight: true },
          { label: "Coverage", value: pct(d?.totals.coverage_rate) },
          { label: "Zero-dose immunized", value: d?.zero_dose.total ?? 0 },
          { label: "Out-of-house immunized", value: d?.totals.out_of_house_total ?? 0 },
          { label: "Revisits pending", value: d?.revisit.pending ?? 0 },
          { label: "AFP cases seen", value: d?.surveillance.afp_cases_seen ?? 0 },
        ]}
      />

      {d && d.tally_count > 0 ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card>
            <CardContent className="space-y-2 pt-4">
              <h3 className="text-h3 text-foreground">Children immunized by settlement</h3>
              <HBar rows={bySettlement} theme={theme} unit="children" />
            </CardContent>
          </Card>
          <Card>
            <CardContent className="space-y-2 pt-4">
              <h3 className="text-h3 text-foreground">Children immunized by team</h3>
              <HBar rows={byTeam} theme={theme} unit="children" />
            </CardContent>
          </Card>
          <Card>
            <CardContent className="space-y-2 pt-4">
              <h3 className="text-h3 text-foreground">Vaccine accountability</h3>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[360px] text-small">
                  <thead className="text-left text-eyebrow uppercase text-muted-foreground">
                    <tr>
                      <th className="py-1.5 pr-3">Vaccine</th>
                      <th className="py-1.5 pr-3 text-right">Received</th>
                      <th className="py-1.5 pr-3 text-right">Used</th>
                      <th className="py-1.5 pr-3 text-right">Returned</th>
                      <th className="py-1.5 text-right">Balance</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {d.vaccine_accountability.map((v) => (
                      <tr key={v.vaccine}>
                        <td className="py-1.5 pr-3 font-medium text-foreground">{v.label}</td>
                        <td className="py-1.5 pr-3 text-right tabular-nums">{v.vials_received}</td>
                        <td className="py-1.5 pr-3 text-right tabular-nums">{v.vials_used}</td>
                        <td className="py-1.5 pr-3 text-right tabular-nums">{v.vials_returned}</td>
                        <td className="py-1.5 text-right tabular-nums">{v.balance}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </CardContent>
          </Card>
          <Card>
            <CardContent className="space-y-2 pt-4">
              <h3 className="text-h3 text-foreground">Non-compliance & revisits</h3>
              <dl className="space-y-1 text-small">
                {[
                  ["Households identified", d.revisit.identified],
                  ["Revisited & resolved", d.revisit.revisited_resolved],
                  ["Still pending", d.revisit.pending],
                  ["Children absent", d.noncompliance.children_absent],
                  ["Children non-compliant", d.noncompliance.children_noncompliant],
                  ["Immunized on revisit", d.noncompliance.children_immunized_on_revisit],
                ].map(([label, value]) => (
                  <div key={String(label)} className="flex items-baseline justify-between gap-3">
                    <dt className="text-muted-foreground">{label}</dt>
                    <dd className="tabular-nums text-foreground">{value}</dd>
                  </div>
                ))}
              </dl>
            </CardContent>
          </Card>
        </div>
      ) : null}
    </section>
  );
}
