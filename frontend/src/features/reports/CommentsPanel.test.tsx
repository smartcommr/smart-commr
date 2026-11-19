import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ReportDetail } from "./api";
import { CommentsPanel } from "./CommentsPanel";

const addReportComment = vi.fn();
const deleteReportComment = vi.fn();
vi.mock("./api", () => ({
  addReportComment: (...args: unknown[]) => addReportComment(...args),
  deleteReportComment: (...args: unknown[]) => deleteReportComment(...args),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));

const report = {
  id: "r1",
  template: "weekly",
  sections: [
    { key: "successes", label: "Successes" },
    { key: "challenges", label: "Challenges" },
  ],
  comments: [
    { id: "c1", author: { id: "u1", name: "L. Ibrahim", email: "" }, body: "Name the two dialogues.", section_key: null, created_at: "2026-09-12T10:00:00Z", can_delete: true },
    { id: "c2", author: { id: "u2", name: "B. Sani", email: "" }, body: "Which Thursday?", section_key: "challenges", created_at: "2026-09-12T11:00:00Z", can_delete: false },
  ],
  permissions: { can_comment: true },
} as unknown as ReportDetail;

function mount(detail: ReportDetail = report) {
  const client = new QueryClient();
  return render(
    <QueryClientProvider client={client}>
      <CommentsPanel report={detail} />
    </QueryClientProvider>,
  );
}

describe("CommentsPanel", () => {
  beforeEach(() => {
    addReportComment.mockReset();
    deleteReportComment.mockReset();
  });

  it("renders the thread with authors and section anchors", () => {
    mount();
    expect(screen.getByText("Name the two dialogues.")).toBeInTheDocument();
    expect(screen.getByText("L. Ibrahim")).toBeInTheDocument();
    expect(screen.getByText("Challenges")).toBeInTheDocument();
    // Once as the anchor badge; the composer's select also offers it.
    expect(screen.getAllByText("Whole report").length).toBeGreaterThanOrEqual(1);
  });

  it("disables Post until there is text, then posts the body and its anchor", async () => {
    const user = userEvent.setup();
    addReportComment.mockResolvedValue({ status: true, data: {} });
    mount();

    const post = screen.getByRole("button", { name: /post comment/i });
    expect(post).toBeDisabled();
    await user.type(screen.getByLabelText("Comment"), "Looks right.");
    await user.click(post);

    expect(addReportComment).toHaveBeenCalledWith("weekly", "r1", { body: "Looks right.", section_key: null });
  });

  it("offers Delete only on the caller's own comments", async () => {
    const user = userEvent.setup();
    deleteReportComment.mockResolvedValue({ status: true, data: { id: "c1", deleted: true } });
    mount();

    const buttons = screen.getAllByRole("button", { name: /delete comment/i });
    expect(buttons).toHaveLength(1);
    await user.click(buttons[0]);
    expect(deleteReportComment).toHaveBeenCalledWith("weekly", "r1", "c1");
  });

  it("hides the composer when the session may not comment", () => {
    mount({ ...report, permissions: { can_comment: false } } as unknown as ReportDetail);
    expect(screen.queryByRole("button", { name: /post comment/i })).not.toBeInTheDocument();
  });
});
