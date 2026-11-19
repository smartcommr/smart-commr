import { useQuery } from "@tanstack/react-query";
import { Download, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { GeoScopeSelect } from "@/components/geo-scope-select";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { downloadBinary } from "@/lib/api/download";
import { queryKeys } from "@/lib/query-keys";

import { getTallyReportFilters, tallyReportExportPath, type TallyReportFilters } from "./api";

const ALL = "__all__";

/**
 * State → LGA → Ward, team, one field user, a date range — the vocabulary the report
 * endpoint takes (W-REP-007.1). Team and worker options come from the approved
 * tallies in scope, narrowed by the geo filter, so the selects never offer a team
 * that has no tally where you are looking. The Excel button downloads the SAME
 * filter through `downloadBinary` (the access token lives in memory, so a plain link
 * would 401 — W-SYS-001).
 */
export function TallyReportFilterBar({
  filters,
  active,
  onChange,
  onClear,
}: {
  filters: TallyReportFilters;
  active: boolean;
  onChange: (patch: Partial<TallyReportFilters>) => void;
  onClear: () => void;
}) {
  const scope = { project: filters.project, state: filters.state, lga: filters.lga, ward: filters.ward };
  const options = useQuery({
    queryKey: queryKeys.tallyReportFilters(JSON.stringify(scope)),
    queryFn: async () => (await getTallyReportFilters(scope)).data ?? { teams: [], workers: [] },
  });
  const [exporting, setExporting] = useState(false);

  const exportExcel = async () => {
    setExporting(true);
    try {
      await downloadBinary(tallyReportExportPath(filters), "tally-report.xlsx");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Export failed");
    } finally {
      setExporting(false);
    }
  };

  return (
    <Card>
      <CardContent className="space-y-3 pt-6">
        <div className="grid gap-3 md:grid-cols-3 lg:grid-cols-4">
          <GeoScopeSelect
            idPrefix="tally-geo"
            value={{ state: filters.state, lga: filters.lga, ward: filters.ward }}
            onChange={(g) => onChange({ state: g.state, lga: g.lga, ward: g.ward, team_code: undefined, field_user: undefined })}
          />
          <FilterSelect
            label="Team"
            placeholder="All teams"
            value={filters.team_code}
            options={(options.data?.teams ?? []).map((t) => ({ value: t, label: t }))}
            onChange={(v) => onChange({ team_code: v })}
          />
          <FilterSelect
            label="Field user"
            placeholder="Everyone"
            value={filters.field_user}
            options={(options.data?.workers ?? []).map((w) => ({ value: w.id, label: w.name || w.id }))}
            onChange={(v) => onChange({ field_user: v })}
          />
          <Field label="From" htmlFor="tally-date-from">
            <Input id="tally-date-from" type="date" value={filters.date_from ?? ""} max={filters.date_to} onChange={(e) => onChange({ date_from: e.target.value || undefined })} />
          </Field>
          <Field label="To" htmlFor="tally-date-to">
            <Input id="tally-date-to" type="date" value={filters.date_to ?? ""} min={filters.date_from} onChange={(e) => onChange({ date_to: e.target.value || undefined })} />
          </Field>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Button variant="ghost" size="sm" onClick={onClear} disabled={!active}>
            <X className="mr-1.5 h-3.5 w-3.5" /> Clear filters
          </Button>
          <Button size="sm" onClick={() => void exportExcel()} disabled={exporting}>
            <Download className="mr-1.5 h-3.5 w-3.5" /> {exporting ? "Preparing…" : "Export Excel"}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}

function FilterSelect({
  label,
  value,
  placeholder,
  options,
  onChange,
}: {
  label: string;
  value?: string;
  placeholder: string;
  options: { value: string; label: string }[];
  onChange: (v: string | undefined) => void;
}) {
  const id = `tally-${label.toLowerCase().replace(/\s+/g, "-")}`;
  return (
    <Field label={label} htmlFor={id}>
      <Select value={value ?? ALL} onValueChange={(v) => onChange(v === ALL ? undefined : v)}>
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
