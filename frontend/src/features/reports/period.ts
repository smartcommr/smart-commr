/**
 * The Field Reports list's period filter (W-REP-009), as pure functions.
 *
 * One `PeriodFilter` value is the source of truth for the mode switch, the URL and
 * the query parameters; week and month strings use the native `<input type="week">`
 * / `type="month"` value formats (`2026-W35`, `2026-08`) so the three never need
 * translating into each other.
 */
import type { FieldReportFilters } from "./api";

export type PeriodFilter =
  | { mode: "any" }
  | { mode: "week"; week: string }
  | { mode: "week_range"; from: string; to: string }
  | { mode: "month"; month: string }
  | { mode: "month_range"; from: string; to: string }
  | { mode: "year"; year: string }
  | { mode: "custom"; from: string; to: string };

export type PeriodMode = PeriodFilter["mode"];

export const PERIOD_MODES: { key: PeriodMode; label: string }[] = [
  { key: "any", label: "Any period" },
  { key: "week", label: "Week" },
  { key: "week_range", label: "Week range" },
  { key: "month", label: "Month" },
  { key: "month_range", label: "Month range" },
  { key: "year", label: "Year" },
  { key: "custom", label: "Custom dates" },
];

type PeriodParams = Pick<FieldReportFilters, "week" | "week_from" | "week_to" | "month" | "month_from" | "month_to" | "year" | "period_from" | "period_to">;

/** The query parameters one filter value produces — only the keys that carry a value. */
export function periodFilterToParams(p: PeriodFilter): PeriodParams {
  const clean = (o: Record<string, string | undefined>): PeriodParams =>
    Object.fromEntries(Object.entries(o).filter(([, v]) => Boolean(v))) as PeriodParams;
  switch (p.mode) {
    case "week":
      return clean({ week: p.week });
    case "week_range":
      return clean({ week_from: p.from, week_to: p.to });
    case "month":
      return clean({ month: p.month });
    case "month_range":
      return clean({ month_from: p.from, month_to: p.to });
    case "year":
      return clean({ year: p.year });
    case "custom":
      return clean({ period_from: p.from, period_to: p.to });
    default:
      return {};
  }
}

/** The inverse: rebuild the filter from URL search params (`period=<mode>` plus the
 * parameter keys).
 *
 * The mode is the user's choice and survives on its own: `period=week` with no `week`
 * yet is "the week picker is open, nothing chosen", not "any period" — collapsing it
 * to "any" made the mode select snap back the instant it was changed, so a week or a
 * month could never be entered. An empty value sends no period parameter
 * (`periodFilterToParams` drops blanks), so the list behaves as "any" until one is
 * chosen. Only an unknown mode degrades to "any". */
export function periodFilterFromSearchParams(sp: URLSearchParams): PeriodFilter {
  const mode = sp.get("period") ?? "";
  const g = (k: string) => sp.get(k) ?? "";
  switch (mode) {
    case "week":
      return { mode, week: g("week") };
    case "week_range":
      return { mode, from: g("week_from"), to: g("week_to") };
    case "month":
      return { mode, month: g("month") };
    case "month_range":
      return { mode, from: g("month_from"), to: g("month_to") };
    case "year":
      return { mode, year: g("year") };
    case "custom":
      return { mode, from: g("period_from"), to: g("period_to") };
    default:
      return { mode: "any" };
  }
}

const pad = (n: number) => String(n).padStart(2, "0");
const isoDate = (d: Date) => `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;

/** ISO-8601 week label of a date — `2027-01-01` is `2026-W53`. */
export function isoWeekLabel(date: Date): string {
  const d = new Date(Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()));
  const day = d.getUTCDay() || 7;
  d.setUTCDate(d.getUTCDate() + 4 - day); // the Thursday decides the week's year
  const year = d.getUTCFullYear();
  const yearStart = new Date(Date.UTC(year, 0, 1));
  const week = Math.ceil(((d.getTime() - yearStart.getTime()) / 86400000 + 1) / 7);
  return `${year}-W${pad(week)}`;
}

/** 52 or 53 ISO weeks in a year. */
export function weeksInYear(year: number): 52 | 53 {
  // 28 December is always in the year's last ISO week.
  return isoWeekLabel(new Date(year, 11, 28)).endsWith("W53") ? 53 : 52;
}

/** `2026-W35` → its Monday and Sunday as ISO dates. */
export function weekLabelToRange(label: string): { period_start: string; period_end: string } {
  const [y, w] = label.toUpperCase().split("-W");
  const year = Number(y);
  const week = Number(w);
  // ISO week 1 contains 4 January; walk back to its Monday.
  const jan4 = new Date(Date.UTC(year, 0, 4));
  const monday = new Date(jan4);
  monday.setUTCDate(jan4.getUTCDate() - ((jan4.getUTCDay() + 6) % 7) + (week - 1) * 7);
  const sunday = new Date(monday);
  sunday.setUTCDate(monday.getUTCDate() + 6);
  return { period_start: isoDate(monday), period_end: isoDate(sunday) };
}

/** `2026-02` → its first and last day. */
export function monthToRange(month: string): { period_start: string; period_end: string } {
  const [y, m] = month.split("-").map(Number);
  const last = new Date(Date.UTC(y, m, 0)).getUTCDate();
  return { period_start: `${y}-${pad(m)}-01`, period_end: `${y}-${pad(m)}-${pad(last)}` };
}

/** The date window a filter covers — what a "generate project report" dialog is
 * prefilled with. "Any" and half-open ranges fall back to the current ISO week. */
export function periodFilterToRange(p: PeriodFilter, today = new Date()): { period_start: string; period_end: string } {
  const thisWeek = weekLabelToRange(isoWeekLabel(today));
  switch (p.mode) {
    case "week":
      return p.week ? weekLabelToRange(p.week) : thisWeek;
    case "week_range":
      return p.from && p.to ? { period_start: weekLabelToRange(p.from).period_start, period_end: weekLabelToRange(p.to).period_end } : thisWeek;
    case "month":
      return p.month ? monthToRange(p.month) : thisWeek;
    case "month_range":
      return p.from && p.to ? { period_start: monthToRange(p.from).period_start, period_end: monthToRange(p.to).period_end } : thisWeek;
    case "year":
      return p.year ? { period_start: `${p.year}-01-01`, period_end: `${p.year}-12-31` } : thisWeek;
    case "custom":
      return p.from && p.to ? { period_start: p.from, period_end: p.to } : thisWeek;
    default:
      return thisWeek;
  }
}
