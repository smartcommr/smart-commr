import { useQuery } from "@tanstack/react-query";
import { ClipboardList } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { DataTable, type Column } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { SummaryCards } from "@/components/ui/summary-cards";
import { queryKeys } from "@/lib/query-keys";

import { getTallyReport, SITE_TYPE_LABELS, TALLY_SIGNOFF_ROLES, type RevisitByKind, type TallyReport, type TallyReportRow } from "./api";
import { TallyReportFilterBar } from "./TallyReportFilterBar";
import { useTallyReportFilters } from "./useTallyReportFilters";

const pct = (rate: number | null | undefined) => (rate === null || rate === undefined ? "—" : `${Math.round(rate * 1000) / 10}%`);

/**
 * The tally report (W-REP-007.1): the paper OPV tally sheet's summary blocks over
 * every approved tally the filters select — a state, an LGA, a ward, a team, one
 * field user, a date range — then one row per tally. Approved-only by construction
 * (a tally row *is* an approval, §7.5); the Excel in the filter bar is the same
 * report in eHA's own sheet geometry.
 */
export function TallyReportPanel({ projectId, onOpenTally }: { projectId: string; onOpenTally: (tallyId: string) => void }) {
  const { filters, set, clear, active } = useTallyReportFilters({ project: projectId });
  const query = useQuery({
    queryKey: queryKeys.tallyReport(JSON.stringify(filters)),
    queryFn: async () => (await getTallyReport(filters)).data ?? null,
  });
  const report = query.data;

  return (
    <div className="space-y-5">
      <TallyReportFilterBar filters={filters} active={active} onChange={set} onClear={clear} />
      {report ? <ScopeLine report={report} /> : null}
      <Summary report={report ?? null} loading={query.isLoading} />
      {report ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <MarksCard report={report} />
          <VaccineCard report={report} />
        </div>
      ) : null}
      {report ? <RevisitStrategyCard kinds={report.summary.revisit_by_kind} headline={report.summary.revisit} /> : null}
      {report ? <SurveillanceLine report={report} /> : null}
      <TalliesTable rows={report?.tallies ?? []} loading={query.isLoading} error={query.isError} onRetry={() => query.refetch()} onOpen={onOpenTally} />
    </div>
  );
}

function ScopeLine({ report }: { report: TallyReport }) {
  const s = report.scope;
  const when = s.date_from && s.date_to ? (s.date_from === s.date_to ? s.date_from : `${s.date_from} → ${s.date_to}`) : "no dates";
  const list = (items: string[], noun: string) => (items.length === 0 ? `all ${noun}` : items.length <= 3 ? items.join(", ") : `${items.length} ${noun}`);
  return (
    <p className="text-small text-muted-foreground" data-testid="tally-report-scope">
      <span className="font-medium text-foreground">{s.tally_count}</span> approved {s.tally_count === 1 ? "tally" : "tallies"} · {list(s.states, "states")} · {list(s.lgas, "LGAs")} · {list(s.wards, "wards")} ·{" "}
      {list(s.teams, "teams")} · {list(s.workers, "field users")} · {when}
    </p>
  );
}

function Summary({ report, loading }: { report: TallyReport | null; loading: boolean }) {
  const t = report?.summary;
  return (
    <div className="space-y-3">
      <SummaryCards
        loading={loading && !report}
        stats={[
          { label: "Households visited", value: t?.households_visited ?? 0 },
          { label: "Children under 5", value: t?.children_u5 ?? 0 },
          { label: "Children immunized", value: t?.children_immunized ?? 0, highlight: true },
          { label: "Coverage", value: pct(t?.coverage_rate) },
        ]}
      />
      <SummaryCards
        loading={loading && !report}
        stats={[
          { label: "Immunized out of house (marks)", value: t?.out_of_house_total ?? 0 },
          { label: "ZDI 0–11 / 12–59 months", value: `${t?.zero_dose_0_11 ?? 0} / ${t?.zero_dose_12_59 ?? 0}` },
          { label: "Children absent", value: t?.children_absent ?? 0 },
          { label: "Non-compliant children", value: t?.children_noncompliant ?? 0 },
        ]}
      />
    </div>
  );
}

