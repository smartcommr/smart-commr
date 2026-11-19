import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { SummaryCards } from "@/components/ui/summary-cards";
import { useAuth } from "@/features/auth/context";
import { queryKeys } from "@/lib/query-keys";
import { cn } from "@/lib/utils";

import { getMobilizationDashboard, getProvenance, getTimeseries, type Interval, type MobilizationDashboard, type TimeseriesPoint } from "./api";
import { ActivityChart, HBar, type BarRow } from "./ChartKit";
import { METRIC_LABEL, useChartTheme } from "./palette";

const QUADRANTS: { key: keyof MobilizationDashboard["stakeholders_by_quadrant"]; label: string; hint: string }[] = [
  { key: "q1_key_players", label: "Key players", hint: "High influence · High interest" },
  { key: "q2_keep_satisfied", label: "Keep satisfied", hint: "High influence · Low interest" },
  { key: "q3_keep_informed", label: "Keep informed", hint: "Low influence · High interest" },
  { key: "q4_monitor", label: "Monitor", hint: "Low influence · Low interest" },
];

const PLAN_LABELS: Record<string, string> = {
  action: "Action",
  resource_mobilization: "Resource mobilization",
  advocacy: "Advocacy",
  deployment: "Deployment",
  comms: "Communications",
  transition: "Transition",
  sustainability: "Sustainability",
};

type Preset = "all" | "30" | "90" | "365" | "ytd";
const PRESETS: { value: Preset; label: string }[] = [
  { value: "all", label: "All time" },
  { value: "30", label: "Last 30 days" },
  { value: "90", label: "Last 90 days" },
  { value: "365", label: "Last 12 months" },
  { value: "ytd", label: "Year to date" },
];

function isoDaysAgo(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() - days);
  return d.toISOString().slice(0, 10);
}

function resolveRange(preset: Preset, customFrom: string, customTo: string): { dateFrom?: string; dateTo?: string } {
  const today = new Date().toISOString().slice(0, 10);
  if (customFrom || customTo) return { dateFrom: customFrom || undefined, dateTo: customTo || undefined };
  switch (preset) {
    case "30":
      return { dateFrom: isoDaysAgo(30), dateTo: today };
    case "90":
      return { dateFrom: isoDaysAgo(90), dateTo: today };
    case "365":
      return { dateFrom: isoDaysAgo(365), dateTo: today };
    case "ytd":
      return { dateFrom: `${new Date().getFullYear()}-01-01`, dateTo: today };
    default:
      return {};
  }
}

