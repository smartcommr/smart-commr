import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { actionColumns, PLAN_OPTION_LISTS } from "@/features/plans/columns";

import { choicesOf, useOptionLabels, useOptionSets } from "./useOptionItems";

/**
 * The vocabularies come from reference data, not from the bundle.
 *
 * Fifty-five of the sixty admin-editable lists used to be module-level `const`
 * arrays, which is the whole reason an admin's edit "did not reflect": it needed a
 * redeploy, not a reload. These tests hold the conversion in place — a constant
 * quietly reintroduced would make them pass with the *wrong* options, so they assert
 * against what the API returned and never against a literal in the source.
 */
const listOptionLists = vi.fn();
vi.mock("./api", () => ({ listOptionLists: () => listOptionLists() }));

const LISTS = [
  {
    id: "l1",
    code: "plan_activity_status",
    name: "Activity status",
    is_system: false,
    closed: false,
    item_count: 4,
    items: [
      { id: "1", code: "planned", label_en: "Planned", label_ha: "", sort_order: 0, active: true, is_system: false, referenced_count: 0 },
      { id: "2", code: "ongoing", label_en: "Ongoing", label_ha: "", sort_order: 1, active: true, is_system: false, referenced_count: 0 },
      // The admin's addition — the case the bug report was about.
      { id: "3", code: "blocked", label_en: "Blocked", label_ha: "", sort_order: 2, active: true, is_system: false, referenced_count: 0 },
      // A retired one: offered nowhere, but still needs a label.
      { id: "4", code: "shelved", label_en: "Shelved", label_ha: "", sort_order: 3, active: false, is_system: false, referenced_count: 0 },
    ],
  },
];

function Harness({ children }: { children: React.ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function Sets() {
  const sets = useOptionSets(PLAN_OPTION_LISTS).data ?? {};
  return <div data-testid="codes">{(sets.plan_activity_status ?? []).map((o) => o.value).join(",")}</div>;
}

function Labels() {
  const labels = useOptionLabels(["plan_activity_status"]).data ?? {};
  return <div data-testid="labels">{JSON.stringify(labels.plan_activity_status ?? {})}</div>;
}

describe("useOptionItems", () => {
  beforeEach(() => {
    listOptionLists.mockReset().mockResolvedValue({ status: true, data: LISTS });
  });

  it("offers an option the admin added after the release", async () => {
    render(
      <Harness>
        <Sets />
      </Harness>,
    );
    // `findByTestId` resolves on the *element*, which exists before the query does —
    // so wait for the content, or the assertion passes against an empty render.
    await waitFor(() => expect(screen.getByTestId("codes").textContent).toBe("planned,ongoing,blocked"));
  });

  it("never offers a retired option", async () => {
    render(
      <Harness>
        <Sets />
      </Harness>,
    );
    await waitFor(() => expect(screen.getByTestId("codes").textContent).toBeTruthy());
    expect(screen.getByTestId("codes").textContent).not.toContain("shelved");
  });

  it("still labels a retired option, so an older record does not read as a slug", async () => {
    render(
      <Harness>
        <Labels />
      </Harness>,
    );
    await waitFor(() => expect(screen.getByTestId("labels").textContent).not.toBe("{}"));
    const labels = JSON.parse(screen.getByTestId("labels").textContent ?? "{}");
    expect(labels.shelved).toBe("Shelved");
    expect(labels.blocked).toBe("Blocked");
  });

  it("filters retired items out of grid choices", () => {
    expect(choicesOf(LISTS[0].items).map((c) => c.value)).toEqual(["planned", "ongoing", "blocked"]);
  });
});

describe("plan grid columns", () => {
  it("take their coded options from reference data, not from a constant", () => {
    const sets = { plan_activity_status: [{ value: "blocked", label: "Blocked" }] };
    const status = actionColumns(sets).find((c) => c.key === "status");

    expect(status?.options).toEqual([{ value: "blocked", label: "Blocked" }]);
  });

  it("render an empty option set rather than a stale hardcoded one", () => {
    // The grid is gated on the query in PlansTab, so this state is not shown — but if
    // it ever were, an empty select is honest and a hardcoded fallback would not be.
    const status = actionColumns({}).find((c) => c.key === "status");
    expect(status?.options).toEqual([]);
  });
});
