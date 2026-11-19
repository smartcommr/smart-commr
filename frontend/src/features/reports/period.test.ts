import { describe, expect, it } from "vitest";

import { isoWeekLabel, monthToRange, PERIOD_MODES, periodFilterFromSearchParams, periodFilterToParams, periodFilterToRange, weekLabelToRange, weeksInYear } from "./period";

describe("period filter ↔ query params", () => {
  it("maps every mode to exactly the keys the backend reads", () => {
    expect(periodFilterToParams({ mode: "any" })).toEqual({});
    expect(periodFilterToParams({ mode: "week", week: "2026-W35" })).toEqual({ week: "2026-W35" });
    expect(periodFilterToParams({ mode: "week_range", from: "2026-W34", to: "2026-W36" })).toEqual({ week_from: "2026-W34", week_to: "2026-W36" });
    expect(periodFilterToParams({ mode: "week_range", from: "2026-W34", to: "" })).toEqual({ week_from: "2026-W34" });
    expect(periodFilterToParams({ mode: "month", month: "2026-08" })).toEqual({ month: "2026-08" });
    expect(periodFilterToParams({ mode: "month_range", from: "2026-01", to: "2026-03" })).toEqual({ month_from: "2026-01", month_to: "2026-03" });
    expect(periodFilterToParams({ mode: "year", year: "2026" })).toEqual({ year: "2026" });
    expect(periodFilterToParams({ mode: "custom", from: "2026-09-01", to: "2026-09-15" })).toEqual({ period_from: "2026-09-01", period_to: "2026-09-15" });
  });

  it("round-trips through URL search params", () => {
    const cases = [
      { mode: "week", week: "2026-W35" },
      { mode: "week_range", from: "2026-W34", to: "2026-W36" },
      { mode: "month", month: "2026-08" },
      { mode: "month_range", from: "2026-01", to: "2026-03" },
      { mode: "year", year: "2026" },
      { mode: "custom", from: "2026-09-01", to: "2026-09-15" },
    ] as const;
    for (const filter of cases) {
      const sp = new URLSearchParams({ period: filter.mode, ...periodFilterToParams(filter) });
      expect(periodFilterFromSearchParams(sp)).toEqual(filter);
    }
    // A mode with no value yet keeps the mode (the picker is open) and sends no parameter.
    expect(periodFilterFromSearchParams(new URLSearchParams({ period: "week" }))).toEqual({ mode: "week", week: "" });
    expect(periodFilterToParams(periodFilterFromSearchParams(new URLSearchParams({ period: "month_range", month_from: "2026-01" })))).toEqual({ month_from: "2026-01" });
    expect(periodFilterFromSearchParams(new URLSearchParams({ period: "nonsense" }))).toEqual({ mode: "any" });
    expect(PERIOD_MODES.map((m) => m.key)).toContain("week_range");
  });
});

describe("ISO week arithmetic", () => {
  it("labels a date with its ISO week, including the year rollover", () => {
    expect(isoWeekLabel(new Date(2026, 7, 24))).toBe("2026-W35");
    expect(isoWeekLabel(new Date(2027, 0, 1))).toBe("2026-W53");
    expect(isoWeekLabel(new Date(2026, 0, 1))).toBe("2026-W01");
  });

  it("knows which years have 53 weeks", () => {
    expect(weeksInYear(2026)).toBe(53);
    expect(weeksInYear(2025)).toBe(52);
  });

  it("turns a week label into its Monday and Sunday", () => {
    expect(weekLabelToRange("2026-W35")).toEqual({ period_start: "2026-08-24", period_end: "2026-08-30" });
    expect(weekLabelToRange("2026-W01")).toEqual({ period_start: "2025-12-29", period_end: "2026-01-04" });
  });

  it("turns a month into its first and last day", () => {
    expect(monthToRange("2026-02")).toEqual({ period_start: "2026-02-01", period_end: "2026-02-28" });
    expect(monthToRange("2028-02")).toEqual({ period_start: "2028-02-01", period_end: "2028-02-29" });
  });

  it("resolves a filter to the window a synthesis would cover", () => {
    expect(periodFilterToRange({ mode: "month", month: "2026-08" })).toEqual({ period_start: "2026-08-01", period_end: "2026-08-31" });
    expect(periodFilterToRange({ mode: "week_range", from: "2026-W34", to: "2026-W36" })).toEqual({ period_start: "2026-08-17", period_end: "2026-09-06" });
    expect(periodFilterToRange({ mode: "year", year: "2026" })).toEqual({ period_start: "2026-01-01", period_end: "2026-12-31" });
    expect(periodFilterToRange({ mode: "any" }, new Date(2026, 7, 26))).toEqual({ period_start: "2026-08-24", period_end: "2026-08-30" });
  });
});
