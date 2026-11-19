import { useQuery } from "@tanstack/react-query";
import { Search, X } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { listLgas, listStates, listWards } from "@/features/refdata/api";
import { queryKeys } from "@/lib/query-keys";
import { cn } from "@/lib/utils";

export interface FilterOption {
  value: string;
  label: string;
}

export interface FilterSpec {
  key: string;
  label: string;
  options: FilterOption[];
  /** What the "no filter" choice reads, e.g. "All roles". */
  allLabel?: string;
}

const ALL = "__all__";

/**
 * The search-and-filter row every list page shares (phase 52): a debounced search
 * box, any number of single-choice filters, and — where the list is geographic — a
 * state → LGA → ward cascade. Controlled by `useListFilters`, so the values live in
 * the URL; this component only renders them and reports changes.
 */
export function SearchFilterBar({
  values,
  onChange,
  onClear,
  placeholder = "Search…",
  filters = [],
  geo = false,
  className,
}: {
  values: Record<string, string>;
  onChange: (patch: Record<string, string | undefined>) => void;
  onClear?: () => void;
  placeholder?: string;
  filters?: FilterSpec[];
  /** Show the state / LGA / ward cascade (keys `state`, `lga`, `ward`). */
  geo?: boolean;
  className?: string;
}) {
  const [text, setText] = useState(values.search ?? "");
  // Keep the box in step when the URL changes underneath it (back button, Clear).
  useEffect(() => setText(values.search ?? ""), [values.search]);
  // Debounced: a request per keystroke is a request nobody reads.
  useEffect(() => {
    if ((values.search ?? "") === text.trim()) return;
    const timer = window.setTimeout(() => onChange({ search: text.trim() || undefined }), 300);
    return () => window.clearTimeout(timer);
  }, [text, values.search, onChange]);

  const active = Object.values(values).some(Boolean);

  return (
    <div role="search" className={cn("flex flex-wrap items-center gap-2", className)}>
      <div className="relative min-w-[220px] flex-1">
        <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
        <Input value={text} onChange={(e) => setText(e.target.value)} placeholder={placeholder} aria-label={placeholder} className="pl-9" />
      </div>
      {geo ? <GeoFilters values={values} onChange={onChange} /> : null}
      {filters.map((filter) => (
        <FilterSelect key={filter.key} label={filter.label} allLabel={filter.allLabel ?? `All`} value={values[filter.key]} options={filter.options} onChange={(v) => onChange({ [filter.key]: v })} />
      ))}
      {active && onClear ? (
        <Button variant="ghost" size="sm" onClick={onClear}>
          <X className="mr-1 h-4 w-4" /> Clear
        </Button>
      ) : null}
    </div>
  );
}

function GeoFilters({ values, onChange }: { values: Record<string, string>; onChange: (patch: Record<string, string | undefined>) => void }) {
  const states = useQuery({ queryKey: queryKeys.states, queryFn: async () => (await listStates()).data ?? [] });
  const lgas = useQuery({ queryKey: ["refdata", "lgas", values.state], queryFn: async () => (await listLgas(values.state!)).data ?? [], enabled: !!values.state });
  const wards = useQuery({ queryKey: ["refdata", "wards", values.lga], queryFn: async () => (await listWards(values.lga!)).data ?? [], enabled: !!values.lga });
  const opt = (g: { id: string; name_en: string }) => ({ value: g.id, label: g.name_en });
  return (
    <>
      <FilterSelect label="State" allLabel="All states" value={values.state} options={(states.data ?? []).map(opt)} onChange={(v) => onChange({ state: v, lga: undefined, ward: undefined })} />
      <FilterSelect label="LGA" allLabel="All LGAs" value={values.lga} disabled={!values.state} options={(lgas.data ?? []).map(opt)} onChange={(v) => onChange({ lga: v, ward: undefined })} />
      <FilterSelect label="Ward" allLabel="All wards" value={values.ward} disabled={!values.lga} options={(wards.data ?? []).map(opt)} onChange={(v) => onChange({ ward: v })} />
    </>
  );
}

function FilterSelect({ label, allLabel, value, options, disabled, onChange }: { label: string; allLabel: string; value?: string; options: FilterOption[]; disabled?: boolean; onChange: (v: string | undefined) => void }) {
  return (
    <Select value={value ?? ALL} disabled={disabled} onValueChange={(v) => onChange(v === ALL ? undefined : v)}>
      <SelectTrigger aria-label={label} className="w-auto min-w-[150px]">
        <SelectValue placeholder={allLabel} />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={ALL}>{allLabel}</SelectItem>
        {options.map((o) => (
          <SelectItem key={o.value} value={o.value}>
            {o.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
