import { describe, expect, it } from "vitest";

import { anchorIsComplete, anchorPatch } from "./ActivityAnchorFields";
import { ACTIVITY_SOURCE_LABEL, PLANNED_SOURCES, type ActivitySource } from "./api";

/**
 * The client half of the activity anchor's rule (W-MON-04-040).
 *
 * `resolve_activity_anchor` enforces this on the server; the form mirrors it so the
 * Save button is disabled rather than the request refused — a worker should not learn
 * they had to pick a plan row by having their capture bounced.
 */
describe("anchorIsComplete", () => {
  it("needs a plan row for either planned source", () => {
    expect(anchorIsComplete("action_plan", "")).toBe(false);
    expect(anchorIsComplete("transition_roadmap", "")).toBe(false);
    expect(anchorIsComplete("action_plan", "row-1")).toBe(true);
    expect(anchorIsComplete("transition_roadmap", "row-1")).toBe(true);
  });

  it("needs nothing for an unplanned activity", () => {
    expect(anchorIsComplete("unplanned", "")).toBe(true);
  });
});

describe("the activity source vocabulary", () => {
  it("is the option list's three codes, in its order", () => {
    // The same list the handset renders (`report_activity_source`) and the same three
    // values the server stores, so a code cannot mean one thing on one screen.
    expect(Object.keys(ACTIVITY_SOURCE_LABEL)).toEqual(["action_plan", "transition_roadmap", "unplanned"]);
  });

  it("names a plan for exactly the two sources that have one", () => {
    const planned: ActivitySource[] = ["action_plan", "transition_roadmap"];

    expect(PLANNED_SOURCES).toEqual(planned);
    expect(PLANNED_SOURCES).not.toContain("unplanned");
  });

  it("labels each source for a reader rather than by its code", () => {
    expect(ACTIVITY_SOURCE_LABEL.action_plan).toBe("Action Plan");
    expect(ACTIVITY_SOURCE_LABEL.transition_roadmap).toBe("Transition Road Map");
    expect(ACTIVITY_SOURCE_LABEL.unplanned).toBe("Unplanned activity");
  });
});

describe("anchorPatch", () => {
  it("drops the keys the picker did not send", () => {
    // The trap this exists for: `{...prev, ...next}` writes `undefined` over the
    // field the picker was not talking about, and the one it would most often erase
    // is the title the worker typed.
    expect(anchorPatch({ rowId: "row-1" })).toEqual({ rowId: "row-1" });
    expect(anchorPatch({ source: "unplanned", rowId: "" })).toEqual({ source: "unplanned", rowId: "" });
  });

  it("keeps a deliberately empty row id, which is a value and not an absence", () => {
    expect("rowId" in anchorPatch({ rowId: "" })).toBe(true);
  });

  it("passes the title through when a plan row filled it in", () => {
    expect(anchorPatch({ rowId: "row-1", title: "Household drive" })).toEqual({ rowId: "row-1", title: "Household drive" });
  });
});
