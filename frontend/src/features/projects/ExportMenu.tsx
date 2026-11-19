import { Download } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Spinner } from "@/components/ui/spinner";

import { downloadBinary } from "@/lib/api/download";

import { getExportJob, startExport } from "./api";

const POLL_ATTEMPTS = 30;

/** CSV/XLSX export for a list view — starts a job, polls until ready, downloads (W-SYS-031). */
export function ExportMenu({ resource, filters }: { resource: string; filters: Record<string, string> }) {
  const [busy, setBusy] = useState<string | null>(null);

  const run = async (format: "csv" | "xlsx") => {
    setBusy(format);
    try {
      const started = await startExport(resource, format, filters);
      if (!started.status || !started.data) {
        toast.error(started.message || "Export failed");
        return;
      }
      let job = started.data;
      // Poll while the async job renders (sync jobs come back done immediately).
      for (let i = 0; i < POLL_ATTEMPTS && job.status !== "done" && job.status !== "failed"; i++) {
        await new Promise((r) => setTimeout(r, 1000));
        const polled = await getExportJob(job.id);
        if (polled.data) job = polled.data;
      }
      if (job.status === "done") {
        // Streamed from the API, not fetched from the presigned media URL the job also
        // carries: that is a different origin, so it needs the media host, its CORS
        // headers and our `connect-src` all to agree, and when they don't the fetch
        // rejects with nothing to show. Same-origin also means `downloadBinary` can
        // send the in-memory access token.
        await downloadBinary(`/exports/jobs/${job.id}/download`, `${resource}.${format}`);
      } else if (job.status === "failed") {
        toast.error(job.error || "The export failed.");
      } else {
        // Still pending/processing after the polling window. Emphatically not a
        // failure — saying so sends the user off to start the whole thing again.
        toast.info(`This export is large and still being prepared. It will finish in the background — try again in a minute.`);
      }
    } catch (err) {
      // `downloadBinary` throws on a non-OK response, and any fetch can reject outright.
      // Without this the rejection was unhandled: the spinner blinked and nothing else
      // happened, for both menu items, which is exactly how this was reported.
      toast.error(err instanceof Error ? err.message : "Export failed");
    } finally {
      setBusy(null);
    }
  };

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="secondary" size="sm" disabled={!!busy}>
          {busy ? <Spinner /> : <Download className="h-4 w-4" />}
          Export
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent>
        <DropdownMenuItem onSelect={() => void run("csv")}>Export as CSV</DropdownMenuItem>
        <DropdownMenuItem onSelect={() => void run("xlsx")}>Export as XLSX</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
