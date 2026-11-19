import { describe, expect, it } from "vitest";

import { extractIsSettling } from "./api";
import { extractIsSettling as paymentIsSettling } from "../payments/api";

/**
 * `uploaded` and `extracting` are **different states**, and treating them as one cost
 * a reviewer a working day.
 *
 * Before a handset could park a sheet, the only way to make an extract was to upload
 * and queue in one call, so `uploaded` existed for the instant in between — and a
 * screen that said "the model is transcribing" for it was telling the truth. Since
 * `park`, `uploaded` means a sheet handed in from a phone with **no job behind it at
 * all**, waiting for somebody to start it.
 *
 * The review screen kept the old reading and, with no digitize button wired on the
 * web, a parked sheet showed "this can take a few minutes" for twelve hours over a
 * transcription that was never started. The screen's copy is pinned by the widget
 * layer; what is pinned here is the other half of the same confusion — polling.
 */
describe("extractIsSettling", () => {
  const page = (state: string) => ({ id: "p1", page_number: 1, state, state_label: "", row_count: 0, error: "", source_image_url: "" });

  it("is false for a parked sheet, which nothing will change on its own", () => {
    // The bug this file exists for. A parked sheet has no job, so a poll can only ever
    // return the same row — every two seconds, for as long as the dialog is open.
    expect(extractIsSettling({ state: "uploaded", pages: [page("uploaded")] })).toBe(false);
    expect(paymentIsSettling({ state: "uploaded", pages: [page("uploaded")] })).toBe(false);
  });

  it("is true while the model is actually reading", () => {
    expect(extractIsSettling({ state: "extracting", pages: [page("extracting")] })).toBe(true);
    expect(paymentIsSettling({ state: "extracting", pages: [page("extracting")] })).toBe(true);
  });

  it("is true for a late page being read under a bundle that is already reviewable", () => {
    // Phase 41: a bundle that gained a sixteenth page stays `ready_for_review` while
    // that page reads, deliberately, so the reviewer is not thrown out of the fifteen
    // they are part-way through. Watching only the bundle's own state would miss the
    // new rows landing.
    expect(extractIsSettling({ state: "ready_for_review", pages: [page("extracted"), page("extracting")] })).toBe(true);
    expect(paymentIsSettling({ state: "ready_for_review", pages: [page("extracted"), page("extracting")] })).toBe(true);
  });

  it("is false once every page has landed, and for the terminal states", () => {
    expect(extractIsSettling({ state: "ready_for_review", pages: [page("extracted")] })).toBe(false);
    expect(extractIsSettling({ state: "committed", pages: [page("extracted")] })).toBe(false);
    expect(extractIsSettling({ state: "failed", pages: [page("failed")] })).toBe(false);
    expect(extractIsSettling(null)).toBe(false);
    expect(extractIsSettling(undefined)).toBe(false);
  });

  it("does not poll a bundle whose only unread page is one nobody has started", () => {
    // A page added to a parked bundle but not yet sent for reading is `uploaded`, not
    // `extracting` — the same distinction one level down.
    expect(extractIsSettling({ state: "uploaded", pages: [page("extracted"), page("uploaded")] })).toBe(false);
  });
});
