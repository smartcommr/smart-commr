import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { TallyReport } from "./api";
import { TallyReportPanel } from "./TallyReportPanel";

/**
 * The report is a read of approved tallies over a filter that lives in the URL, and
 * its Excel is the SAME filter through `downloadBinary` — a plain link would send no
 * bearer token and 401 (W-SYS-001). These pin: the URL filter reaches the API and
 * the export path; the paper blocks render from the summary; an empty scope says so.
 */
const getTallyReport = vi.fn();
const getTallyReportFilters = vi.fn();
vi.mock("./api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./api")>();
  return {
    ...actual,
    getTallyReport: (...args: unknown[]) => getTallyReport(...args),
    getTallyReportFilters: (...args: unknown[]) => getTallyReportFilters(...args),
  };
});
vi.mock("@/features/refdata/api", () => ({
  listStates: vi.fn().mockResolvedValue({ status: true, data: [{ id: "s1", code: "KN", name_en: "Kano", name_ha: "", active: true, sort_order: 0 }] }),
  listLgas: vi.fn().mockResolvedValue({ status: true, data: [] }),
  listWards: vi.fn().mockResolvedValue({ status: true, data: [] }),
}));
const downloadBinary = vi.fn();
vi.mock("@/lib/api/download", () => ({ downloadBinary: (...args: unknown[]) => downloadBinary(...args) }));
vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn(), info: vi.fn() } }));

const kind = (households: number, children: number, resolved = 0) => ({ households, children, resolved_households: resolved, resolved_children: resolved ? children : 0, pending_households: households - resolved });

const report: TallyReport = {
  scope: { project: "p1", team_code: "T-01", states: ["Kano"], lgas: ["Dala"], wards: ["Gwammaja"], settlements: ["Rimi"], teams: ["T-01"], workers: ["A. Bello"], date_from: "2026-09-18", date_to: "2026-09-19", tally_count: 2, approved_only: true },
  summary: {
    households_visited: 7,
    children_u5: 17,
    children_immunized: 14,
    coverage_rate: 0.8235,
    out_of_house_total: 24,
    zero_dose_total: 2,
    zero_dose_0_11: 1,
    zero_dose_12_59: 1,
    children_absent: 2,
    children_noncompliant: 1,
    sites_visited: 4,
    afp_cases_seen: 2,
    guinea_worm_reports: 1,
    supervisor_visits: 2,
    marks_by_site: [
      { site_type: "motor_park", label: "Motor park", children_immunized: 7 },
      { site_type: "school", label: "School", children_immunized: 17 },
    ],
    vaccine_accountability: [{ vaccine: "nopv2", label: "nOPV2", vials_received: 16, vials_used: 10, vials_returned: 4, balance: 2, ok: true }],
    revisit: { identified: 2, revisited_resolved: 1, pending: 1 },
    revisit_by_kind: { child_absent: kind(1, 2, 1), noncompliance: kind(1, 1) },
    sign_offs_by_role: { team_supervisor: 1 },
  },
  tallies: [
    {
      id: "t1",
      dip_day: "d1",
      implementation_date: "2026-09-18",
      form_version: 2,
      state: "Kano",
      lga: "Dala",
      ward: "Gwammaja",
      settlement: "Rimi",
      team_code: "T-01",
      field_user: { id: "u1", name: "A. Bello" },
      vaccinator_names: "A. Bello",
      recorder_name: "M. Yusuf",
      first_household_landmark: "Blue mosque",
      last_household_landmark: "Borehole",
      households_visited: 5,
      children_u5: 14,
      children_immunized: 11,
      coverage_rate: 0.7857,
      out_of_house_total: 21,
      zero_dose_total: 2,
      zero_dose_0_11: 1,
      zero_dose_12_59: 1,
      children_absent: 2,
      children_noncompliant: 1,
      sites_visited: 3,
      marks_by_site: { motor_park: 7, school: 14 },
      afp_cases_seen: 1,
      guinea_worm_seen: true,
      vaccine_accountability: [],
      supervisor_visits: 1,
      revisit: { identified: 2, revisited_resolved: 1, pending: 1 },
      revisit_by_kind: { child_absent: kind(1, 2, 1), noncompliance: kind(1, 1) },
      sign_offs: ["team_supervisor"],
    },
  ],
  detail: null,
};

