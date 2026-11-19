import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AccessDenied, EnvelopeError, orThrow } from "./denied";
import { RequirePermission } from "./guards";

const toastError = vi.fn();
vi.mock("sonner", () => ({ toast: { error: (...args: unknown[]) => toastError(...args) } }));

let granted: string[] = [];
vi.mock("@/features/auth/context", () => ({
  useAuth: () => ({ hasPermission: (p: string) => granted.includes(p) }),
}));

function at(path: string, page: React.ReactNode) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/" element={<p>Home</p>} />
        <Route path="/secret" element={page} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("RequirePermission", () => {
  beforeEach(() => {
    toastError.mockClear();
    granted = [];
  });

  it("sends a user without the permission home with a message", () => {
    at("/secret", <RequirePermission permission="manage_users"><p>Secret</p></RequirePermission>);
    expect(screen.getByText("Home")).toBeInTheDocument();
    expect(screen.queryByText("Secret")).not.toBeInTheDocument();
    expect(toastError).toHaveBeenCalledWith("You do not have permission to view this page.", { id: "access-denied" });
  });

  it("renders the page when any listed permission is held", () => {
    granted = ["manage_reports"];
    at("/secret", <RequirePermission permission={["manage_payments", "manage_reports"]}><p>Secret</p></RequirePermission>);
    expect(screen.getByText("Secret")).toBeInTheDocument();
    expect(toastError).not.toHaveBeenCalled();
  });
});

describe("AccessDenied", () => {
  beforeEach(() => toastError.mockClear());

  it("turns a refused envelope into an error and the error into a redirect home", async () => {
    const error = await orThrow(Promise.resolve({ status: false, message: "No.", data: null, error_code: "FORBIDDEN" })).catch((e) => e);
    expect(error).toBeInstanceOf(EnvelopeError);
    at("/secret", <AccessDenied error={error} />);
    expect(screen.getByText("Home")).toBeInTheDocument();
    expect(toastError).toHaveBeenCalledWith("You do not have permission to view this page.", { id: "access-denied" });
  });

  it("ignores errors that are not refusals", () => {
    at("/secret", <><AccessDenied error={new Error("network")} /><p>Still here</p></>);
    expect(screen.getByText("Still here")).toBeInTheDocument();
  });
});
