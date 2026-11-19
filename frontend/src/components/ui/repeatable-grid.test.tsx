import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { RepeatableGrid, type GridColumn } from "./repeatable-grid";

/**
 * The plan tools' spreadsheet (W-UI-004). Two things are worth pinning: the
 * keyboard contract (W-NFR-004 — every capture surface must be usable without a
 * mouse) and the row algebra, because add/duplicate/move/delete rebuild the array
 * the parent autosaves.
 */
const COLUMNS: GridColumn[] = [
  { key: "activity", header: "Activity" },
  { key: "budget", header: "Budget", type: "number" },
];

function setup(rows: Record<string, unknown>[] = [{ activity: "Advocacy visit", budget: 1000 }, { activity: "Town hall", budget: 2000 }]) {
  const onChange = vi.fn();
  render(<RepeatableGrid columns={COLUMNS} rows={rows} onChange={onChange} />);
  return { onChange };
}

const cell = (row: number, column: string) => document.querySelector<HTMLElement>(`[data-r="${row}"][data-c="${column}"]`)!;

describe("RepeatableGrid keyboard navigation", () => {
  it("moves down a column with ArrowDown and Enter, and up with ArrowUp", async () => {
    setup();
    const first = cell(0, "activity");
    first.focus();

    fireEvent.keyDown(first, { key: "ArrowDown" });
    expect(cell(1, "activity")).toHaveFocus();

    fireEvent.keyDown(cell(1, "activity"), { key: "ArrowUp" });
    expect(cell(0, "activity")).toHaveFocus();

    fireEvent.keyDown(cell(0, "activity"), { key: "Enter" });
    expect(cell(1, "activity")).toHaveFocus();
  });

  it("stops at the edges rather than wrapping", () => {
    setup();
    const last = cell(1, "budget");
    last.focus();
    fireEvent.keyDown(last, { key: "ArrowDown" });
    expect(last).toHaveFocus();

    const top = cell(0, "budget");
    top.focus();
    fireEvent.keyDown(top, { key: "ArrowUp" });
    expect(top).toHaveFocus();
  });

  it("reaches every cell by Tab alone", async () => {
    const user = userEvent.setup();
    setup([{ activity: "Advocacy visit", budget: 1000 }]);
    cell(0, "activity").focus();
    await user.tab();
    expect(cell(0, "budget")).toHaveFocus();
  });
});

describe("RepeatableGrid row algebra", () => {
  it("edits a cell without touching its neighbours", async () => {
    const user = userEvent.setup();
    const { onChange } = setup();
    await user.type(cell(0, "activity"), "!");
    expect(onChange).toHaveBeenLastCalledWith([
      { activity: "Advocacy visit!", budget: 1000 },
      { activity: "Town hall", budget: 2000 },
    ]);
  });

  it("adds, duplicates, moves and deletes rows", async () => {
    const user = userEvent.setup();
    const { onChange } = setup();

    await user.click(screen.getByRole("button", { name: /add row/i }));
    expect(onChange).toHaveBeenLastCalledWith([{ activity: "Advocacy visit", budget: 1000 }, { activity: "Town hall", budget: 2000 }, { activity: "", budget: "" }]);

    const rowActions = (index: number) => within(document.querySelectorAll("tbody tr")[index] as HTMLElement);
    await user.click(rowActions(0).getByRole("button", { name: /duplicate/i }));
    expect(onChange).toHaveBeenLastCalledWith([{ activity: "Advocacy visit", budget: 1000 }, { activity: "Advocacy visit", budget: 1000 }, { activity: "Town hall", budget: 2000 }]);

    await user.click(rowActions(1).getByRole("button", { name: /move up/i }));
    expect(onChange).toHaveBeenLastCalledWith([{ activity: "Town hall", budget: 2000 }, { activity: "Advocacy visit", budget: 1000 }]);

    await user.click(rowActions(0).getByRole("button", { name: /delete/i }));
    expect(onChange).toHaveBeenLastCalledWith([{ activity: "Town hall", budget: 2000 }]);
  });

  it("hides the row actions when the grid is fixed-cardinality (MOB-19)", () => {
    render(<RepeatableGrid columns={COLUMNS} rows={[{ activity: "Leadership", budget: 1 }]} onChange={vi.fn()} fixedRows />);
    expect(screen.queryByRole("button", { name: /add row/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /delete/i })).not.toBeInTheDocument();
    // …but the cells stay editable.
    expect(cell(0, "activity")).not.toHaveAttribute("readonly");
  });

  it("marks the offending cell when the server rejects a row", () => {
    render(
      <RepeatableGrid
        columns={COLUMNS}
        rows={[{ activity: "Advocacy visit", budget: -5 }]}
        onChange={vi.fn()}
        errors={[{ row: 0, column: "budget", message: "Budget cannot be negative." }]}
      />,
    );
    // The message rides on the cell itself (title + destructive ring), so the
    // error is addressed to the row and column that caused it, not to the form.
    expect(cell(0, "budget")).toHaveAttribute("title", "Budget cannot be negative.");
    expect(cell(0, "budget").className).toContain("ring-destructive/50");
    expect(cell(0, "activity")).not.toHaveAttribute("title", "Budget cannot be negative.");
  });

  it("shows the empty hint instead of a bare table", () => {
    render(<RepeatableGrid columns={COLUMNS} rows={[]} onChange={vi.fn()} emptyHint="No activities planned yet." />);
    expect(screen.getByText("No activities planned yet.")).toBeInTheDocument();
  });
});
