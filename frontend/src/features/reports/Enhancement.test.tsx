import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ReportDetail } from "./api";
import { AcceptAllEnhancementsButton, planAcceptAll } from "./Enhancement";

const updateReport = vi.fn();
vi.mock("./api", () => ({
  updateReport: (...args: unknown[]) => updateReport(...args),
  discardEnhancement: vi.fn(),
  draftAllSections: vi.fn(),
  queueEnhancement: vi.fn(),
  updateEnhancement: vi.fn(),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));

const open = { id: "f1", status: "open" };

function report(overrides: Partial<ReportDetail> = {}): ReportDetail {
  return {
    id: "r1",
    template: "activity",
    permissions: { can_edit: true, can_enhance: true },
    sections: [
      { key: "overview", label: "Overview", text: "Short." },
      { key: "brief", label: "Brief", text: "Short too." },
      { key: "results", label: "Results", text: "Ten compounds." },
      { key: "lessons", label: "Lessons", text: "Evening works." },
      { key: "challenges", label: "Challenges", text: "Locked doors." },
      { key: "unintended", label: "Unintended", text: "" },
    ],
    enhancement: {
      status: "partial",
      sections: {
        overview: { text: "A longer overview.", flags: [] },
        brief: { text: "A longer brief.", flags: [{ ...open }] },
        results: { text: "", flags: [], status: "failed", error: "timeout" },
        lessons: { text: "Evening works.", flags: [] },
        challenges: { text: "Doors were locked; we returned at dusk.", flags: [{ id: "f2", status: "resolved" }] },
        unintended: { text: "", flags: [] },
      },
    },
    ...overrides,
  } as unknown as ReportDetail;
}

function mount(detail: ReportDetail) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <AcceptAllEnhancementsButton report={detail} onChanged={vi.fn()} />
    </QueryClientProvider>,
  );
}

describe("planAcceptAll", () => {
  it("accepts the clean sections and says why the rest are left", () => {
    const plan = planAcceptAll(report());
    expect(plan.accept).toEqual({
      overview: { text: "A longer overview." },
      challenges: { text: "Doors were locked; we returned at dusk." },
    });
    expect(plan.skipped.map((s) => [s.key, s.reason])).toEqual([
      ["brief", "has an unresolved number"],
      ["results", "could not be enhanced"],
      ["unintended", "has no enhanced text"],
    ]);
  });
});

describe("AcceptAllEnhancementsButton", () => {
  beforeEach(() => {
    updateReport.mockReset();
    vi.spyOn(window, "confirm").mockReturnValue(true);
  });

  it("adopts every clean section in one save", async () => {
    updateReport.mockResolvedValue({ status: true, data: {} });
    mount(report());
    await userEvent.setup().click(screen.getByRole("button", { name: /accept all ai enhancements/i }));
    expect(updateReport).toHaveBeenCalledTimes(1);
    expect(updateReport).toHaveBeenCalledWith("activity", "r1", {
      sections: { overview: { text: "A longer overview." }, challenges: { text: "Doors were locked; we returned at dusk." } },
    });
  });

  it("is disabled when nothing is left to accept", () => {
    const detail = report();
    detail.enhancement!.sections = { lessons: { text: "Evening works.", flags: [] } };
    mount(detail);
    expect(screen.getByRole("button", { name: /accept all ai enhancements/i })).toBeDisabled();
  });

  it("is absent for a reader who cannot edit, or with no enhancement", () => {
    const { container } = mount(report({ permissions: { can_edit: false } } as Partial<ReportDetail>));
    expect(container).toBeEmptyDOMElement();
    const { container: none } = mount(report({ enhancement: {} } as Partial<ReportDetail>));
    expect(none).toBeEmptyDOMElement();
  });
});
