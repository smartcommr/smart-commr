import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { SheetPageRail, type SheetPage } from "./sheet-page-rail";

/**
 * The photograph half of a paper-sheet review, once the paper is a **bundle**.
 *
 * The real form behind phase 41 is 160 payees over sixteen continuation sheets, and
 * the reviewer's job is to compare a 160-row grid against the right one of those
 * sixteen images. Two properties decide whether that is possible at all:
 *
 *   * **the caller owns the selection.** The grid moves the rail — clicking row 137
 *     must bring up page 14 — so a rail that kept its own selection would leave
 *     somebody checking an account number against the wrong photograph. That is the
 *     one failure this screen exists to prevent, so it is pinned here rather than
 *     left to a comment;
 *   * **the last page cannot be deleted.** A bundle with no photograph is an extract
 *     with no evidence; "this is not usable" is what rejection means, and it keeps a
 *     reason.
 */
vi.mock("@/features/media/FileDrop", () => ({
  FileDrop: ({ label, onUploaded }: { label: string; onUploaded: (media: { id: string }) => void }) => (
    <button type="button" onClick={() => onUploaded({ id: "media-new" })}>
      {label}
    </button>
  ),
}));

const page = (number: number, over: Partial<SheetPage> = {}): SheetPage => ({
  id: `page-${number}`,
  page_number: number,
  state: "extracted",
  state_label: "Read",
  row_count: 10,
  error: "",
  source_image_url: `https://signed.example/page-${number}.jpg`,
  ...over,
});

describe("SheetPageRail", () => {
  it("shows the page the caller selected, not one of its own choosing", () => {
    render(<SheetPageRail pages={[page(1), page(2), page(3)]} activePage="page-3" imageAlt="Sheet" />);

    // The image on screen is page 3's, because that is the row the reviewer is on.
    expect(screen.getByAltText("Sheet, page 3")).toHaveAttribute("src", "https://signed.example/page-3.jpg");
    expect(screen.queryByAltText("Sheet, page 1")).not.toBeInTheDocument();
    expect(screen.getByText("page 3 of 3")).toBeInTheDocument();
  });

  it("falls back to the first page when the caller names none", () => {
    render(<SheetPageRail pages={[page(1), page(2)]} imageAlt="Sheet" />);

    expect(screen.getByAltText("Sheet, page 1")).toBeInTheDocument();
  });

  it("reports a page change upwards rather than switching on its own", async () => {
    const onActivePageChange = vi.fn();
    render(<SheetPageRail pages={[page(1), page(2)]} activePage="page-1" onActivePageChange={onActivePageChange} imageAlt="Sheet" />);

    await userEvent.click(screen.getByRole("button", { name: /p2/ }));

    expect(onActivePageChange).toHaveBeenCalledWith("page-2");
    // And it did *not* move itself: the caller decides, so the grid and the image can
    // never drift apart.
    expect(screen.getByAltText("Sheet, page 1")).toBeInTheDocument();
  });

  it("offers no delete when the bundle is down to one page", () => {
    const onRemovePage = vi.fn();
    const { rerender } = render(<SheetPageRail pages={[page(1), page(2)]} activePage="page-1" onRemovePage={onRemovePage} imageAlt="Sheet" />);
    expect(screen.getByRole("button", { name: "Remove page 1" })).toBeInTheDocument();

    rerender(<SheetPageRail pages={[page(1)]} activePage="page-1" onRemovePage={onRemovePage} imageAlt="Sheet" />);
    expect(screen.queryByRole("button", { name: "Remove page 1" })).not.toBeInTheDocument();
  });

  it("hands over added pages in one batch rather than one request each", async () => {
    const onAddPages = vi.fn();
    render(<SheetPageRail pages={[page(1)]} activePage="page-1" onAddPages={onAddPages} imageAlt="Sheet" />);

    await userEvent.click(screen.getByRole("button", { name: "Add pages" }));
    await userEvent.click(screen.getByRole("button", { name: /Add 1 more/ }));
    // Two uploads staged, still nothing sent — a bundle of fifteen is one request.
    expect(onAddPages).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("button", { name: "Add 2 pages" }));
    expect(onAddPages).toHaveBeenCalledWith(["media-new", "media-new"]);
  });

  it("says which page failed, so a bundle of sixteen is actionable", () => {
    render(<SheetPageRail pages={[page(1), page(2, { state: "failed", state_label: "Extraction failed", row_count: 0, error: "The right column is out of frame." })]} activePage="page-2" imageAlt="Sheet" />);

    expect(screen.getByText("The right column is out of frame.")).toBeInTheDocument();
    expect(screen.getByText("Extraction failed")).toBeInTheDocument();
  });

  it("says so plainly when there is no photograph at all", () => {
    render(<SheetPageRail pages={[]} imageAlt="Sheet" />);

    expect(screen.getByText("This sheet has no photograph.")).toBeInTheDocument();
  });
});
