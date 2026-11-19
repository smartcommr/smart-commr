import { useTheme } from "@/components/theme-provider";

/**
 * Chart palette — the dataviz reference instance, validated with the skill's
 * script (adjacent pairlist, both modes: worst CVD ΔE 9.1 light / 8.4 dark;
 * normal-vision 19.6 / 19.3). Dark is the same eight hues re-stepped for the dark
 * surface, not a separate palette. Categorical hues are assigned in FIXED order
 * and, here, pinned per metric — colour follows the entity, never its rank, so a
 * legend toggle never repaints the survivors. Text/axis/grid wear design tokens,
 * never a series colour.
 */
const CATEGORICAL_LIGHT = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#4a3aa7", "#e34948"];
const CATEGORICAL_DARK = ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#008300", "#9085e9", "#e66767"];

// Status palette is fixed (never themed); ships with icon + label, never colour alone.
export const STATUS = {
  good: "#0ca30c",
  warning: "#fab219",
  serious: "#ec835a",
  critical: "#d03b3b",
} as const;

// Sequential blue ramp (ordinal steps for the coverage funnel — light starts no
// lighter than step 250, dark no darker than step 600, per palette.md).
const SEQUENTIAL_LIGHT = ["#256abf", "#3987e5", "#6da7ec", "#86b6ef"];
const SEQUENTIAL_DARK = ["#9ec5f4", "#6da7ec", "#3987e5", "#256abf"];

// Fixed metric → categorical slot. Never reorder — it pins each series' hue.
export const METRIC_SLOT: Record<string, number> = {
  communities: 0,
  stakeholders: 1,
  needs: 2,
  plans_final: 3,
  dip_approved: 4,
  screenings: 5,
};

export const METRIC_LABEL: Record<string, string> = {
  communities: "Communities",
  stakeholders: "Stakeholders",
  needs: "Needs assessments",
  plans_final: "Plans finalized",
  dip_approved: "DIP approved",
  screenings: "Screenings",
};

export interface ChartTheme {
  categorical: string[];
  sequential: string[];
  status: typeof STATUS;
  /** Design-token colours for chrome (adapt automatically via CSS vars). */
  axis: string;
  grid: string;
  surface: string;
  metricColor: (metric: string) => string;
}

export function useChartTheme(): ChartTheme {
  const { resolved } = useTheme();
  const dark = resolved === "dark";
  const categorical = dark ? CATEGORICAL_DARK : CATEGORICAL_LIGHT;
  return {
    categorical,
    sequential: dark ? SEQUENTIAL_DARK : SEQUENTIAL_LIGHT,
    status: STATUS,
    axis: "hsl(var(--muted-foreground))",
    grid: "hsl(var(--border))",
    surface: "hsl(var(--card))",
    metricColor: (metric: string) => categorical[METRIC_SLOT[metric] ?? 7],
  };
}
