import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { OptionListsTab } from "./OptionListsTab";

/**
 * A reorder used to freeze the item table permanently.
 *
 * The drop kept its reordered snapshot in local state and read `snapshot ?? list.items`
 * forever after — nothing ever cleared it. So a supervisor who tidied the order of one
 * vocabulary found the Add button apparently dead for the rest of the session: the POST
 * returned 201 and the sidebar count climbed, but no row ever appeared. Selecting a
 * different vocabulary kept showing the first one's items, under the new one's heading.
 *
 * What these tests pin is that the snapshot is a *preview of one drop*, not a second
 * source of truth: it survives long enough to avoid a flash before the refetch, and
 * expires the moment the server sends anything back.
 */
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const listOptionLists = vi.fn();
const addOptionItem = vi.fn();
const reorderOptionItems = vi.fn();

vi.mock("./api", () => ({
  listOptionLists: () => listOptionLists(),
  addOptionItem: (...args: unknown[]) => addOptionItem(...args),
  reorderOptionItems: (...args: unknown[]) => reorderOptionItems(...args),
  createOptionList: vi.fn(),
  deleteOptionList: vi.fn(),
  updateOptionList: vi.fn(),
  deleteOptionItem: vi.fn(),
  setOptionItemActive: vi.fn(),
  updateOptionItem: vi.fn(),
}));

const item = (id: string, label: string, sort_order: number) => ({
  id,
  code: label.toUpperCase(),
  label_en: label,
  label_ha: "",
  sort_order,
  active: true,
  is_system: false,
  referenced_count: 0,
});

const list = (id: string, name: string, items: ReturnType<typeof item>[]) => ({
  id,
  code: name.toLowerCase(),
  name,
  description: "",
  allows_other_text: false,
  is_system: false,
  item_count: items.length,
  items,
});

const ACCESS = [item("i1", "Hard to reach", 0), item("i2", "Easy access", 1), item("i3", "Riverine", 2)];
const METHOD = [item("m1", "Meeting", 0), item("m2", "Memo", 1)];

/** The rows the table is currently rendering, top to bottom. */
const renderedRows = () =>
  screen
    .getAllByRole("row")
    .slice(1) // header
    .map((row) => row.querySelectorAll("td")[1].textContent);

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <OptionListsTab />
    </QueryClientProvider>,
  );
}

/** One HTML5 drag of `fromLabel`'s row onto `toLabel`'s. */
function dragRow(fromLabel: string, toLabel: string) {
  const rowFor = (label: string) => screen.getByText(label).closest("tr") as HTMLElement;
  fireEvent.dragStart(rowFor(fromLabel));
  fireEvent.dragOver(rowFor(toLabel));
  fireEvent.drop(rowFor(toLabel));
}

describe("OptionListsTab item table", () => {
  beforeEach(() => {
    listOptionLists.mockReset();
    addOptionItem.mockReset();
    reorderOptionItems.mockReset();
    listOptionLists.mockResolvedValue({ status: true, message: "ok", data: [list("l1", "Accessibility Status", ACCESS), list("l2", "Advocacy Method", METHOD)] });
    reorderOptionItems.mockResolvedValue({ status: true, message: "Reordered.", data: null });
    addOptionItem.mockResolvedValue({ status: true, message: "Option item added.", data: item("i4", "Newly added", 3) });
  });

  it("shows the new row after a reorder, instead of leaving the Add button looking dead", async () => {
    show();
    await screen.findByText("Hard to reach");

    dragRow("Hard to reach", "Riverine");
    await waitFor(() => expect(reorderOptionItems).toHaveBeenCalled());
    expect(renderedRows()).toEqual(["Easy access", "Riverine", "Hard to reach"]);

    // The server now returns the list with the item appended.
    const reordered = [ACCESS[1], ACCESS[2], ACCESS[0], item("i4", "Newly added", 3)];
    listOptionLists.mockResolvedValue({ status: true, message: "ok", data: [list("l1", "Accessibility Status", reordered), list("l2", "Advocacy Method", METHOD)] });

    await userEvent.type(screen.getByPlaceholderText(/New option label/i), "Newly added");
    await userEvent.click(screen.getByRole("button", { name: /^Add$/ }));

    expect(addOptionItem).toHaveBeenCalledWith("l1", { label_en: "Newly added" });
    await waitFor(() => expect(renderedRows()).toContain("Newly added"));
  });

  it("sends the Hausa label an admin typed, so an added option is readable on a handset", async () => {
    // The API and the model have always carried `label_ha`; this form never offered it,
    // so every option anyone added was English-only on a bilingual handset. It matters
    // more now that an option list is the validation truth for a coded field: what an
    // admin adds here reaches field workers (W-SYS-013).
    show();
    await screen.findByText("Hard to reach");

    await userEvent.type(screen.getByPlaceholderText(/New option label/i), "Blocked");
    await userEvent.type(screen.getByPlaceholderText(/Hausa label/i), "An toshe");
    await userEvent.click(screen.getByRole("button", { name: /^Add$/ }));

    expect(addOptionItem).toHaveBeenCalledWith("l1", { label_en: "Blocked", label_ha: "An toshe" });
  });

  it("omits a blank Hausa label rather than sending an empty one", async () => {
    show();
    await screen.findByText("Hard to reach");

    await userEvent.type(screen.getByPlaceholderText(/New option label/i), "Blocked");
    await userEvent.click(screen.getByRole("button", { name: /^Add$/ }));

    expect(addOptionItem).toHaveBeenCalledWith("l1", { label_en: "Blocked" });
  });

  it("shows the chosen vocabulary's own items after a reorder, not the previous one's", async () => {
    show();
    await screen.findByText("Hard to reach");

    dragRow("Hard to reach", "Riverine");
    await waitFor(() => expect(reorderOptionItems).toHaveBeenCalled());

    await userEvent.click(screen.getByRole("button", { name: /Advocacy Method/ }));

    await waitFor(() => expect(renderedRows()).toEqual(["Meeting", "Memo"]));
  });
});
