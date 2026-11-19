import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { EditRolesDialog } from "./UsersPage";

/**
 * Roles could be set only while inviting somebody. Every later change — a
 * promotion, a supervisor covering another ward, an instance whose first admin
 * came from `createsuperuser` and therefore holds no role at all — needed a
 * Django shell on the server. `UserService.update_user` has accepted `role_ids`
 * since it was written; nothing in the UI ever sent it.
 *
 * The property worth pinning is that it sends the **whole set**: the service
 * deletes the user's UserRole rows and recreates them from `role_ids`, so a
 * dialog that opened empty, or submitted only the boxes touched, would silently
 * revoke everything else the person held.
 */
vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

const updateUser = vi.fn();
vi.mock("./api", () => ({
  updateUser: (...args: unknown[]) => updateUser(...args),
}));

const ROLES = [
  { id: "role-supervisor", name: "Supervisor / Monitor" },
  { id: "role-admin", name: "Instance Super Admin" },
  { id: "role-field", name: "Field Worker (CSO)" },
];

const USER = {
  id: "user-1",
  email: "worker@test.local",
  full_name: "A Worker",
  is_active: true,
  is_locked: false,
  roles: [{ id: "role-supervisor", name: "Supervisor / Monitor" }],
} as never;

function show() {
  return render(<EditRolesDialog user={USER} roles={ROLES} onClose={vi.fn()} onSaved={vi.fn()} />);
}

describe("EditRolesDialog", () => {
  beforeEach(() => {
    updateUser.mockReset();
    updateUser.mockResolvedValue({ status: true, message: "User updated." });
  });

  it("opens pre-filled with the roles the person already holds", () => {
    show();
    expect(screen.getByRole("checkbox", { name: /Supervisor \/ Monitor/ })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: /Instance Super Admin/ })).not.toBeChecked();
  });

  it("sends the whole set, so adding one role does not revoke the other", async () => {
    show();
    await userEvent.click(screen.getByRole("checkbox", { name: /Instance Super Admin/ }));
    await userEvent.click(screen.getByRole("button", { name: /Save roles/ }));

    expect(updateUser).toHaveBeenCalledWith("user-1", {
      role_ids: ["role-supervisor", "role-admin"],
    });
  });

  it("can take every role away, which is a real thing to want", async () => {
    show();
    await userEvent.click(screen.getByRole("checkbox", { name: /Supervisor \/ Monitor/ }));
    await userEvent.click(screen.getByRole("button", { name: /Save roles/ }));

    expect(updateUser).toHaveBeenCalledWith("user-1", { role_ids: [] });
  });

  it("says the change only lands at their next sign-in", () => {
    // Permissions are issued with the session, so a supervisor who grants a role
    // and watches nothing happen would otherwise assume it failed.
    show();
    expect(screen.getByText(/next time this person signs in/i)).toBeInTheDocument();
  });
});