export function DashboardWidgets({ projectId }: { projectId: string }) {
  const { hasPermission } = useAuth();
  const theme = useChartTheme();
  const canToggle = hasPermission("review_submissions");

  const [preset, setPreset] = useState<Preset>("all");
  const [customFrom, setCustomFrom] = useState("");
  const [customTo, setCustomTo] = useState("");
  const [interval, setInterval] = useState<Interval>("month");
  const [operational, setOperational] = useState(false);
  const [cumulative, setCumulative] = useState(false);
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [active, setActive] = useState<{ label: string; widget: string } | null>(null);

  const range = resolveRange(preset, customFrom, customTo);
  const query = useMemo(() => ({ operational: operational && canToggle, dateFrom: range.dateFrom, dateTo: range.dateTo }), [operational, canToggle, range.dateFrom, range.dateTo]);
  const queryTag = JSON.stringify(query);

  const dash = useQuery({
    queryKey: queryKeys.dashboardMobilization(projectId, queryTag),
    queryFn: async () => (await getMobilizationDashboard(projectId, query)).data,
    placeholderData: keepPreviousData,
  });
  const ts = useQuery({
    queryKey: queryKeys.dashboardTimeseries(projectId, JSON.stringify({ interval, ...query })),
    queryFn: async () => (await getTimeseries(projectId, interval, query)).data,
    placeholderData: keepPreviousData,
  });

  const data = dash.data;
  const showDraft = Boolean(data?.meta.operational);

  if (dash.isError) return <ErrorState title="Couldn't load the dashboard" onRetry={() => dash.refetch()} />;

  // KPI totals
  const stakeholderTotal = data ? Object.values(data.stakeholders_by_quadrant).reduce((a, b) => a + b, 0) : 0;
  const plansFinalTotal = data ? Object.values(data.plans_by_status).reduce((a, p) => a + p.final, 0) : 0;

  // Activity series (respect legend toggles) + optional cumulative transform
  const activeSeries = (ts.data?.series ?? []).filter((m) => !hidden.has(m));
  const activityPoints: TimeseriesPoint[] = (() => {
    const pts = ts.data?.points ?? [];
    if (!cumulative) return pts;
    const running: Record<string, number> = {};
    return pts.map((p) => {
      const next: Record<string, number | string> = { ...p };
      (ts.data?.series ?? []).forEach((m) => {
        running[m] = (running[m] ?? 0) + (p[m] ?? 0);
        next[m] = running[m];
      });
      return next as unknown as TimeseriesPoint;
    });
  })();

  const coverageRows: BarRow[] = data
    ? [
        { key: "mapped", label: "Mapped", value: data.communities.mapped, color: theme.sequential[0], widget: "communities.mapped" },
        { key: "assessed", label: "Assessed", value: data.communities.assessed, color: theme.sequential[1], widget: "communities.assessed" },
        { key: "prioritized", label: "Prioritized", value: data.communities.prioritized, color: theme.sequential[2], widget: "communities.prioritized" },
      ]
    : [];

  const planRows: BarRow[] = data
    ? Object.entries(data.plans_by_status).map(([kind, counts]) => ({
        key: kind,
        label: PLAN_LABELS[kind] ?? kind,
        value: counts.final,
        color: theme.metricColor("plans_final"),
        widget: `plans.${kind}.final`,
      }))
    : [];

  const resourceRows: BarRow[] = data
    ? [
        { key: "functional", label: "Functional", value: data.resources.functional, color: theme.status.good, widget: "resources.functional" },
        { key: "non_functional", label: "Non-functional", value: data.resources.non_functional, color: theme.status.critical, widget: "resources.non_functional" },
      ]
    : [];

  const dipRows: BarRow[] = data
    ? [
        { key: "approved", label: "Approved", value: data.dip_by_status.approved, color: theme.status.good, widget: "dip.approved" },
        ...(showDraft
          ? [
              { key: "submitted", label: "Submitted", value: data.dip_by_status.submitted ?? 0, color: theme.status.warning, widget: "dip.submitted" },
              { key: "draft", label: "Draft", value: data.dip_by_status.draft ?? 0, color: theme.status.serious, widget: "dip.draft" },
            ]
          : []),
      ]
    : [];

  const fetching = dash.isFetching || ts.isFetching;

  return (
    <div className="space-y-6">
      {/* Filter row — one row above the charts; scopes everything below (dataviz interaction.md) */}
      <div className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-card p-3 shadow-xs">
        <div className="flex flex-wrap gap-1">
          {PRESETS.map((p) => (
            <Chip
              key={p.value}
              active={preset === p.value && !customFrom && !customTo}
              onClick={() => {
                setPreset(p.value);
                setCustomFrom("");
                setCustomTo("");
              }}
            >
              {p.label}
            </Chip>
          ))}
        </div>
        <span className="mx-1 hidden h-5 w-px bg-border sm:block" aria-hidden />
        <label className="flex items-center gap-1.5 text-caption text-muted-foreground">
          From
          <input type="date" value={customFrom} onChange={(e) => setCustomFrom(e.target.value)} className="rounded-md border border-border bg-background px-2 py-1 text-small text-foreground" />
        </label>
        <label className="flex items-center gap-1.5 text-caption text-muted-foreground">
          To
          <input type="date" value={customTo} onChange={(e) => setCustomTo(e.target.value)} className="rounded-md border border-border bg-background px-2 py-1 text-small text-foreground" />
        </label>
        <span className="mx-1 hidden h-5 w-px bg-border sm:block" aria-hidden />
        <div className="flex gap-1">
          {(["day", "week", "month"] as Interval[]).map((i) => (
            <Chip key={i} active={interval === i} onClick={() => setInterval(i)}>
              {i[0].toUpperCase() + i.slice(1)}
            </Chip>
          ))}
        </div>
        <div className="ml-auto flex items-center gap-3">
          {canToggle ? (
            <label className="flex cursor-pointer items-center gap-1.5 text-small text-foreground">
              <input type="checkbox" className="h-4 w-4 rounded border-border" checked={operational} onChange={(e) => setOperational(e.target.checked)} />
              Operational
            </label>
          ) : null}
          {data?.meta.operational ? <Badge variant="warning">Includes unreviewed</Badge> : <Badge variant="success">Approved only</Badge>}
        </div>
      </div>

      <div className={cn("space-y-6 transition-opacity", fetching && "opacity-60")}>
        <SummaryCards
          loading={dash.isLoading}
          stats={[
            { label: "Communities mapped", value: data?.communities.mapped ?? 0, highlight: true },
            { label: "Assessed", value: data?.communities.assessed ?? 0 },
            { label: "Prioritized", value: data?.communities.prioritized ?? 0 },
            { label: "Stakeholders", value: stakeholderTotal },
            { label: "Plans finalized", value: plansFinalTotal },
            { label: "DIP approved", value: data?.dip_by_status.approved ?? 0 },
            { label: "Screenings", value: data?.screening_total ?? 0 },
          ]}
        />

        {/* Activity over time — the date-driven centrepiece */}
        <Card>
          <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
            <CardTitle>Activity over time</CardTitle>
            <label className="flex cursor-pointer items-center gap-1.5 text-small text-muted-foreground">
              <input type="checkbox" className="h-4 w-4 rounded border-border" checked={cumulative} onChange={(e) => setCumulative(e.target.checked)} />
              Cumulative
            </label>
          </CardHeader>
          <CardContent className="pt-0">
            {/* Legend = identity channel, always present; click to toggle a series */}
            <div className="mb-3 flex flex-wrap gap-x-4 gap-y-1.5">
              {(ts.data?.series ?? []).map((m) => {
                const off = hidden.has(m);
                return (
                  <button
                    key={m}
                    type="button"
                    onClick={() =>
                      setHidden((prev) => {
                        const next = new Set(prev);
                        next.has(m) ? next.delete(m) : next.add(m);
                        return next;
                      })
                    }
                    className={cn("flex items-center gap-1.5 text-small transition-opacity", off ? "opacity-40" : "text-foreground")}
                  >
                    <span className="h-0.5 w-4 rounded-full" style={{ backgroundColor: theme.metricColor(m) }} aria-hidden />
                    {METRIC_LABEL[m] ?? m}
                  </button>
                );
              })}
            </div>
            {ts.isLoading ? (
              <div className="h-[300px] animate-pulse rounded bg-muted" />
            ) : (ts.data?.points.length ?? 0) === 0 ? (
              <p className="py-16 text-center text-small text-muted-foreground">No activity in this window.</p>
            ) : (
              <ActivityChart points={activityPoints as unknown as Record<string, number | string>[]} series={activeSeries} interval={ts.data?.interval ?? interval} theme={theme} labelFor={(m) => METRIC_LABEL[m] ?? m} />
            )}
          </CardContent>
        </Card>

        <div className="grid gap-6 lg:grid-cols-2">
          <ChartCard title="Coverage funnel" hint="Communities progressing through the pipeline">
            <HBar rows={coverageRows} theme={theme} onSelect={(w) => openWidget(coverageRows, w, setActive)} activeWidget={active?.widget} unit="communities" />
          </ChartCard>

          <Card>
            <CardHeader>
              <CardTitle>Stakeholders by quadrant</CardTitle>
            </CardHeader>
            <CardContent className="pt-0">
              <div className="grid grid-cols-2 gap-3">
                {QUADRANTS.map((q, i) => {
                  const widget = `stakeholders.${q.key}`;
                  return (
                    <button
                      key={q.key}
                      type="button"
                      onClick={() => setActive({ label: q.label, widget })}
                      className={cn(
                        "rounded-lg border p-3 text-left transition-colors hover:bg-accent/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                        active?.widget === widget ? "border-interactive" : "border-border",
                      )}
                    >
                      <div className="flex items-center gap-1.5">
                        <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: theme.categorical[i] }} aria-hidden />
                        <span className="text-small font-medium text-foreground">{q.label}</span>
                      </div>
                      <div className="mt-1 text-display tabular-nums text-foreground">{data?.stakeholders_by_quadrant[q.key] ?? 0}</div>
                      <div className="text-caption text-muted-foreground">{q.hint}</div>
                    </button>
                  );
                })}
              </div>
            </CardContent>
          </Card>

          <ChartCard title="Plans finalized" hint="Approved plans across the six families">
            <HBar rows={planRows} theme={theme} onSelect={(w) => openWidget(planRows, w, setActive)} activeWidget={active?.widget} unit="plans" />
          </ChartCard>

          <div className="space-y-6">
            <ChartCard title="Community resources" hint="Functional vs non-functional">
              <HBar rows={resourceRows} theme={theme} onSelect={(w) => openWidget(resourceRows, w, setActive)} activeWidget={active?.widget} unit="resources" />
            </ChartCard>
            <ChartCard title="DIP micro-plans" hint={showDraft ? "By status" : "Approved schedules"}>
              <HBar rows={dipRows} theme={theme} onSelect={(w) => openWidget(dipRows, w, setActive)} activeWidget={active?.widget} unit="plans" />
            </ChartCard>
          </div>
        </div>
      </div>

      {active ? <ProvenancePanel projectId={projectId} label={active.label} widget={active.widget} dateFrom={range.dateFrom} dateTo={range.dateTo} onClose={() => setActive(null)} /> : null}
    </div>
  );
}