function MarksCard({ report }: { report: TallyReport }) {
  const rows = report.summary.marks_by_site;
  return (
    <Card>
      <CardContent className="space-y-2 pt-4">
        <h3 className="text-h3 text-foreground">Marks — immunized outside the home</h3>
        {rows.length === 0 ? (
          <p className="text-small text-muted-foreground">No out-of-house sites tallied.</p>
        ) : (
          <table className="w-full text-small">
            <thead className="text-left text-eyebrow uppercase text-muted-foreground">
              <tr>
                <th className="py-1.5 pr-3">Site</th>
                <th className="py-1.5 text-right">Children immunized</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rows.map((r) => (
                <tr key={r.site_type}>
                  <td className="py-1.5 pr-3 text-foreground">{SITE_TYPE_LABELS[r.site_type] ?? r.label}</td>
                  <td className="py-1.5 text-right tabular-nums">{r.children_immunized}</td>
                </tr>
              ))}
              <tr>
                <td className="py-1.5 pr-3 font-medium text-foreground">Total · {report.summary.sites_visited} sites</td>
                <td className="py-1.5 text-right font-medium tabular-nums">{report.summary.out_of_house_total}</td>
              </tr>
            </tbody>
          </table>
        )}
      </CardContent>
    </Card>
  );
}

