import { useQuery } from "@tanstack/react-query";

import { Card, CardContent } from "@/components/ui/card";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { MonthInput, WeekInput } from "@/components/ui/period-input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { listProjects } from "@/features/projects/api";
import { listLgas, listStates, type GeoNode } from "@/features/refdata/api";
import { queryKeys } from "@/lib/query-keys";

import { listFieldReportCommunities, listFieldReportSubmitters, type FieldReportFilters, type TemplateCard } from "./api";
import { PERIOD_MODES, type PeriodFilter, type PeriodMode } from "./period";

const ALL = "__all__";

interface Option {
  value: string;
  label: string;
}

const geoOpt = (g: GeoNode): Option => ({ value: g.id, label: g.name_en });

const REPORT_STATES: Option[] = [
  { value: "in_review", label: "In review" },
  { value: "approved", label: "Approved" },
  { value: "drafting", label: "Drafting" },
  { value: "superseded", label: "Superseded" },
  { value: "all", label: "Any state (incl. superseded)" },
];

/**
 * The Field Reports filter bar (W-REP-009): template, lifecycle state, project,
 * the State → LGA → Community cascade, who filed it, and one period expressed as a
 * week, a week range, a month, a month range, a year or two dates.
 */
export function FieldReportFilterBar({
  filters,
  period,
  templates,
  hideProject,
  hideGeo,
  onChange,
  onPeriodChange,
}: {
  filters: FieldReportFilters;
  period: PeriodFilter;
  templates: TemplateCard[];
  hideProject?: boolean;
  hideGeo?: boolean;
  onChange: (patch: Partial<FieldReportFilters>) => void;
  onPeriodChange: (p: PeriodFilter) => void;
}) {
  const projects = useQuery({ queryKey: queryKeys.projects, queryFn: async () => (await listProjects()).data ?? [], enabled: !hideProject });
  const states = useQuery({ queryKey: queryKeys.states, queryFn: async () => (await listStates()).data ?? [], enabled: !hideGeo });
  const lgas = useQuery({ queryKey: ["refdata", "lgas", filters.state], queryFn: async () => (await listLgas(filters.state!)).data ?? [], enabled: !hideGeo && !!filters.state });
  // Facets ignore their own dimension server-side, so the menus stay complete.
  const communities = useQuery({
    queryKey: queryKeys.fieldReportCommunities(JSON.stringify(filters)),
    queryFn: async () => (await listFieldReportCommunities(filters)).data ?? [],
    enabled: !hideGeo,
  });
  const submitters = useQuery({
    queryKey: queryKeys.fieldReportSubmitters(JSON.stringify(filters)),
    queryFn: async () => (await listFieldReportSubmitters(filters)).data ?? [],
  });

  const fieldTemplates = templates.filter((t) => ["weekly", "monthly", "activity"].includes(t.template));

  return (
    <Card>
      <CardContent className="grid gap-3 pt-6 md:grid-cols-3 lg:grid-cols-4">
        <FilterSelect label="Template" value={filters.template} placeholder="All templates" options={fieldTemplates.map((t) => ({ value: t.template, label: t.label }))} onChange={(v) => onChange({ template: v })} />
        <FilterSelect label="Report state" value={filters.report_state} placeholder="Open and approved" options={REPORT_STATES} onChange={(v) => onChange({ report_state: v })} />
        {hideProject ? null : (
          <FilterSelect label="Project" value={filters.project} placeholder="All projects" options={(projects.data ?? []).map((p) => ({ value: p.id, label: p.name }))} onChange={(v) => onChange({ project: v })} />
        )}
        <FilterSelect
          label="Submitted by"
          value={filters.submitted_by}
          placeholder="Anyone"
          options={(submitters.data ?? []).map((u) => ({ value: u.id, label: `${u.name || u.email} (${u.count})` }))}
          onChange={(v) => onChange({ submitted_by: v })}
        />
        {hideGeo ? null : (
          <>
            <FilterSelect label="State" value={filters.state} placeholder="All states" options={(states.data ?? []).map(geoOpt)} onChange={(v) => onChange({ state: v, lga: undefined, community: undefined })} />
            <FilterSelect label="LGA" value={filters.lga} placeholder="All LGAs" disabled={!filters.state} options={(lgas.data ?? []).map(geoOpt)} onChange={(v) => onChange({ lga: v, community: undefined })} />
            <FilterSelect
              label="Community"
              value={filters.community}
              placeholder="All communities"
              options={(communities.data ?? []).map((c) => ({ value: c.id, label: `${c.name} (${c.count})` }))}
              onChange={(v) => onChange({ community: v })}
            />
          </>
        )}
        <PeriodControls period={period} onChange={onPeriodChange} />
      </CardContent>
    </Card>
  );
}

