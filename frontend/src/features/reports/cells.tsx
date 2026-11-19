import { Loader2 } from "lucide-react";

import { Badge } from "@/components/ui/badge";

import type { ReportSummary } from "./api";

/** The facts-state cell every report list shares (assembling / failed / v n). */
export function FactsStateCell({ report }: { report: Pick<ReportSummary, "facts_state" | "facts_version" | "facts_stalled"> }) {
  if (report.facts_state === "ready") return <span className="text-muted-foreground tabular-nums">v{report.facts_version}</span>;
  if (report.facts_state === "failed") return <Badge variant="destructive">Failed</Badge>;
  if (report.facts_stalled) return <Badge variant="warning">Stalled</Badge>;
  return (
    <span className="inline-flex items-center gap-1.5 text-muted-foreground">
      <Loader2 className="h-3.5 w-3.5 animate-spin" /> Assembling
    </span>
  );
}