function VaccineCard({ report }: { report: TallyReport }) {
  return (
    <Card>
      <CardContent className="space-y-2 pt-4">
        <h3 className="text-h3 text-foreground">Vaccine accountability</h3>
        <table className="w-full text-small">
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
            {report.summary.vaccine_accountability.map((v) => (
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
      </CardContent>
    </Card>
  );
}

/** The paper's *Revisit Strategy* block: child-absent and non-compliance households
 * and children — identified, revisited and resolved, pending. */
function RevisitStrategyCard({ kinds, headline }: { kinds: RevisitByKind; headline: { identified: number; revisited_resolved: number; pending: number } }) {
  const rows: { label: string; kind: keyof RevisitByKind }[] = [
    { label: "Child absent", kind: "child_absent" },
    { label: "Non-compliance", kind: "noncompliance" },
  ];
  return (
    <Card>
      <CardContent className="space-y-2 pt-4">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-h3 text-foreground">Revisit strategy</h3>
          <Badge variant="outline">{headline.identified} households identified</Badge>
          <Badge variant="success">{headline.revisited_resolved} resolved</Badge>
          {headline.pending ? <Badge variant="warning">{headline.pending} pending</Badge> : null}
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[520px] text-small">
            <thead className="text-left text-eyebrow uppercase text-muted-foreground">
              <tr>
                <th className="py-1.5 pr-3" />
                <th className="py-1.5 pr-3 text-right">Households identified</th>
                <th className="py-1.5 pr-3 text-right">Children</th>
                <th className="py-1.5 pr-3 text-right">Revisited & resolved</th>
                <th className="py-1.5 pr-3 text-right">Children resolved</th>
                <th className="py-1.5 text-right">Pending</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rows.map(({ label, kind }) => {
                const k = kinds[kind];
                return (
                  <tr key={kind}>
                    <td className="py-1.5 pr-3 font-medium text-foreground">{label}</td>
                    <td className="py-1.5 pr-3 text-right tabular-nums">{k.households}</td>
                    <td className="py-1.5 pr-3 text-right tabular-nums">{k.children}</td>
                    <td className="py-1.5 pr-3 text-right tabular-nums">{k.resolved_households}</td>
                    <td className="py-1.5 pr-3 text-right tabular-nums">{k.resolved_children}</td>
                    <td className="py-1.5 text-right tabular-nums">{k.pending_households}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </CardContent>
    </Card>
  );
}

function SurveillanceLine({ report }: { report: TallyReport }) {
  const s = report.summary;
  const signed = Object.entries(s.sign_offs_by_role).map(([role, n]) => `${TALLY_SIGNOFF_ROLES.find((r) => r.value === role)?.label ?? role} ${n}`);
  return (
    <div className="flex flex-wrap items-center gap-2 text-small">
      <span className="text-muted-foreground">AFP cases seen</span>
      <Badge variant={s.afp_cases_seen ? "warning" : "outline"}>{s.afp_cases_seen}</Badge>
      <span className="ml-2 text-muted-foreground">Guinea worm reported on</span>
      <Badge variant={s.guinea_worm_reports ? "warning" : "outline"}>{s.guinea_worm_reports} tallies</Badge>
      <span className="ml-2 text-muted-foreground">Supervisor visits</span>
      <Badge variant="outline">{s.supervisor_visits}</Badge>
      <span className="ml-2 text-muted-foreground">Sign-offs</span>
      <Badge variant="outline">{signed.length ? signed.join(" · ") : "none"}</Badge>
    </div>
  );
}

function TalliesTable({ rows, loading, error, onRetry, onOpen }: { rows: TallyReportRow[]; loading: boolean; error: boolean; onRetry: () => void; onOpen: (id: string) => void }) {
  // Twelve columns in a project-hub width: without this every header broke mid-word
  // ("UNDER / 5", "ZERO- / DOSE") and the dates split across two lines. The table
  // keeps its natural width and `DataTable` already scrolls it horizontally.
  const num = "whitespace-nowrap text-right";
  const columns: Column<TallyReportRow>[] = [
    { key: "date", header: "Date", className: "whitespace-nowrap", render: (r) => r.implementation_date ?? "—" },
    { key: "where", header: "Settlement", className: "whitespace-nowrap", render: (r) => `${r.settlement || "—"}${r.ward ? ` · ${r.ward}` : ""}` },
    { key: "team", header: "Team", className: "whitespace-nowrap", render: (r) => r.team_code || "—" },
    { key: "worker", header: "Field user", className: "whitespace-nowrap", render: (r) => r.field_user?.name || "—" },
    { key: "households", header: "Households", className: num, render: (r) => <span className="tabular-nums">{r.households_visited}</span> },
    { key: "u5", header: "Under 5", className: num, render: (r) => <span className="tabular-nums">{r.children_u5}</span> },
    { key: "immunized", header: "Immunized", className: num, render: (r) => <span className="tabular-nums">{r.children_immunized}</span> },
    { key: "coverage", header: "Coverage", className: num, render: (r) => <span className="tabular-nums">{pct(r.coverage_rate)}</span> },
    { key: "marks", header: "Marks", className: num, render: (r) => <span className="tabular-nums">{r.out_of_house_total}</span> },
    { key: "zd", header: "ZDI", className: num, render: (r) => <span className="tabular-nums">{r.zero_dose_total}</span> },
    { key: "missed", header: "Absent / NC", className: num, render: (r) => <span className="tabular-nums">{r.children_absent} / {r.children_noncompliant}</span> },
    { key: "pending", header: "Revisits pending", className: num, render: (r) => (r.revisit.pending ? <Badge variant="warning">{r.revisit.pending}</Badge> : <span className="tabular-nums">0</span>) },
  ];
  return (
    <DataTable
      columns={columns}
      rows={rows}
      loading={loading}
      error={error ? "Couldn't load the tally report." : null}
      onRetry={onRetry}
      onRowClick={(row) => onOpen(row.id)}
      emptyState={<EmptyState icon={ClipboardList} title="No approved tallies match" description="Widen the filters, or wait for a reviewer to approve the day's tally. Only approved tallies are reported." />}
    />
  );
}
