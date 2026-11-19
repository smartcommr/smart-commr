import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { MapCommunityDialog } from "./CommunitiesPage";

/**
 * The MOB-04 answers this dialog collects are **codes**, not prose.
 *
 * Accessibility was a free-text box here long after the mobile document coded the
 * field, so the same community could be "Hard to reach" on a handset and
 * "hard-to-reach" on the web, and the column could not be counted either way.
 * Road access and transport were not offered at all — they live in the `profile`
 * blob the mobile materializer fills, so a community mapped from the web simply
 * had no answer where one captured on a phone did.
 *
 * Two properties are worth pinning. Every choice submits the option-list **code**
 * rather than the label a reviewer read (W-SYS-013 — a relabel must never rewrite
 * data). And transport, being a checkbox group, must accumulate: two boxes ticked
 * inside one render window is the ordinary interaction, and a handler that builds
 * the next array from the render-time one drops the first tick silently.
 */
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const createCommunity = vi.fn();
vi.mock("./api", () => ({
  createCommunity: (...args: unknown[]) => createCommunity(...args),
  listCommunities: vi.fn(),
}));

const listOptionLists = vi.fn();
vi.mock("@/features/refdata/api", () => ({
  listOptionLists: () => listOptionLists(),
  listStates: () => Promise.resolve({ data: [{ id: "state-1", name_en: "Kano", name_ha: "" }] }),
  listLgas: () => Promise.resolve({ data: [{ id: "lga-1", name_en: "Nassarawa", name_ha: "" }] }),
  listWards: () => Promise.resolve({ data: [{ id: "ward-1", name_en: "Gama", name_ha: "" }] }),
}));

const item = (code: string, label: string, sort_order: number) => ({
  id: `item-${code}`,
  code,
  label_en: label,
  label_ha: "",
  sort_order,
  active: true,
  is_system: false,
});

const LISTS = [
  { id: "l-1", code: "accessibility_status", name: "Accessibility", items: [item("hard_to_reach", "Hard to reach", 1), item("easy_access", "Easy access", 2)] },
  { id: "l-2", code: "security_situation", name: "Security", items: [item("stable", "Stable", 1)] },
  { id: "l-3", code: "yes_no", name: "Yes/No", items: [item("yes", "Yes", 1), item("no", "No", 2)] },
  { id: "l-4", code: "transport_type", name: "Transport", items: [item("walk", "Walk", 1), item("motorcycle", "Motorcycle", 2), item("boat", "Boat", 3)] },
];

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MapCommunityDialog projectId="project-1" open onOpenChange={vi.fn()} />
    </QueryClientProvider>,
  );
}

type User = ReturnType<typeof userEvent.setup>;

async function pick(user: User, field: string, option: string) {
  await user.click(await screen.findByRole("combobox", { name: field }));
  await user.click(await screen.findByRole("option", { name: option }));
}

/** Everything the submit button waits on — a ward and a name — and nothing else. */
async function fillRequired(user: User) {
  await pick(user, "State", "Kano");
  await pick(user, "LGA", "Nassarawa");
  await pick(user, "Ward", "Gama");
  await user.type(screen.getByLabelText("Community name"), "Unguwar Rimi");
}

describe("MapCommunityDialog", () => {
  beforeEach(() => {
    createCommunity.mockReset();
    createCommunity.mockResolvedValue({ status: true, message: "Community mapped." });
    listOptionLists.mockReset();
    listOptionLists.mockResolvedValue({ data: LISTS });
  });

  it("offers accessibility from its option list instead of a text box", async () => {
    const user = userEvent.setup();
    show();
    // A combobox, not a textbox — the regression this replaced.
    await pick(user, "Accessibility", "Hard to reach");
    expect(screen.getByRole("combobox", { name: "Accessibility" })).toHaveTextContent("Hard to reach");
  });

  it("offers road accessibility as yes/no", async () => {
    const user = userEvent.setup();
    show();
    await user.click(await screen.findByRole("combobox", { name: "Road accessibility" }));
    expect(await screen.findByRole("option", { name: "Yes" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "No" })).toBeInTheDocument();
  });

  it("keeps every transport box ticked, not just the last one", async () => {
    const user = userEvent.setup();
    show();
    await fillRequired(user);

    await user.click(await screen.findByRole("checkbox", { name: /Motorcycle/ }));
    await user.click(screen.getByRole("checkbox", { name: /Boat/ }));
    await user.click(screen.getByRole("button", { name: /Map community/ }));

    await waitFor(() => expect(createCommunity).toHaveBeenCalled());
    const [, body] = createCommunity.mock.calls[0];
    expect(body.profile.transport_means).toEqual(["motorcycle", "boat"]);
  });

  it("submits codes, never the labels a reviewer read", async () => {
    const user = userEvent.setup();
    show();
    await fillRequired(user);

    await pick(user, "Road accessibility", "Yes");
    await user.click(screen.getByRole("checkbox", { name: /Walk/ }));
    await user.click(screen.getByRole("button", { name: /Map community/ }));

    await waitFor(() => expect(createCommunity).toHaveBeenCalled());
    const [, body] = createCommunity.mock.calls[0];
    expect(body.profile).toEqual({ road_accessibility: "yes", transport_means: ["walk"] });
  });

  it("unticking a transport box removes only that one", async () => {
    const user = userEvent.setup();
    show();
    await fillRequired(user);

    await user.click(await screen.findByRole("checkbox", { name: /Motorcycle/ }));
    await user.click(screen.getByRole("checkbox", { name: /Boat/ }));
    await user.click(screen.getByRole("checkbox", { name: /Motorcycle/ }));
    await user.click(screen.getByRole("button", { name: /Map community/ }));

    await waitFor(() => expect(createCommunity).toHaveBeenCalled());
    expect(createCommunity.mock.calls[0][1].profile.transport_means).toEqual(["boat"]);
  });
});
