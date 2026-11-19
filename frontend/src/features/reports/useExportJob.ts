import { useCallback, useRef, useState } from "react";
import { toast } from "sonner";

import { downloadBinary } from "@/lib/api/download";
import type { Envelope } from "@/lib/api/client";

import { getReportExportJob, type ReportExportJob } from "./api";

const POLL_ATTEMPTS = 45;
const POLL_MS = 1000;

/**
 * Start an export job, poll it to completion, download it same-origin (W-SYS-031).
 *
 * The one export flow for the Reporting surfaces: the official pool's CSV/XLSX and
 * the Field Reports zip both go through here, so both download through the API
 * (which carries the in-memory token) rather than the presigned media URL the job
 * also names — `window.open(download_url)` was a cross-origin fetch that failed
 * silently whenever the media host, its CORS headers and our `connect-src` did not
 * all agree. A bundle's `meta` says what was skipped, and the toast repeats it.
 */
export function useExportJob({ fallbackName }: { fallbackName: (job: ReportExportJob) => string }) {
  const [busy, setBusy] = useState(false);
  const [job, setJob] = useState<ReportExportJob | null>(null);
  const cancelled = useRef(false);

  const run = useCallback(
    async (start: () => Promise<Envelope<ReportExportJob>>) => {
      setBusy(true);
      cancelled.current = false;
      try {
        const started = await start();
        if (!started.status || !started.data) {
          toast.error(started.message || "Export failed");
          return;
        }
        let current = started.data;
        setJob(current);
        for (let i = 0; i < POLL_ATTEMPTS && current.status !== "done" && current.status !== "failed" && !cancelled.current; i++) {
          await new Promise((r) => setTimeout(r, POLL_MS));
          const polled = await getReportExportJob(current.id);
          if (polled.data) {
            current = polled.data;
            setJob(current);
          }
        }
        if (current.status === "done") {
          await downloadBinary(`/exports/jobs/${current.id}/download`, fallbackName(current));
          const skipped = current.meta?.skipped_unapproved ?? 0;
          const included = current.meta?.included ?? current.row_count;
          toast.success(skipped ? `Exported ${included} approved report${included === 1 ? "" : "s"} — ${skipped} unapproved skipped.` : `Export ready (${included} row${included === 1 ? "" : "s"}).`);
        } else if (current.status === "failed") {
          toast.error(current.error || "The export failed.");
        } else {
          toast.info("This export is large and still being prepared. It will finish in the background — try again in a minute.");
        }
      } catch (err) {
        toast.error(err instanceof Error ? err.message : "Export failed");
      } finally {
        setBusy(false);
      }
    },
    [fallbackName],
  );

  return { run, busy, job };
}