function openWidget(rows: BarRow[], widget: string, setActive: (v: { label: string; widget: string } | null) => void) {
  const row = rows.find((r) => r.widget === widget);
  if (row) setActive({ label: row.label, widget });
}

function Chip({ active, onClick, children }: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "rounded-full px-2.5 py-1 text-caption font-medium transition-colors",
        active ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-accent",
      )}
    >
      {children}
    </button>
  );
}

function ChartCard({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        {hint ? <p className="text-caption text-muted-foreground">{hint}</p> : null}
      </CardHeader>
      <CardContent className="pt-0">{children}</CardContent>
    </Card>
  );
}

function ProvenancePanel({
  projectId,
  label,
  widget,
  dateFrom,
  dateTo,
  onClose,
}: {
  projectId: string;
  label: string;
  widget: string;
  dateFrom?: string;
  dateTo?: string;
  onClose: () => void;
}) {
  const query = useQuery({
    queryKey: queryKeys.dashboardProvenance(projectId, widget, JSON.stringify({ dateFrom, dateTo })),
    queryFn: async () => (await getProvenance(projectId, widget, { dateFrom, dateTo })).data,
  });
  const data = query.data;

  return (
    <Card className="border-interactive/40">
      <CardHeader className="flex-row items-center justify-between">
        <CardTitle className="text-body">
          Provenance — {label} {data ? <span className="text-muted-foreground">({data.count} records)</span> : null}
        </CardTitle>
        <button type="button" onClick={onClose} className="text-small text-muted-foreground hover:text-foreground">
          Close
        </button>
      </CardHeader>
      <CardContent className="space-y-3 pt-0">
        {query.isLoading ? (
          <p className="text-small text-muted-foreground">Loading contributing records…</p>
        ) : !data ? (
          <p className="text-small text-muted-foreground">Couldn't load provenance.</p>
        ) : (
          <>
            <p className="text-small text-muted-foreground">
              Computed from <span className="font-medium text-foreground">{data.count}</span> approved{" "}
              <code className="rounded bg-muted px-1 py-0.5 text-caption">{data.entity_type}</code> record(s).
            </p>
            {data.record_ids.length ? (
              <ul className="max-h-40 space-y-0.5 overflow-y-auto rounded-md border border-border bg-muted/30 p-2 text-caption tabular-nums text-muted-foreground">
                {data.record_ids.slice(0, 50).map((id) => (
                  <li key={id}>{id}</li>
                ))}
                {data.record_ids.length > 50 ? <li className="text-muted-foreground/70">…and {data.record_ids.length - 50} more</li> : null}
              </ul>
            ) : null}
            <Link to={`/settings/audit?entity_type=${encodeURIComponent(data.entity_type)}`} className="inline-flex items-center gap-1.5 text-small text-interactive hover:underline">
              <ExternalLink className="h-3.5 w-3.5" /> Trace in Audit Explorer
            </Link>
          </>
        )}
      </CardContent>
    </Card>
  );
}

export type { MobilizationDashboard };
