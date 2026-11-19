import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { timeAgo } from "./api";
import { BELL_POLL_MS, NotificationBell } from "./NotificationBell";

let unread = 0;
vi.mock("./api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./api")>();
  return {
    ...actual,
    getUnreadSummary: vi.fn(async () => ({ status: true, message: "", data: { count: unread, latest_at: null } })),
    listNotifications: vi.fn(async () => ({ status: true, message: "", data: { items: [], count: 0, limit: 10, offset: 0 } })),
  };
});

function renderBell() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <NotificationBell />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("NotificationBell", () => {
  it("shows the unread count on the bell, capped at 99+", async () => {
    unread = 3;
    renderBell();
    await waitFor(() => expect(screen.getByRole("button", { name: "Notifications, 3 unread" })).toBeInTheDocument());
    expect(screen.getByText("3")).toBeInTheDocument();
  });

  it("shows no badge when nothing is unread", async () => {
    unread = 0;
    renderBell();
    await waitFor(() => expect(screen.getByRole("button", { name: "Notifications" })).toBeInTheDocument());
    expect(screen.queryByText("0")).not.toBeInTheDocument();
  });

  it("caps a large count", async () => {
    unread = 250;
    renderBell();
    await waitFor(() => expect(screen.getByText("99+")).toBeInTheDocument());
  });

  it("polls gently", () => {
    expect(BELL_POLL_MS).toBeGreaterThanOrEqual(30_000);
  });
});

describe("timeAgo", () => {
  const now = new Date("2026-10-15T12:00:00Z");
  it.each([
    ["2026-10-15T11:59:30Z", "just now"],
    ["2026-10-15T11:45:00Z", "15 min ago"],
    ["2026-10-15T09:00:00Z", "3 h ago"],
    ["2026-10-14T10:00:00Z", "yesterday"],
    ["2026-10-10T12:00:00Z", "5 days ago"],
  ])("%s → %s", (iso, expected) => {
    expect(timeAgo(iso, now)).toBe(expected);
  });
});
