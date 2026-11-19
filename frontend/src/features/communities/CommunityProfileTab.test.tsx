import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CommunityProfileTab } from "./CommunityProfileTab";

/**
 * The tab's job is to show what MOB-04 captured and hand it over as a document.
 * Two things are worth pinning: the blob fields the old Profile tab dropped on the
 * floor (structures, catchment, priority needs) and the two export formats, because
 * an export that throws with no message is how this class of bug reads in the wild.
 */
const toastError = vi.fn();
vi.mock("sonner", () => ({ toast: { error: (...args: unknown[]) => toastError(...args), success: vi.fn(), info: vi.fn() } }));

vi.mock("react-router-dom", () => ({ useParams: () => ({ communityId: "c1" }) }));

const hasPermission = vi.fn();
vi.mock("@/features/auth/context", () => ({ useAuth: () => ({ hasPermission: (p: string) => hasPermission(p) }) }));

const downloadCommunityProfile = vi.fn();
const getCommunity = vi.fn();
vi.mock("@/features/projects/api", () => ({
  getCommunity: (...args: unknown[]) => getCommunity(...args),
  downloadCommunityProfile: (...args: unknown[]) => downloadCommunityProfile(...args),
}));

const getCommunitySummary = vi.fn();
vi.mock("@/features/dashboard/api", () => ({ getCommunitySummary: (...args: unknown[]) => getCommunitySummary(...args) }));

const COMMUNITY = {
  id: "c1",
  project: "p1",
  settlement_name: "Kofar Wambai",
  state_name: "Kano",
  lga_name: "Dala",
  ward_name: "Kofar Mazugal",
  estimated_population: 4200,
  accessibility_status: "Hard to reach",
  security_situation: "Stable",
  geo_latitude: 12.0022,
  geo_longitude: 8.5919,
  geo_accuracy_m: 12,
  volunteer_count: 4,
  profile: {
    road_accessibility: "yes",
    transport_means: ["Motorbike", "Boat"],
    structures: [{ structure_type: "Health Facilities", description: "PHC Kofar Wambai", functional: true, location: "Town centre" }],
    nearby_communities: "Garu, Zango",
    priority_needs: { water_points: ["Boreholes"] },
  },
  influencers: [],
  organizations: [],
};

const SUMMARY = {
  community: "c1",
  stakeholders: { total: 12, by_quadrant: {} },
  resources: { total: 8, functional: 5, non_functional: 3 },
  needs: { assessed: true, prioritized: false },
  problems: { trees: 1, analyses: 2 },
  plans: { final: 3, total: 7 },
};

function renderTab() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <CommunityProfileTab />
    </QueryClientProvider>,
  );
}

describe("CommunityProfileTab", () => {
  beforeEach(() => {
    toastError.mockClear();
    downloadCommunityProfile.mockReset().mockResolvedValue(undefined);
    getCommunity.mockReset().mockResolvedValue({ status: true, data: COMMUNITY });
    getCommunitySummary.mockReset().mockResolvedValue({ status: true, data: SUMMARY });
    hasPermission.mockReset().mockReturnValue(true);
  });

  it("shows the MOB-04 fields the old Profile tab never rendered", async () => {
    renderTab();

    // The geo hierarchy — the page used to identify a community with no ward at all.
    expect(await screen.findByText("Kofar Mazugal")).toBeInTheDocument();
    expect(screen.getByText("Dala")).toBeInTheDocument();
    // …and the three blob fields.
    expect(screen.getByText("PHC Kofar Wambai")).toBeInTheDocument();
    expect(screen.getByText("Garu, Zango")).toBeInTheDocument();
    expect(screen.getByText("Water points")).toBeInTheDocument();
  });

  it("exports as PDF and as Word", async () => {
    renderTab();
    await screen.findByText("Kofar Mazugal");

    await userEvent.click(screen.getByRole("button", { name: /export/i }));
    await userEvent.click(await screen.findByText("Download as PDF"));
    expect(downloadCommunityProfile).toHaveBeenCalledWith("c1", "pdf");

    await userEvent.click(screen.getByRole("button", { name: /export/i }));
    await userEvent.click(await screen.findByText("Download as Word"));
    expect(downloadCommunityProfile).toHaveBeenCalledWith("c1", "docx");
  });

  it("reports a failed export instead of blinking a spinner", async () => {
    downloadCommunityProfile.mockRejectedValue(new Error("Export failed (500)"));
    renderTab();
    await screen.findByText("Kofar Mazugal");

    await userEvent.click(screen.getByRole("button", { name: /export/i }));
    await userEvent.click(await screen.findByText("Download as PDF"));

    expect(toastError).toHaveBeenCalledWith("Export failed (500)");
  });

  it("shows the roll-up chips when the session may see dashboards", async () => {
    renderTab();
    expect(await screen.findByText("3 of 7")).toBeInTheDocument();
    expect(screen.getByText("8 (5 functional)")).toBeInTheDocument();
  });

  it("never asks for the roll-up without view_dashboards", async () => {
    hasPermission.mockImplementation((p: string) => p !== "view_dashboards");
    renderTab();
    await screen.findByText("Kofar Mazugal");

    // W-UI-006: no strip offered, and no request that would have 403'd.
    expect(getCommunitySummary).not.toHaveBeenCalled();
    expect(screen.queryByText("3 of 7")).not.toBeInTheDocument();
  });
});
