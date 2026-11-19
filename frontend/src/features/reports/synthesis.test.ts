import { describe, expect, it } from "vitest";

import { synthesisCreateBody, synthesisDefaults, synthesisReady } from "./synthesis";

describe("synthesisDefaults", () => {
  it("prefills the project, the period window and the template filter", () => {
    const d = synthesisDefaults({ project: "p1", template: "weekly", community: "c1" }, { mode: "month", month: "2026-08" });
    expect(d).toEqual({ project: "p1", period_start: "2026-08-01", period_end: "2026-08-31", templates: ["weekly"], title: "" });
  });

  it("offers all three templates when none is filtered and prefers the hub's project", () => {
    const d = synthesisDefaults({ project: "p1" }, { mode: "year", year: "2026" }, "hub");
    expect(d.project).toBe("hub");
    expect(d.templates).toEqual(["weekly", "monthly", "activity"]);
    expect(d.period_start).toBe("2026-01-01");
  });
});

describe("synthesisCreateBody", () => {
  it("carries only the scope keys the digest reads, sorted templates, and drops a blank title", () => {
    const body = synthesisCreateBody(
      { project: "p1", period_start: "2026-08-01", period_end: "2026-09-30", templates: ["monthly", "weekly"], title: "  " },
      { community: "c1", state: "s1", report_state: "approved", week: "2026-W35" },
    );
    expect(body).toEqual({ project: "p1", period_start: "2026-08-01", period_end: "2026-09-30", scope: { templates: ["monthly", "weekly"], community: "c1", state: "s1" } });
  });

  it("keeps a real title", () => {
    const body = synthesisCreateBody({ project: "p1", period_start: "2026-08-01", period_end: "2026-08-31", templates: ["weekly"], title: " Q3 " }, {});
    expect(body.title).toBe("Q3");
  });
});

describe("synthesisReady", () => {
  it("needs a project, an ordered period and at least one template", () => {
    const base = { project: "p1", period_start: "2026-08-01", period_end: "2026-08-31", templates: ["weekly" as const], title: "" };
    expect(synthesisReady(base)).toBe(true);
    expect(synthesisReady({ ...base, project: "" })).toBe(false);
    expect(synthesisReady({ ...base, period_end: "2026-07-31" })).toBe(false);
    expect(synthesisReady({ ...base, templates: [] })).toBe(false);
  });
});
