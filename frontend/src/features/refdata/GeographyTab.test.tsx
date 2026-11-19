import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { GeographyTab } from "./GeographyTab";

/**
 * Phase 54: every geo node has Edit / Deactivate / Delete. Delete is a hard delete,
 * so it is confirmed, and it is only offered for a node nothing references — a
 * referenced one says how many records use it and points at Deactivate.
 */
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const listStates = vi.fn();
const listLgas = vi.fn();
const updateGeoNode = vi.fn();
const deleteGeoNode = vi.fn();
const setGeoActive = vi.fn();

vi.mock("./api", () => ({
  listStates: () => listStates(),
  listLgas: (...a: unknown[]) => listLgas(...a),
  listWards: vi.fn(async () => ({ status: true, message: "", data: [] })),
  listSettlements: vi.fn(async () => ({ status: true, message: "", data: [] })),
  createWard: vi.fn(),
  createSettlement: vi.fn(),
  downloadGeoImportTemplate: vi.fn(),
  importGeoFile: vi.fn(),
  updateGeoNode: (...a: unknown[]) => updateGeoNode(...a),
  deleteGeoNode: (...a: unknown[]) => deleteGeoNode(...a),
  setGeoActive: (...a: unknown[]) => setGeoActive(...a),
}));

const node = (id: string, name: string, referenced_count = 0, extra = {}) => ({
  id,
  code: id.toUpperCase(),
  name_en: name,
  name_ha: "",
  active: true,
  sort_order: 0,
  is_system: false,
  referenced_count,
  ...extra,
});

const ok = <T,>(data: T) => ({ status: true, message: "", data });

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <GeographyTab />
    </QueryClientProvider>,
  );
}

async function openMenu(user: ReturnType<typeof userEvent.setup>, name: string) {
  await user.click(await screen.findByRole("button", { name: `Actions for ${name}` }));
}

describe("GeographyTab row actions", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    listStates.mockResolvedValue(ok([node("kano", "Kano", 3), node("empty", "Emptyland", 0)]));
    listLgas.mockResolvedValue(ok([]));
  });

  it("renames a node through the edit dialog, keeping the code read-only", async () => {
    const user = userEvent.setup();
    updateGeoNode.mockResolvedValue(ok(node("kano", "Kano State")));
    show();
    await openMenu(user, "Kano");
    await user.click(await screen.findByRole("menuitem", { name: "Edit" }));

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByLabelText("Code")).toHaveProperty("readOnly", true);
    const name = within(dialog).getByLabelText("Name (English)");
    await user.clear(name);
    await user.type(name, "Kano State");
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));

    await waitFor(() => expect(updateGeoNode).toHaveBeenCalledWith("states", "kano", expect.objectContaining({ name_en: "Kano State" })));
  });

  it("does not offer Delete for a referenced node", async () => {
    const user = userEvent.setup();
    show();
    await openMenu(user, "Kano");
    const item = await screen.findByRole("menuitem", { name: /in use by 3 records/ });
    expect(item).toHaveAttribute("data-disabled");
    expect(screen.queryByRole("menuitem", { name: "Delete" })).toBeNull();
  });

  it("deletes an unreferenced node only after confirming", async () => {
    const user = userEvent.setup();
    deleteGeoNode.mockResolvedValue(ok(null));
    show();
    await openMenu(user, "Emptyland");
    await user.click(await screen.findByRole("menuitem", { name: "Delete" }));
    expect(deleteGeoNode).not.toHaveBeenCalled();

    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteGeoNode).toHaveBeenCalledWith("states", "empty"));
  });

  it("deactivates from the menu", async () => {
    const user = userEvent.setup();
    setGeoActive.mockResolvedValue(ok(node("kano", "Kano", 3, { active: false })));
    show();
    await openMenu(user, "Kano");
    await user.click(await screen.findByRole("menuitem", { name: "Deactivate" }));
    await waitFor(() => expect(setGeoActive).toHaveBeenCalledWith("states", "kano", false));
  });
});