function PeriodControls({ period, onChange }: { period: PeriodFilter; onChange: (p: PeriodFilter) => void }) {
  const switchMode = (mode: PeriodMode) => {
    switch (mode) {
      case "week":
        return onChange({ mode, week: "" });
      case "week_range":
        return onChange({ mode, from: "", to: "" });
      case "month":
        return onChange({ mode, month: "" });
      case "month_range":
        return onChange({ mode, from: "", to: "" });
      case "year":
        return onChange({ mode, year: String(new Date().getFullYear()) });
      case "custom":
        return onChange({ mode, from: "", to: "" });
      default:
        return onChange({ mode: "any" });
    }
  };

  return (
    <>
      <Field label="Period" htmlFor="fr-period-mode">
        <Select value={period.mode} onValueChange={(v) => switchMode(v as PeriodMode)}>
          <SelectTrigger id="fr-period-mode">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {PERIOD_MODES.map((m) => (
              <SelectItem key={m.key} value={m.key}>
                {m.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </Field>
      {period.mode === "week" ? (
        <Field label="Week" htmlFor="fr-week">
          <WeekInput id="fr-week" value={period.week} onChange={(week) => onChange({ mode: "week", week })} />
        </Field>
      ) : null}
      {period.mode === "week_range" ? (
        <>
          <Field label="Week from" htmlFor="fr-week-from">
            <WeekInput id="fr-week-from" value={period.from} onChange={(from) => onChange({ ...period, from })} />
          </Field>
          <Field label="Week to" htmlFor="fr-week-to">
            <WeekInput id="fr-week-to" value={period.to} onChange={(to) => onChange({ ...period, to })} />
          </Field>
        </>
      ) : null}
      {period.mode === "month" ? (
        <Field label="Month" htmlFor="fr-month">
          <MonthInput id="fr-month" value={period.month} onChange={(month) => onChange({ mode: "month", month })} />
        </Field>
      ) : null}
      {period.mode === "month_range" ? (
        <>
          <Field label="Month from" htmlFor="fr-month-from">
            <MonthInput id="fr-month-from" value={period.from} onChange={(from) => onChange({ ...period, from })} />
          </Field>
          <Field label="Month to" htmlFor="fr-month-to">
            <MonthInput id="fr-month-to" value={period.to} onChange={(to) => onChange({ ...period, to })} />
          </Field>
        </>
      ) : null}
      {period.mode === "year" ? (
        <FilterSelect
          label="Year"
          value={period.year}
          placeholder="Year"
          options={Array.from({ length: 6 }, (_, i) => String(new Date().getFullYear() + 1 - i)).map((y) => ({ value: y, label: y }))}
          onChange={(year) => onChange({ mode: "year", year: year ?? "" })}
        />
      ) : null}
      {period.mode === "custom" ? (
        <>
          <Field label="From" htmlFor="fr-from">
            <Input id="fr-from" type="date" value={period.from} onChange={(e) => onChange({ ...period, from: e.target.value })} />
          </Field>
          <Field label="To" htmlFor="fr-to">
            <Input id="fr-to" type="date" value={period.to} onChange={(e) => onChange({ ...period, to: e.target.value })} />
          </Field>
        </>
      ) : null}
    </>
  );
}

function FilterSelect({ label, value, placeholder, options, disabled, onChange }: { label: string; value?: string; placeholder: string; options: Option[]; disabled?: boolean; onChange: (v: string | undefined) => void }) {
  const id = `fr-${label.toLowerCase().replace(/\s+/g, "-")}`;
  return (
    <Field label={label} htmlFor={id}>
      <Select value={value ?? ALL} disabled={disabled} onValueChange={(v) => onChange(v === ALL ? undefined : v)}>
        <SelectTrigger id={id}>
          <SelectValue placeholder={placeholder} />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={ALL}>{placeholder}</SelectItem>
          {options.map((o) => (
            <SelectItem key={o.value} value={o.value}>
              {o.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </Field>
  );
}
