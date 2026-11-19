import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { pushIndicatorsNow, type IndicatorPushOverview } from "./api";
import { IndicatorsPanel } from "./IntegrationsPage";

const toastSuccess = vi.fn();
vi.mock("sonner", () => ({ toast: { success: (...args: unknown[]) => toastSuccess(...args), error: vi.fn() } }));

let overview: IndicatorPushOverview;
vi.mock("./api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./api")>();
  return {
    ...actual,
    getIndicatorPush: vi.fn(async () => ({ status: true, message: "", data: overview })),
    pushIndicatorsNow: vi.fn(async () => ({ status: true, message: "", data: { snapshot_id: "snap-1", periods: ["202610", "202609"], count: 42, deliveries: ["d-1"] } })),
  };
});

function makeOverview(subscribers: IndicatorPushOverview["subscribers"]): IndicatorPushOverview {
  return {
    event: "indicators.snapshot",
    subscribers,
    periods: ["202610", "202609"],
    next_run_at: "2026-10-27T02:00:00+01:00",
    last_delivery: null,
    documentation: "docs/dhis2-indicator-push.md",
    catalogue: [
      {
        code: "CMR-IND-15",
        number: 15,
        component: "Mobilization",
        name: "Number of stakeholders identified",
        definition: "",
        source_tool: "MOB-05 Stakeholder Mapping",
        disaggregation: "State / LGA / Project / Male, Female",
        categories: "sex",
        aggregation: "sum",
        status: "available",
        emitted: true,
        note: "",
      },
      {
        code: "CMR-IND-12",
        number: 12,
        component: "Mobilization",
        name: "Prevailing source of food in the community",
        definition: "",
        source_tool: "Community Assessment",
        disaggregation: "State / LGA / Project / Main food list",
        categories: "food_sources",
        aggregation: "distinct",
        status: "gap",
        emitted: false,
        note: "",
      },
    ],
  };
}

function renderPanel(onViewDeliveries = vi.fn()) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <IndicatorsPanel onViewDeliveries={onViewDeliveries} />
    </QueryClientProvider>,
  );
}

describe("IndicatorsPanel", () => {
  beforeEach(() => {
    toastSuccess.mockClear();
    vi.mocked(pushIndicatorsNow).mockClear();
  });

  it("lists the catalogue and flags indicators the tools do not capture yet", async () => {
    overview = makeOverview([{ id: "w-1", name: "DHIS2 middleware", url: "http://dhis2-middleware.commr.internal:8000/hooks/commr" }]);
    renderPanel();
    await waitFor(() => expect(screen.getByText("CMR-IND-15")).toBeInTheDocument());
    expect(screen.getByText("not captured")).toBeInTheDocument();
    expect(screen.getByText("DHIS2 middleware")).toBeInTheDocument();
  });

  it("pushes on demand and says what was queued", async () => {
    overview = makeOverview([{ id: "w-1", name: "DHIS2 middleware", url: "http://dhis2-middleware.commr.internal:8000/hooks/commr" }]);
    renderPanel();
    const button = await screen.findByRole("button", { name: /push indicators now/i });
    expect(button).toBeEnabled();
    fireEvent.click(button);
    await waitFor(() => expect(pushIndicatorsNow).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(toastSuccess).toHaveBeenCalled());
    expect(toastSuccess.mock.calls[0][0]).toBe("Snapshot of 42 values queued to 1 webhook.");
  });

  it("cannot push when no webhook subscribes", async () => {
    overview = makeOverview([]);
    renderPanel();
    const button = await screen.findByRole("button", { name: /push indicators now/i });
    expect(button).toBeDisabled();
    expect(screen.getByText(/register one on the Webhooks tab/i)).toBeInTheDocument();
  });
});
