import { FileArchive, X } from "lucide-react";

import { Button } from "@/components/ui/button";

import type { ReportSummary } from "./api";

/** The bulk-export bar above the field-report table (W-REP-010). Only approved
 * reports leave the platform; the toolbar says so before the user finds out from
 * the toast. */
export function FieldReportSelectionToolbar({
  selected,
  totalMatching,
  busy,
  onExportSelected,
  onExportAll,
  onClear,
}: {
  selected: ReportSummary[];
  totalMatching: number;
  busy: boolean;
  onExportSelected: () => void;
  onExportAll: () => void;
  onClear: () => void;
}) {
  const approved = selected.filter((r) => r.state === "approved").length;
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-card px-4 py-3">
      <div className="space-y-0.5">
        <p className="text-small text-foreground">
          {selected.length ? (
            <>
              <span className="font-medium">{selected.length} selected</span> · {approved} approved
            </>
          ) : (
            <span className="text-muted-foreground">Select rows to export them as Word documents, or export everything the filters match.</span>
          )}
        </p>
        <p className="text-caption text-muted-foreground">Only approved reports are included; the export says how many were skipped.</p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {selected.length ? (
          <Button size="sm" variant="ghost" onClick={onClear} disabled={busy}>
            <X className="mr-1 h-3.5 w-3.5" /> Clear
          </Button>
        ) : null}
        <Button size="sm" variant="secondary" onClick={onExportSelected} disabled={busy || selected.length === 0}>
          <FileArchive className="mr-1.5 h-4 w-4" /> Export selected ({selected.length}) as Word (zip)
        </Button>
        <Button size="sm" variant="secondary" onClick={onExportAll} disabled={busy || totalMatching === 0}>
          <FileArchive className="mr-1.5 h-4 w-4" /> Export all matching ({totalMatching}) as Word (zip)
        </Button>
      </div>
    </div>
  );
}
