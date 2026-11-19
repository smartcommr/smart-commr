import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { RegistriesTab } from "./RegistriesTab";

/** Phase 54: registry entries are editable, and Delete now asks first. */
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const listRegistry = vi.fn();
const updateRegistryEntry = vi.fn();
const deleteRegistryEntry = vi.fn();

vi.mock("./api", () => ({
  listRegistry: (...a: unknown[]) => listRegistry(...a),
  createRegistryEntry: vi.fn(),
  updateRegistryEntry: (...a: unknown[]) => updateRegistryEntry(...a),
  deleteRegistryEntry: (...a: unknown[]) => deleteRegistryEntry(...a),
  setRegistryActive: vi.fn(),
  downloadRegistryImportTemplate: vi.fn(),
  importRegistryFile: vi.fn(),
  listStates: vi.fn(async () => ({ status: true, message: "", data: [] })),
  listLgas: vi.fn(async () => ({ status: true, message: "", data: [] })),
  listWards: vi.fn(async () => ({ status: true, message: "", data: [] })),
}));

const entry = { id: "ra1", code: "CAC", name_en: "Corporate Affairs", name_ha: "", acronym: "CAC", active: true, sort_order: 0, is_system: false, referenced_count: 0 };
const ok = <T,>(data: T) => ({ status: true, message: "", data });

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <RegistriesTab />
    </QueryClientProvider>,
  );
}

describe("RegistriesTab row actions", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    listRegistry.mockResolvedValue(ok([entry]));
  });

  it("edits an entry's acronym", async () => {
    const user = userEvent.setup();
    updateRegistryEntry.mockResolvedValue(ok(entry));
    show();
    await user.click(await screen.findByRole("button", { name: "Actions for Corporate Affairs" }));
    await user.click(await screen.findByRole("menuitem", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    const acronym = within(dialog).getByLabelText("Acronym");
    await user.clear(acronym);
    await user.type(acronym, "CAC-NG");
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));
    await waitFor(() =>
      expect(updateRegistryEntry).toHaveBeenCalledWith("regulatory-authorities", "ra1", expect.objectContaining({ acronym: "CAC-NG", name_en: "Corporate Affairs" })),
    );
  });

  it("confirms before deleting, and Cancel deletes nothing", async () => {
    const user = userEvent.setup();
    deleteRegistryEntry.mockResolvedValue(ok(null));
    show();
    await user.click(await screen.findByRole("button", { name: "Actions for Corporate Affairs" }));
    await user.click(await screen.findByRole("menuitem", { name: "Delete" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancel" }));
    expect(deleteRegistryEntry).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Actions for Corporate Affairs" }));
    await user.click(await screen.findByRole("menuitem", { name: "Delete" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteRegistryEntry).toHaveBeenCalledWith("regulatory-authorities", "ra1"));
  });
});
