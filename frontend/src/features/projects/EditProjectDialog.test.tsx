import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { EditProjectDialog } from "./ProjectsPage";

/**
 * Editing a project (W-SYS-020, W-SYS-023).
 *
 * `ProjectService.update_project` has accepted name, programme type, dates,
 * status and `state_ids` since it was written — there was simply no way to send
 * any of them, so a typo in a project's name was permanent and its geographic
 * scope was fixed at creation. Same shape of gap as roles on the Users page.
 *
 * Three properties worth pinning, none of them obvious from the component:
 *
 *  - it prefills from the **detail** read, because the list row carries
 *    `state_count` and not `states`, so a dialog fed the row would open with an
 *    empty checklist and saving would wipe the project's coverage;
 *  - dates go out as `null` when blank, since `<input type="date">` yields ""
 *    and DRF's DateField rejects that with a validation error;
 *  - narrowing the states reports how many communities now fall outside scope,
 *    rather than letting a consequential edit look inconsequential.
 */
const toast = vi.fn();
vi.mock("sonner", () => ({
  toast: Object.assign((...a: unknown[]) => toast(...a), { success: vi.fn(), error: vi.fn() }),
}));

const getProject = vi.fn();
const updateProject = vi.fn();
vi.mock("./api", () => ({
  PROJECT_STATUSES: [
    { value: "active", label: "Active" },
    { value: "inactive", label: "Inactive" },
    { value: "paused", label: "Paused" },
  ],
  getProject: (...a: unknown[]) => getProject(...a),
  updateProject: (...a: unknown[]) => updateProject(...a),
  createProject: vi.fn(),
  listProjects: vi.fn(),
}));

vi.mock("@/features/refdata/api", () => ({
  listStates: () =>
    Promise.resolve({
      status: true,
      data: [
        { id: "st-kano", name_en: "Kano" },
        { id: "st-jigawa", name_en: "Jigawa" },
        { id: "st-sokoto", name_en: "Sokoto" },
      ],
    }),
}));

const PROJECT = {
  id: "proj-1",
  name: "Kano RI 2026",
  programme_type: "Immunization",
  status: "active",
  start_date: "2026-01-05",
  end_date: null,
  community_count: 4,
  state_count: 2,
  states: [
    { id: "st-kano", code: "KN", name: "Kano" },
    { id: "st-jigawa", code: "JG", name: "Jigawa" },
  ],
};

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <EditProjectDialog projectId="proj-1" onClose={vi.fn()} />
    </QueryClientProvider>,
  );
}

describe("EditProjectDialog", () => {
  beforeEach(() => {
    toast.mockReset();
    getProject.mockReset().mockResolvedValue({ status: true, data: PROJECT });
    updateProject.mockReset().mockResolvedValue({ status: true, message: "Project updated.", data: { ...PROJECT, communities_outside_scope: 0 } });
  });

  it("prefills every field from the detail read, states included", async () => {
    show();
    expect(await screen.findByDisplayValue("Kano RI 2026")).toBeInTheDocument();
    expect(screen.getByDisplayValue("Immunization")).toBeInTheDocument();
    expect(screen.getByDisplayValue("2026-01-05")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /Kano/ })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: /Jigawa/ })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: /Sokoto/ })).not.toBeChecked();
  });

  it("corrects a typo in the name without disturbing the states", async () => {
    show();
    const name = await screen.findByDisplayValue("Kano RI 2026");
    await userEvent.clear(name);
    await userEvent.type(name, "Kano RI 2027");
    await userEvent.click(screen.getByRole("button", { name: /Save changes/ }));

    await waitFor(() => expect(updateProject).toHaveBeenCalled());
    const [id, body] = updateProject.mock.calls[0];
    expect(id).toBe("proj-1");
    expect(body.name).toBe("Kano RI 2027");
    expect(body.state_ids).toEqual(["st-kano", "st-jigawa"]);
  });

  it("sends null rather than \"\" for a date left blank", async () => {
    show();
    await screen.findByDisplayValue("Kano RI 2026");
    await userEvent.click(screen.getByRole("button", { name: /Save changes/ }));

    await waitFor(() => expect(updateProject).toHaveBeenCalled());
    // DRF's DateField rejects "", so a blank end date has to travel as null.
    expect(updateProject.mock.calls[0][1].end_date).toBeNull();
    expect(updateProject.mock.calls[0][1].start_date).toBe("2026-01-05");
  });

  it("adds a state to widen the project's coverage", async () => {
    show();
    await screen.findByDisplayValue("Kano RI 2026");
    await userEvent.click(screen.getByRole("checkbox", { name: /Sokoto/ }));
    await userEvent.click(screen.getByRole("button", { name: /Save changes/ }));

    await waitFor(() => expect(updateProject).toHaveBeenCalled());
    expect(updateProject.mock.calls[0][1].state_ids).toContain("st-sokoto");
  });

  it("refuses to save with no state at all", async () => {
    show();
    await screen.findByDisplayValue("Kano RI 2026");
    await userEvent.click(screen.getByRole("checkbox", { name: /Kano/ }));
    await userEvent.click(screen.getByRole("checkbox", { name: /Jigawa/ }));
    await userEvent.click(screen.getByRole("button", { name: /Save changes/ }));

    expect(await screen.findByText(/at least one state/i)).toBeInTheDocument();
    expect(updateProject).not.toHaveBeenCalled();
  });

  it("says how many communities a narrowing stranded, instead of staying quiet", async () => {
    updateProject.mockResolvedValue({ status: true, message: "Project updated.", data: { ...PROJECT, communities_outside_scope: 3 } });
    show();
    await screen.findByDisplayValue("Kano RI 2026");
    await userEvent.click(screen.getByRole("checkbox", { name: /Jigawa/ }));
    await userEvent.click(screen.getByRole("button", { name: /Save changes/ }));

    await waitFor(() => expect(toast).toHaveBeenCalled());
    expect(toast.mock.calls[0][0]).toMatch(/3 mapped communities now fall outside/);
    // …and says they are still there, because "outside scope" reads like deletion.
    expect(toast.mock.calls[0][0]).toMatch(/still there/);
  });

  it("rejects an end date that precedes the start date", async () => {
    show();
    await screen.findByDisplayValue("Kano RI 2026");
    await userEvent.type(screen.getByLabelText(/End date/i), "2025-06-01");
    await userEvent.click(screen.getByRole("button", { name: /Save changes/ }));

    expect(await screen.findByText(/cannot be before the start date/i)).toBeInTheDocument();
    expect(updateProject).not.toHaveBeenCalled();
  });

  it("surfaces a server refusal rather than claiming success", async () => {
    updateProject.mockResolvedValue({ status: false, message: "One or more states do not exist.", data: null });
    show();
    await screen.findByDisplayValue("Kano RI 2026");
    await userEvent.click(screen.getByRole("button", { name: /Save changes/ }));

    expect(await screen.findByRole("alert")).toHaveTextContent("One or more states do not exist.");
  });
});
