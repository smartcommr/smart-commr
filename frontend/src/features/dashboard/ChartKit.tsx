import { Bar, BarChart, CartesianGrid, Cell, LabelList, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import type { ChartTheme } from "./palette";

// --- period formatting ---------------------------------------------------- //
export function formatPeriod(period: string, interval: string): string {
  const d = new Date(`${period}T00:00:00`);
  if (Number.isNaN(d.getTime())) return period;
  return interval === "month"
    ? d.toLocaleDateString(undefined, { month: "short", year: "numeric" })
    : d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

// --- shared tooltip (value leads, label follows; line keys, not boxes) ----- //
interface TipRow {
  name: string;
  value: number;
  color: string;
}

function TooltipCard({ title, rows }: { title: string; rows: TipRow[] }) {
  return (
    <div className="rounded-md border border-border bg-card px-3 py-2 shadow-md">
      <div className="mb-1 text-caption text-muted-foreground">{title}</div>
      <ul className="space-y-0.5">
        {rows.map((r) => (
          <li key={r.name} className="flex items-center gap-2 text-small">
            <span className="h-0.5 w-3 shrink-0 rounded-full" style={{ backgroundColor: r.color }} aria-hidden />
            <span className="tabular-nums font-semibold text-foreground">{r.value.toLocaleString()}</span>
            <span className="text-muted-foreground">{r.name}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

// --- activity over time (multi-line) -------------------------------------- //
export function ActivityChart({
  points,
  series,
  interval,
  theme,
  labelFor,
}: {
  points: Record<string, number | string>[];
  series: string[];
  interval: string;
  theme: ChartTheme;
  labelFor: (metric: string) => string;
}) {
  return (
    <ResponsiveContainer width="100%" height={300}>
      <LineChart data={points} margin={{ top: 8, right: 16, bottom: 4, left: 0 }}>
        <CartesianGrid stroke={theme.grid} strokeDasharray="0" vertical={false} />
        <XAxis
          dataKey="period"
          tickFormatter={(p: string) => formatPeriod(p, interval)}
          tick={{ fill: theme.axis, fontSize: 12 }}
          tickLine={false}
          axisLine={{ stroke: theme.grid }}
          minTickGap={24}
        />
        <YAxis allowDecimals={false} width={36} tick={{ fill: theme.axis, fontSize: 12 }} tickLine={false} axisLine={false} />
        <Tooltip
          cursor={{ stroke: theme.grid, strokeWidth: 1 }}
          content={({ active, payload, label }) =>
            active && payload?.length ? (
              <TooltipCard
                title={formatPeriod(String(label), interval)}
                rows={payload.map((p) => ({ name: labelFor(String(p.dataKey)), value: Number(p.value ?? 0), color: String(p.color) }))}
              />
            ) : null
          }
        />
        {series.map((metric) => (
          <Line
            key={metric}
            type="monotone"
            dataKey={metric}
            name={labelFor(metric)}
            stroke={theme.metricColor(metric)}
            strokeWidth={2}
            dot={{ r: 3, strokeWidth: 0, fill: theme.metricColor(metric) }}
            activeDot={{ r: 4, strokeWidth: 2, stroke: theme.surface }}
            isAnimationActive={false}
          />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}

// --- horizontal bar breakdown (funnel / plans / resources / DIP) ---------- //
export interface BarRow {
  key: string;
  label: string;
  value: number;
  color: string;
  widget?: string;
}

export function HBar({
  rows,
  theme,
  onSelect,
  activeWidget,
  unit = "records",
}: {
  rows: BarRow[];
  theme: ChartTheme;
  onSelect?: (widget: string) => void;
  activeWidget?: string | null;
  unit?: string;
}) {
  const height = Math.max(120, rows.length * 44 + 16);
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={rows} layout="vertical" margin={{ top: 4, right: 40, bottom: 4, left: 8 }} barCategoryGap={10}>
        <CartesianGrid stroke={theme.grid} strokeDasharray="0" horizontal={false} />
        <XAxis type="number" allowDecimals={false} hide />
        <YAxis
          type="category"
          dataKey="label"
          width={132}
          tick={{ fill: theme.axis, fontSize: 12 }}
          tickLine={false}
          axisLine={false}
        />
        <Tooltip
          cursor={{ fill: "hsl(var(--accent) / 0.4)" }}
          content={({ active, payload }) =>
            active && payload?.length ? (
              <TooltipCard
                title={String(payload[0].payload.label)}
                rows={[{ name: unit, value: Number(payload[0].value ?? 0), color: String(payload[0].payload.color) }]}
              />
            ) : null
          }
        />
        <Bar
          dataKey="value"
          radius={[0, 4, 4, 0]}
          maxBarSize={24}
          isAnimationActive={false}
          onClick={(d: { payload?: BarRow }) => d?.payload?.widget && onSelect?.(d.payload.widget)}
          cursor={onSelect ? "pointer" : undefined}
        >
          {rows.map((r) => (
            <Cell key={r.key} fill={r.color} fillOpacity={activeWidget && activeWidget !== r.widget ? 0.45 : 1} />
          ))}
          <LabelList dataKey="value" position="right" formatter={(v: number) => v.toLocaleString()} style={{ fill: "hsl(var(--foreground))", fontSize: 12 }} />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}
