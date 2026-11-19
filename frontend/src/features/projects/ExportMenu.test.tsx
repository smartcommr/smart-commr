import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ExportMenu } from "./ExportMenu";

/**
 * The reported bug was not a wrong file — it was *no* file and no message. `run()`
 * was `try/finally` with no `catch`, so any rejection (the download throwing, the
 * fetch never reaching a response) unwound into an unhandled promise rejection: the
 * spinner blinked and nothing else happened, for both menu items, because both go
 * through the same function. These tests pin the message instead of the silence.
 */
const toastError = vi.fn();
const toastInfo = vi.fn();

vi.mock("sonner", () => ({
  toast: {
    error: (...args: unknown[]) => toastError(...args),
    info: (...args: unknown[]) => toastInfo(...args),
    success: vi.fn(),
  },
}));

const startExport = vi.fn();
const getExportJob = vi.fn();
vi.mock("./api", () => ({
  startExport: (...args: unknown[]) => startExport(...args),
  getExportJob: (...args: unknown[]) => getExportJob(...args),
}));

const downloadBinary = vi.fn();
vi.mock("@/lib/api/download", () => ({
  downloadBinary: (...args: unknown[]) => downloadBinary(...args),
}));

const done = { id: "job-1", resource: "communities", format: "csv", status: "done", row_count: 2, download_url: "https://media.test/x.csv", error: "" };

async function pickCsv() {
  render(<ExportMenu resource="communities" filters={{ project: "p1" }} />);
  await userEvent.click(screen.getByRole("button", { name: /export/i }));
  await userEvent.click(await screen.findByText("Export as CSV"));
}

describe("ExportMenu", () => {
  beforeEach(() => {
    toastError.mockClear();
    toastInfo.mockClear();
    startExport.mockReset();
    getExportJob.mockReset();
    downloadBinary.mockReset();
  });

  it("downloads a finished export through the API, not the presigned media URL", async () => {
    startExport.mockResolvedValue({ status: true, data: done });

    await pickCsv();

    // Same-origin path: no dependence on the media host, its CORS headers, or our CSP.
    expect(downloadBinary).toHaveBeenCalledWith("/exports/jobs/job-1/download", "communities.csv");
    expect(toastError).not.toHaveBeenCalled();
  });

  it("reports an error when the download throws instead of failing silently", async () => {
    startExport.mockResolvedValue({ status: true, data: done });
    downloadBinary.mockRejectedValue(new Error("Export failed (403)"));

    await pickCsv();

    expect(toastError).toHaveBeenCalledWith("Export failed (403)");
  });

  it("reports an error when starting the export rejects outright", async () => {
    startExport.mockRejectedValue(new TypeError("Failed to fetch"));

    await pickCsv();

    expect(toastError).toHaveBeenCalledWith("Failed to fetch");
    expect(downloadBinary).not.toHaveBeenCalled();
  });

  it("surfaces the server's message when the job could not be started", async () => {
    startExport.mockResolvedValue({ status: false, message: "Unknown export resource 'widgets'.", data: null });

    await pickCsv();

    expect(toastError).toHaveBeenCalledWith("Unknown export resource 'widgets'.");
  });

  it("says a failed job failed, with the reason the server gave", async () => {
    startExport.mockResolvedValue({ status: true, data: { ...done, status: "failed", error: "rows blew up" } });

    await pickCsv();

    expect(toastError).toHaveBeenCalledWith("rows blew up");
    expect(downloadBinary).not.toHaveBeenCalled();
  });

  it("does not call a still-pending export a failure", async () => {
    // A >5,000-row job with no worker running stays pending. Calling that "did not
    // complete" sends the user off to start the same export a second time.
    vi.useFakeTimers({ shouldAdvanceTime: true });
    startExport.mockResolvedValue({ status: true, data: { ...done, status: "pending" } });
    getExportJob.mockResolvedValue({ status: true, data: { ...done, status: "pending" } });

    render(<ExportMenu resource="communities" filters={{}} />);
    await userEvent.click(screen.getByRole("button", { name: /export/i }));
    const item = await screen.findByText("Export as CSV");
    await userEvent.click(item);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(31_000);
    });
    vi.useRealTimers();

    expect(toastInfo).toHaveBeenCalledWith(expect.stringContaining("still being prepared"));
    expect(toastError).not.toHaveBeenCalled();
    expect(downloadBinary).not.toHaveBeenCalled();
  });
});
