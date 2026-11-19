import { describe, expect, it } from "vitest";

import { EMPTY_SCOPE, defaultPeriodLabel, periodLabelToRange, previewSentence, rollupCreateBody, rollupPreviewParams, rollupScopeBody, rollupScopeComplete, scopeLabelOf } from "./rollup";

describe("rollupScopeBody", () => {
  it("sends only the keys the chosen mode means", () => {
    expect(rollupScopeBody(EMPTY_SCOPE)).toEqual({});
    expect(rollupScopeBody({ ...EMPTY_SCOPE, mode: "lga", lga: "l1", state: "stale" })).toEqual({ lga: "l1" });
    expect(rollupScopeBody({ ...EMPTY_SCOPE, mode: "state", state: "s1", communities: ["c9"] })).toEqual({ state: "s1" });
    expect(rollupScopeBody({ ...EMPTY_SCOPE, mode: "communities", communities: ["c2", "c1"] })).toEqual({ communities: ["c1", "c2"] });
  });

  it("combines an officer with any geography", () => {
    expect(rollupScopeBody({ ...EMPTY_SCOPE, officer: "u1" })).toEqual({ submitted_by: "u1" });
    expect(rollupScopeBody({ ...EMPTY_SCOPE, mode: "communities", communities: ["c1"], officer: "u1" })).toEqual({ communities: ["c1"], submitted_by: "u1" });
  });
});

describe("rollupScopeComplete", () => {
  it("needs the chosen mode's value", () => {
    expect(rollupScopeComplete(EMPTY_SCOPE)).toBe(true);
    expect(rollupScopeComplete({ ...EMPTY_SCOPE, mode: "state" })).toBe(false);
    expect(rollupScopeComplete({ ...EMPTY_SCOPE, mode: "state", state: "s1" })).toBe(true);
    expect(rollupScopeComplete({ ...EMPTY_SCOPE, mode: "communities" })).toBe(false);
    expect(rollupScopeComplete({ ...EMPTY_SCOPE, mode: "communities", communities: ["c1"] })).toBe(true);
  });
});

describe("rollupPreviewParams / rollupCreateBody", () => {
  const period = { period_start: "2026-08-31", period_end: "2026-09-06" };

  it("joins the community list for the query string and drops empty keys", () => {
    const params = rollupPreviewParams("p1", period, { ...EMPTY_SCOPE, mode: "communities", communities: ["c2", "c1"], officer: "u1" });
    expect(params).toEqual({ project: "p1", period_start: "2026-08-31", period_end: "2026-09-06", state: undefined, lga: undefined, communities: "c1,c2", submitted_by: "u1" });
  });

  it("pins the community hub's community and keeps the officer", () => {
    expect(rollupCreateBody("p1", period, { ...EMPTY_SCOPE, mode: "lga", lga: "l1", officer: "u1" }, " Week 36 ", "hub")).toEqual({
      project: "p1",
      ...period,
      title: "Week 36",
      scope: { communities: ["hub"], submitted_by: "u1" },
    });
    expect(rollupCreateBody("p1", period, EMPTY_SCOPE, "", undefined).scope).toEqual({});
  });
});

describe("period labels", () => {
  it("opens a weekly on this ISO week and a monthly on this calendar month", () => {
    const today = new Date(2026, 8, 6); // Sunday 6 September 2026 → ISO week 36
    expect(defaultPeriodLabel("project_week", today)).toBe("2026-W36");
    expect(defaultPeriodLabel("project_month", today)).toBe("2026-09");
  });

  it("converts a complete label and refuses a partial one", () => {
    expect(periodLabelToRange("project_week", "2026-W36")).toEqual({ period_start: "2026-08-31", period_end: "2026-09-06" });
    expect(periodLabelToRange("project_month", "2026-09")).toEqual({ period_start: "2026-09-01", period_end: "2026-09-30" });
    expect(periodLabelToRange("project_week", "2026-W")).toBeNull();
    expect(periodLabelToRange("project_month", "")).toBeNull();
  });
});

describe("previewSentence", () => {
  const base = { template: "weekly", scope_label: "Whole project", approved: 1, in_review: 0, communities_in_scope: 0, communities_reporting: 0, by_community: [] };

  it("reads as one sentence and pluralises", () => {
    expect(previewSentence(base, "project_week")).toBe("1 approved activity report in this scope for this week");
    expect(previewSentence({ ...base, approved: 12, in_review: 3, communities_in_scope: 9, communities_reporting: 5 }, "project_month")).toBe(
      "12 approved activity reports in this scope for this month · 3 still in review · 5 of 9 communities reporting",
    );
    expect(previewSentence({ ...base, approved: 0, communities_in_scope: 1, communities_reporting: 0 }, "project_week")).toBe("0 approved activity reports in this scope for this week · 0 of 1 community reporting");
  });
});

describe("scopeLabelOf", () => {
  it("prefers the server's label and falls back to a shape", () => {
    expect(scopeLabelOf({ label: "LGA: Nassarawa" })).toBe("LGA: Nassarawa");
    expect(scopeLabelOf({ communities: ["a", "b"] })).toBe("2 communities");
    expect(scopeLabelOf({ community: "a" })).toBe("One community");
    expect(scopeLabelOf({})).toBe("");
    expect(scopeLabelOf(undefined)).toBe("");
  });
});
