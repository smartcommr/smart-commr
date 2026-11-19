import { Download, Lock } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";

import { downloadReportExport, type ReportDetail } from "./api";

/**
 * Word / PDF export of an approved report (W-REP-010). Exports are approved-only
 * (§7.5), so before approval the menu is a locked caption rather than a disabled
 * button pretending to be one. The AI-enhanced variants appear once phase 37 has
 * produced a finished enhancement.
 */
export function ReportExportMenu({ report }: { report: ReportDetail }) {
  if (report.state !== "approved" || !report.permissions.can_export) {
    return (
      <span className="inline-flex items-center gap-1.5 text-caption text-muted-foreground">
        <Lock className="h-3.5 w-3.5" /> Export unlocks on approval
      </span>
    );
  }
  const enhanced = ["ready", "partial"].includes(report.enhancement?.status ?? "");
  const download = (format: "docx" | "pdf", variant: "official" | "enhanced" = "official") =>
    downloadReportExport(report.template, report.id, format, variant).catch(() => toast.error(`The ${format === "pdf" ? "PDF" : "Word"} export failed. Try again, or check that the report is still approved.`));

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button size="sm" variant="secondary">
          <Download className="mr-1.5 h-4 w-4" /> Export PDF / Word
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuItem onSelect={() => void download("docx")}>Word (.docx)</DropdownMenuItem>
        <DropdownMenuItem onSelect={() => void download("pdf")}>PDF</DropdownMenuItem>
        {enhanced ? (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuLabel>Enhanced narrative</DropdownMenuLabel>
            <DropdownMenuItem onSelect={() => void download("docx", "enhanced")}>Word — enhanced</DropdownMenuItem>
            <DropdownMenuItem onSelect={() => void download("pdf", "enhanced")}>PDF — enhanced</DropdownMenuItem>
          </>
        ) : null}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
