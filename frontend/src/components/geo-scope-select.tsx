import { useQuery } from "@tanstack/react-query";

import { Field } from "@/components/ui/field";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { listLgas, listStates, listWards, type GeoNode } from "@/features/refdata/api";
import { useI18n } from "@/lib/i18n";
import { queryKeys } from "@/lib/query-keys";

const ALL = "__all__";

export interface GeoScope {
  state?: string;
  lga?: string;
  ward?: string;
}

/**
 * The State → LGA → Ward cascade, shared by the DIP form and the tally report's
 * filter bar (phase 47 extracted it from `DipListPage` and `FieldReportFilterBar`).
 *
 * Two behaviours matter and both are deliberate. Changing a parent clears its
 * children in the SAME onChange, so a stale LGA can never sit under a new state.
 * And each child select is keyed on its parent: a Radix Select handed `undefined`
 * falls back to uncontrolled and would keep *displaying* the old LGA while the value
 * was gone — the bug the community mapping form once shipped.
 *
 * `allowAll` (the filter case) offers an "All …" item that maps to `undefined`;
 * without it (the form case) the select is a plain required picker.
 */
export function GeoScopeSelect({
  value,
  onChange,
  includeWard = true,
  allowAll = true,
  idPrefix = "geo",
  labels,
  allLabels,
}: {
  value: GeoScope;
  onChange: (next: GeoScope) => void;
  includeWard?: boolean;
  allowAll?: boolean;
  idPrefix?: string;
  labels?: Partial<Record<"state" | "lga" | "ward", string>>;
  /** The `allowAll` item's text, where "none" reads better than "all" (an optional field). */
  allLabels?: Partial<Record<"state" | "lga" | "ward", string>>;
}) {
  const states = useQuery({ queryKey: queryKeys.states, queryFn: async () => (await listStates()).data ?? [] });
  const lgas = useQuery({ queryKey: ["refdata", "lgas", value.state], queryFn: async () => (await listLgas(value.state!)).data ?? [], enabled: !!value.state });
  const wards = useQuery({ queryKey: ["refdata", "wards", value.lga], queryFn: async () => (await listWards(value.lga!)).data ?? [], enabled: includeWard && !!value.lga });

  return (
    <>
      <GeoSelect
        id={`${idPrefix}-state`}
        label={labels?.state ?? "State"}
        value={value.state}
        options={states.data ?? []}
        allowAll={allowAll}
        allLabel={allLabels?.state ?? "All states"}
        onChange={(state) => onChange({ state, lga: undefined, ward: undefined })}
      />
      <GeoSelect
        key={`lga-${value.state ?? ""}`}
        id={`${idPrefix}-lga`}
        label={labels?.lga ?? "LGA"}
        value={value.lga}
        options={lgas.data ?? []}
        disabled={!value.state}
        allowAll={allowAll}
        allLabel={allLabels?.lga ?? "All LGAs"}
        onChange={(lga) => onChange({ state: value.state, lga, ward: undefined })}
      />
      {includeWard ? (
        <GeoSelect
          key={`ward-${value.lga ?? ""}`}
          id={`${idPrefix}-ward`}
          label={labels?.ward ?? "Ward"}
          value={value.ward}
          options={wards.data ?? []}
          disabled={!value.lga}
          allowAll={allowAll}
          allLabel={allLabels?.ward ?? "All wards"}
          onChange={(ward) => onChange({ state: value.state, lga: value.lga, ward })}
        />
      ) : null}
    </>
  );
}

function GeoSelect({
  id,
  label,
  value,
  options,
  disabled,
  allowAll,
  allLabel,
  onChange,
}: {
  id: string;
  label: string;
  value?: string;
  options: GeoNode[];
  disabled?: boolean;
  allowAll: boolean;
  allLabel: string;
  onChange: (v: string | undefined) => void;
}) {
  // Geo names are reference *data*, not UI copy: the Hausa label lives in the
  // database (`name_ha`) and is editable without a redeploy (W-SYS-012).
  const { localizedName } = useI18n();
  return (
    <Field label={label} htmlFor={id}>
      <Select value={value || (allowAll ? ALL : undefined)} disabled={disabled} onValueChange={(v) => onChange(v === ALL ? undefined : v)}>
        <SelectTrigger id={id}>
          <SelectValue placeholder={allowAll ? allLabel : "Select…"} />
        </SelectTrigger>
        <SelectContent>
          {allowAll ? <SelectItem value={ALL}>{allLabel}</SelectItem> : null}
          {options.map((o) => (
            <SelectItem key={o.id} value={o.id}>
              {localizedName(o)}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </Field>
  );
}
