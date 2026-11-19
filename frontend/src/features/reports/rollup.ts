import type { CreateReportBody, SourcePreview, TemplateCard } from "./api";
import { isoWeekLabel, monthToRange, weekLabelToRange } from "./period";

/**
 * The scope a weekly or monthly roll-up is generated over (W-REP-012): the whole
 * project, a state, an LGA, chosen communities, or one field officer — with the
 * officer combinable with any of the geographic four. Pure functions; the dialog
 * owns the state and the server does the validation and the labelling.
 */
export type RollupGeoMode = "project" | "state" | "lga" | "communities";

export interface RollupScopeChoice {
  mode: RollupGeoMode;
  state: string;
  lga: string;
  communities: string[];
  /** A field officer's user id, or "" for everyone. */
  officer: string;
}

export const EMPTY_SCOPE: RollupScopeChoice = { mode: "project", state: "", lga: "", communities: [], officer: "" };

export const GEO_MODE_LABELS: Record<RollupGeoMode, string> = {
  project: "Whole project",
  state: "One state",
  lga: "One LGA",
  communities: "Chosen communities",
};

/** Whether the geographic half of the scope is complete enough to preview or create. */
export function rollupScopeComplete(choice: RollupScopeChoice): boolean {
  switch (choice.mode) {
    case "project":
      return true;
    case "state":
      return Boolean(choice.state);
    case "lga":
      return Boolean(choice.lga);
    case "communities":
      return choice.communities.length > 0;
  }
}

/** The `scope` a create body carries — only the keys the server whitelists, and
 * only the ones the chosen mode means; a stale LGA from a previous mode never leaks. */
export function rollupScopeBody(choice: RollupScopeChoice): Record<string, string | string[]> {
  const scope: Record<string, string | string[]> = {};
  if (choice.mode === "state" && choice.state) scope.state = choice.state;
  if (choice.mode === "lga" && choice.lga) scope.lga = choice.lga;
  if (choice.mode === "communities" && choice.communities.length) scope.communities = [...choice.communities].sort();
  if (choice.officer) scope.submitted_by = choice.officer;
  return scope;
}

/** The same scope as query parameters for the source preview (lists comma-joined). */
export function rollupPreviewParams(project: string, period: { period_start: string; period_end: string }, choice: RollupScopeChoice): Record<string, string | undefined> {
  const scope = rollupScopeBody(choice);
  return {
    project,
    period_start: period.period_start,
    period_end: period.period_end,
    state: typeof scope.state === "string" ? scope.state : undefined,
    lga: typeof scope.lga === "string" ? scope.lga : undefined,
    communities: Array.isArray(scope.communities) ? scope.communities.join(",") : undefined,
    submitted_by: typeof scope.submitted_by === "string" ? scope.submitted_by : undefined,
  };
}

export function rollupCreateBody(project: string, period: { period_start: string; period_end: string }, choice: RollupScopeChoice, title: string, fixedCommunity?: string): CreateReportBody {
  const scope = fixedCommunity ? { communities: [fixedCommunity], ...(choice.officer ? { submitted_by: choice.officer } : {}) } : rollupScopeBody(choice);
  return { project, ...period, ...(title.trim() ? { title: title.trim() } : {}), scope };
}

/** The period label a roll-up opens on: this ISO week, or this calendar month. */
export function defaultPeriodLabel(cadence: TemplateCard["cadence"], today = new Date()): string {
  if (cadence === "project_month") return `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}`;
  return isoWeekLabel(today);
}

/** `2026-W36` / `2026-09` → the period dates, or null while the label is incomplete. */
export function periodLabelToRange(cadence: TemplateCard["cadence"], label: string): { period_start: string; period_end: string } | null {
  if (!label) return null;
  if (cadence === "project_month") return /^\d{4}-\d{2}$/.test(label) ? monthToRange(label) : null;
  return /^\d{4}-W\d{2}$/i.test(label) ? weekLabelToRange(label) : null;
}

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** The one-line summary under the scope block: what the roll-up would be built from. */
export function previewSentence(preview: SourcePreview, cadence: TemplateCard["cadence"]): string {
  const when = cadence === "project_month" ? "this month" : "this week";
  const parts = [`${plural(preview.approved, "approved activity report")} in this scope for ${when}`];
  if (preview.in_review) parts.push(`${preview.in_review} still in review`);
  if (preview.communities_in_scope) parts.push(`${preview.communities_reporting} of ${plural(preview.communities_in_scope, "community", "communities")} reporting`);
  return parts.join(" · ");
}

/** A roll-up's stored scope as a sentence — the server's label, with a fallback for
 * rows written before labels existed. */
export function scopeLabelOf(scope: { label?: string; communities?: string[]; community?: string; lga?: string; state?: string; submitted_by?: string } | undefined): string {
  if (!scope) return "";
  if (scope.label) return scope.label;
  if (scope.communities?.length) return scope.communities.length === 1 ? "One community" : `${scope.communities.length} communities`;
  if (scope.community) return "One community";
  if (scope.lga) return "One LGA";
  if (scope.state) return "One state";
  if (scope.submitted_by) return "One officer";
  return "";
}
