import { Badge, type BadgeProps } from "./badge";

export interface Chip {
  label: string;
  value: number | string;
  variant?: BadgeProps["variant"];
}

/**
 * A compact row of labelled count chips — the per-tab summary strip on the
 * community hub (W-DASH-020, e.g. resources functional vs non-functional).
 */
export function SummaryChips({ chips }: { chips: Chip[] }) {
  if (!chips.length) return null;
  return (
    <div className="flex flex-wrap gap-2">
      {chips.map((c) => (
        <Badge key={c.label} variant={c.variant ?? "outline"}>
          <span className="normal-case">{c.label}</span>
          <span className="ml-1 tabular-nums font-semibold">{typeof c.value === "number" ? c.value.toLocaleString() : c.value}</span>
        </Badge>
      ))}
    </div>
  );
}
