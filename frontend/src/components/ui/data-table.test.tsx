import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { DataTable, type Column } from "./data-table";

/**
 * Every list view in the platform renders through this one component, so its
 * four states (loading, error, empty, rows) are the four states every list view
 * has. A list that silently shows "No records." when the request actually failed
 * is the failure mode worth pinning.
 */
interface Row {
  id: string;
  name: string;
}

const COLUMNS: Column<Row>[] = [
  { key: "name", header: "Name" },
  { key: "actions", header: "", render: (r) => <button type="button">Edit {r.name}</button> },
];

const ROWS: Row[] = [
  { id: "1", name: "Unguwar Rimi" },
  { id: "2", name: "Gwarzo" },
];

describe("DataTable", () => {
  it("renders headers and rows, using the custom renderer where given", () => {
    render(<DataTable columns={COLUMNS} rows={ROWS} />);
    expect(screen.getByRole("columnheader", { name: "Name" })).toBeInTheDocument();
    expect(screen.getByText("Unguwar Rimi")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Edit Gwarzo" })).toBeInTheDocument();
  });

  it("shows skeletons while loading, not the empty message", () => {
    render(<DataTable columns={COLUMNS} rows={[]} loading empty="No communities yet." />);
    expect(screen.queryByText("No communities yet.")).not.toBeInTheDocument();
  });

  it("distinguishes a failed load from an empty one, and offers a retry", async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    render(<DataTable columns={COLUMNS} rows={[]} error="We couldn't load communities." onRetry={onRetry} empty="No communities yet." />);

    expect(screen.getByText("We couldn't load communities.")).toBeInTheDocument();
    expect(screen.queryByText("No communities yet.")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /try again|retry/i }));
    expect(onRetry).toHaveBeenCalledOnce();
  });

  it("shows the empty message when the load genuinely returned nothing", () => {
    render(<DataTable columns={COLUMNS} rows={[]} empty="No communities yet." />);
    expect(screen.getByText("No communities yet.")).toBeInTheDocument();
  });

  it("makes rows keyboard-activatable when they are clickable (W-NFR-004)", async () => {
    const user = userEvent.setup();
    const onRowClick = vi.fn();
    render(<DataTable columns={COLUMNS} rows={ROWS} onRowClick={onRowClick} />);

    await user.tab();
    await user.keyboard("{Enter}");
    expect(onRowClick).toHaveBeenCalledWith(ROWS[0]);
  });

  // --- selection (W-REP-010 bulk export) ----------------------------------- //
  it("renders no checkboxes unless selection is requested", () => {
    render(<DataTable columns={COLUMNS} rows={ROWS} />);
    expect(screen.queryAllByRole("checkbox")).toHaveLength(0);
  });

  it("selects a row without firing the row click", async () => {
    const user = userEvent.setup();
    const onRowClick = vi.fn();
    const onSelectionChange = vi.fn();
    render(<DataTable columns={COLUMNS} rows={ROWS} onRowClick={onRowClick} selectable selectedIds={[]} onSelectionChange={onSelectionChange} selectionLabel={(r) => `Select ${r.name}`} />);

    await user.click(screen.getByRole("checkbox", { name: "Select Unguwar Rimi" }));
    expect(onSelectionChange).toHaveBeenCalledWith(["1"]);
    expect(onRowClick).not.toHaveBeenCalled();
  });

  it("selects all rows on the page while keeping ids that are not on it", async () => {
    const user = userEvent.setup();
    const onSelectionChange = vi.fn();
    render(<DataTable columns={COLUMNS} rows={ROWS} selectable selectedIds={["zz"]} onSelectionChange={onSelectionChange} />);

    await user.click(screen.getByRole("checkbox", { name: /select all rows/i }));
    expect(onSelectionChange).toHaveBeenCalledWith(["zz", "1", "2"]);
  });

  it("shows a mixed header when only some rows are selected, and clears just this page when all are", async () => {
    const user = userEvent.setup();
    const onSelectionChange = vi.fn();
    const { rerender } = render(<DataTable columns={COLUMNS} rows={ROWS} selectable selectedIds={["1"]} onSelectionChange={onSelectionChange} />);
    expect(screen.getByRole("checkbox", { name: /select all rows/i })).toHaveAttribute("aria-checked", "mixed");

    rerender(<DataTable columns={COLUMNS} rows={ROWS} selectable selectedIds={["zz", "1", "2"]} onSelectionChange={onSelectionChange} />);
    await user.click(screen.getByRole("checkbox", { name: /select all rows/i }));
    expect(onSelectionChange).toHaveBeenCalledWith(["zz"]);
  });
});
