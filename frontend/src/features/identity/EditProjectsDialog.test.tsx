import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { EditProjectsDialog } from "./UsersPage";

/**
 * Assigning a user to projects (W-SYS-024) — the web half of the handset gate.
 *
 * Two properties matter here and neither is obvious from reading the component.
 * The first is shared with the roles dialog: `PUT …/projects` replaces the whole
 * set, so a dialog that opened empty or submitted only the boxes touched would
 * silently unassign everything else.
 *
 * The second is specific to this one. Emptying the roles list leaves a web user
 * who can see very little; emptying *this* list leaves a field worker whose
 * handset refuses to sign in at all (W-SYS-025). That consequence is invisible
 * from the admin's side of the screen until somebody in the field calls, so the
 * dialog has to say it out loud — which is a behaviour worth a test rather than
 * a comment.
 */
vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

const setUserProjects = vi.fn();
vi.mock("./api", () => ({
  setUserProjects: (...args: unknown[]) => setUserProjects(...args),
}));

const PROJECTS = [
  { id: "proj-kano", name: "Kano RI 2026" },
  { id: "proj-sokoto", name: "Sokoto Polio Round 3" },
];

const USER = {
  id: "user-1",
  email: "worker@test.local",
  full_name: "A Worker",
  is_active: true,
  is_locked: false,
  roles: [],
  projects: [{ id: "proj-kano", name: "Kano RI 2026" }],
} as never;

function show(user = USER) {
  return render(<EditProjectsDialog user={user} projects={PROJECTS} onClose={vi.fn()} onSaved={vi.fn()} />);
}

describe("EditProjectsDialog", () => {
  beforeEach(() => {
    setUserProjects.mockReset();
    setUserProjects.mockResolvedValue({ status: true, message: "Project assignments updated." });
  });

  it("opens pre-filled with the projects the person is already on", () => {
    show();
    expect(screen.getByRole("checkbox", { name: /Kano RI 2026/ })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: /Sokoto Polio Round 3/ })).not.toBeChecked();
  });

  it("sends the whole set, so adding one project does not drop the other", async () => {
    show();
    await userEvent.click(screen.getByRole("checkbox", { name: /Sokoto Polio Round 3/ }));
    await userEvent.click(screen.getByRole("button", { name: /Save projects/ }));

    expect(setUserProjects).toHaveBeenCalledWith("user-1", ["proj-kano", "proj-sokoto"]);
  });

  it("warns that clearing every project locks the person out of the mobile app", async () => {
    show();
    await userEvent.click(screen.getByRole("checkbox", { name: /Kano RI 2026/ }));

    expect(screen.getByRole("status")).toHaveTextContent(/cannot sign in on the mobile app/i);
  });

  it("still allows standing somebody down, which is a real thing to want", async () => {
    show();
    await userEvent.click(screen.getByRole("checkbox", { name: /Kano RI 2026/ }));
    await userEvent.click(screen.getByRole("button", { name: /Save projects/ }));

    expect(setUserProjects).toHaveBeenCalledWith("user-1", []);
  });
});
