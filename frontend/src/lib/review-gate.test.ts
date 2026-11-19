import { describe, expect, it } from "vitest";

import { bulkCheckable, checkedCount, rowsOnActivePage, type CheckableRow } from "./review-gate";

/**
 * The one rule a "check all" button may follow.
 *
 * The per-row visit gate is what makes assisted transcription safe (P-ADR-007) — the
 * failure it catches is a *confident* misread, which raises no flag at all. A bulk
 * button is the single affordance that can hollow that out, and it is one `filter` away
 * from doing so on either review screen.
 *
 * So the rule lives in one place and is pinned here: **a page, never the bundle.**
 */
const row = (id: string, page: string | null, visited: string | null = null): CheckableRow => ({
  row_id: id,
  page,
  visited_at: visited,
});

const none: ReadonlySet<string> = new Set<string>();

describe("bulkCheckable", () => {
  const bundle = [row("a", "p1"), row("b", "p1"), row("c", "p2"), row("d", "p2"), row("e", "p3")];

  it("never reaches past the page on screen", () => {
    // The assertion the whole file exists for. Looking at page 1 of three, a reviewer
    // may vouch for page 1 — not for the pages they have not opened.
    const clearable = bulkCheckable(bundle, { activePage: "p1", pageCount: 3, checked: none });

    expect(clearable.map((r) => r.row_id)).toEqual(["a", "b"]);
  });

  it("moves with the reviewer as they page through", () => {
    expect(bulkCheckable(bundle, { activePage: "p2", pageCount: 3, checked: none }).map((r) => r.row_id)).toEqual(["c", "d"]);
    expect(bulkCheckable(bundle, { activePage: "p3", pageCount: 3, checked: none }).map((r) => r.row_id)).toEqual(["e"]);
  });

  it("skips rows the server already recorded a visit for", () => {
    const partly = [row("a", "p1", "2026-09-14T09:00:00Z"), row("b", "p1")];

    expect(bulkCheckable(partly, { activePage: "p1", pageCount: 2, checked: none }).map((r) => r.row_id)).toEqual(["b"]);
  });

  it("skips rows ticked in this session but not yet saved", () => {
    const clearable = bulkCheckable(bundle, { activePage: "p1", pageCount: 3, checked: new Set(["a"]) });

    expect(clearable.map((r) => r.row_id)).toEqual(["b"]);
  });

  it("is empty when the page is done, so the button can hide itself", () => {
    // A control that clears nothing is a lie about what pressing it does.
    const clearable = bulkCheckable(bundle, { activePage: "p1", pageCount: 3, checked: new Set(["a", "b"]) });

    expect(clearable).toEqual([]);
  });

  it("treats a single-page sheet as its one page", () => {
    // Not a page filter: an extract parked before bundles existed has `page: null` on
    // every row, and scoping to a null activePage would clear nothing at all.
    const single = [row("a", null), row("b", null)];

    expect(bulkCheckable(single, { activePage: null, pageCount: 1, checked: none }).map((r) => r.row_id)).toEqual(["a", "b"]);
  });
});

describe("rowsOnActivePage", () => {
  it("returns the whole sheet when there is only one page", () => {
    const single = [row("a", "p1"), row("b", "p1")];

    expect(rowsOnActivePage(single, { activePage: "p1", pageCount: 1, checked: none })).toHaveLength(2);
  });

  it("returns nothing for a page that holds no rows — the model gave up on it", () => {
    const bundle = [row("a", "p1"), row("b", "p1")];

    expect(rowsOnActivePage(bundle, { activePage: "p2", pageCount: 2, checked: none })).toEqual([]);
  });
});

describe("checkedCount", () => {
  it("counts the whole bundle, not the page — progress is about the sheet", () => {
    const bundle = [row("a", "p1", "2026-09-14T09:00:00Z"), row("b", "p1"), row("c", "p2")];

    expect(checkedCount(bundle, new Set(["c"]))).toBe(2);
    expect(checkedCount(bundle, none)).toBe(1);
  });
});
