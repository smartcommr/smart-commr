import type { CreateReportBody, FieldReportFilters } from "./api";
import { periodFilterToRange, type PeriodFilter } from "./period";

/** The three field-report templates a synthesis may draw from (W-REP-011). */
export const SYNTHESIS_TEMPLATES = ["weekly", "monthly", "activity"] as const;
export type SynthesisTemplate = (typeof SYNTHESIS_TEMPLATES)[number];

export interface SynthesisChoices {
  project: string;
  period_start: string;
  period_end: string;
  templates: SynthesisTemplate[];
  title: string;
}

/**
 * What the Field Reports filters preselect in the "Generate project report" dialog:
 * the project, the period window the current period filter covers, and the
 * template filter (or all three when none is set).
 */
export function synthesisDefaults(filters: FieldReportFilters, period: PeriodFilter, projectId?: string, today = new Date()): SynthesisChoices {
  const range = periodFilterToRange(period, today);
  const picked = SYNTHESIS_TEMPLATES.find((t) => t === filters.template);
  return {
    project: projectId || filters.project || "",
    period_start: range.period_start,
    period_end: range.period_end,
    templates: picked ? [picked] : [...SYNTHESIS_TEMPLATES],
    title: "",
  };
}

/**
 * The create body for a synthesis instance: the scope is the filter it was generated
 * from — only the keys the digest builder reads, so a stray filter can never become a
 * claim in the facts.
 */
export function synthesisCreateBody(choices: SynthesisChoices, filters: FieldReportFilters): CreateReportBody {
  const scope: Record<string, string | string[]> = { templates: [...choices.templates].sort() };
  for (const key of ["community", "lga", "state", "submitted_by"] as const) {
    if (filters[key]) scope[key] = filters[key]!;
  }
  return {
    project: choices.project,
    period_start: choices.period_start,
    period_end: choices.period_end,
    ...(choices.title.trim() ? { title: choices.title.trim() } : {}),
    scope,
  };
}

export function synthesisReady(choices: SynthesisChoices): boolean {
  return Boolean(choices.project && choices.period_start && choices.period_end) && choices.period_end >= choices.period_start && choices.templates.length > 0;
}