function mount(url = "/projects/p1/reporting/campaign") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const onOpen = vi.fn();
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[url]}>
        <TallyReportPanel projectId="p1" onOpenTally={onOpen} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return onOpen;
}

describe("TallyReportPanel", () => {
  beforeEach(() => {
    getTallyReport.mockReset();
    getTallyReportFilters.mockReset();
    downloadBinary.mockReset();
    getTallyReportFilters.mockResolvedValue({ status: true, data: { teams: ["T-01", "T-02"], workers: [{ id: "u1", name: "A. Bello" }] } });
  });

  it("reads the filter from the URL and renders the paper's blocks from the summary", async () => {
    getTallyReport.mockResolvedValue({ status: true, data: report });
    const onOpen = mount("/projects/p1/reporting/campaign?team_code=T-01&date_from=2026-09-18");

    expect(await screen.findByTestId("tally-report-scope")).toHaveTextContent("2 approved tallies");
    expect(getTallyReport).toHaveBeenCalledWith({ project: "p1", team_code: "T-01", date_from: "2026-09-18" });
    // The filter options are narrowed by the geo scope only, never by team or worker (the menus stay complete).
    expect(getTallyReportFilters).toHaveBeenCalledWith({ project: "p1", state: undefined, lga: undefined, ward: undefined });

    // SummaryCards: <label row><value> — the value is the label row's next sibling.
    // `getAllByText(...)[0]`: the first match is the stat tile; "Coverage" is also a table header below.
    const stat = (label: string) => screen.getAllByText(label)[0].parentElement?.nextSibling;
    expect(stat("Households visited")).toHaveTextContent("7");
    expect(stat("Coverage")).toHaveTextContent("82.4%");
    expect(stat("ZDI 0–11 / 12–59 months")).toHaveTextContent("1 / 1");
    expect(screen.getByText("Motor parks")).toBeInTheDocument();
    expect(screen.getByText("Revisit strategy")).toBeInTheDocument();
    expect(screen.getByText("2 households identified")).toBeInTheDocument();
    expect(screen.getByText("Team Supervisor 1")).toBeInTheDocument();

    await userEvent.click(screen.getByText("Rimi · Gwammaja"));
    expect(onOpen).toHaveBeenCalledWith("t1");
  });

  it("exports the same filter as Excel through the authenticated download helper", async () => {
    getTallyReport.mockResolvedValue({ status: true, data: report });
    downloadBinary.mockResolvedValue(undefined);
    mount("/projects/p1/reporting/campaign?team_code=T-01&date_from=2026-09-18");
    await screen.findByTestId("tally-report-scope");

    await userEvent.click(screen.getByRole("button", { name: /export excel/i }));

    expect(downloadBinary).toHaveBeenCalledTimes(1);
    const [path, fallback] = downloadBinary.mock.calls[0] as [string, string];
    expect(path.startsWith("/tally-sheets/export?")).toBe(true);
    const params = new URLSearchParams(path.slice(path.indexOf("?") + 1));
    expect(params.get("project")).toBe("p1");
    expect(params.get("team_code")).toBe("T-01");
    expect(params.get("date_from")).toBe("2026-09-18");
    expect(fallback).toBe("tally-report.xlsx");
  });

  it("says plainly when no approved tally matches", async () => {
    getTallyReport.mockResolvedValue({
      status: true,
      data: { ...report, scope: { ...report.scope, tally_count: 0, teams: [], workers: [], states: [], lgas: [], wards: [], settlements: [], date_from: null, date_to: null }, tallies: [] },
    });
    mount();
    expect(await screen.findByText("No approved tallies match")).toBeInTheDocument();
    expect(screen.getByTestId("tally-report-scope")).toHaveTextContent("0 approved tallies");
  });
});
