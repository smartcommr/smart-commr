import { describe, expect, it } from "vitest";

import { rollupChips } from "./api";

/**
 * The status roll-up is keyed by code, not by three fixed buckets.
 *
 * It used to be `{planned, ongoing, completed}` on both sides of the wire, mirroring
 * three hardcoded counters — so a status an admin added was accepted by every write
 * door and then silently dropped from the chips, and the chips added up to fewer rows
 * than the tracker held (W-SYS-013).
 */
describe("rollupChips", () => {
  it("renders a status the release never knew about", () => {
    const chips = rollupChips({ planned: 1, ongoing: 2, blocked: 3 }, { planned: "Planned", ongoing: "Ongoing", blocked: "Blocked" });

    expect(chips).toEqual([
      { label: "Planned", value: 1 },
      { label: "Ongoing", value: 2 },
      { label: "Blocked", value: 3 },
    ]);
  });

  it("keeps the server's order, which is the admin's order", () => {
    const chips = rollupChips({ ongoing: 0, planned: 0 }, { ongoing: "Ongoing", planned: "Planned" });

    expect(chips.map((c) => c.label)).toEqual(["Ongoing", "Planned"]);
  });

  it("names a retired code rather than dropping its count", () => {
    // `useOptionLabels` includes inactive items for exactly this reason: a status no
    // longer offered can still be held by a row, and the total must still add up.
    const chips = rollupChips({ planned: 1, shelved: 2 }, { planned: "Planned", shelved: "Shelved" });

    expect(chips).toContainEqual({ label: "Shelved", value: 2 });
    expect(chips.reduce((n, c) => n + c.value, 0)).toBe(3);
  });

  it("falls back to the code when no label resolves, rather than showing nothing", () => {
    expect(rollupChips({ mystery: 4 })).toEqual([{ label: "mystery", value: 4 }]);
  });
});
