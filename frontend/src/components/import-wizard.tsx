import { useMutation } from "@tanstack/react-query";
import { useRef, useState, type ReactNode } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { Spinner } from "@/components/ui/spinner";

import { errorText } from "@/lib/api/errors";

import type { ImportReport } from "@/lib/api/import";

export { errorText };

/** Row errors as a CSV the admin can take away and work through (FR-W-011). */
function downloadErrorReport(slug: string, errors: { row: number; error: string }[]): void {
  const body = errors.map((e) => `${e.row},"${e.error.replace(/"/g, '""')}"`).join("\n");
  const url = URL.createObjectURL(new Blob([`row,error\n${body}\n`], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `${slug}-import-errors.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

/**
 * Upload → dry run → commit, shared by the geo and registry importers.
 *
 * Both the dry run and the commit upload the file, so parsing only ever happens
 * server-side — no spreadsheet parser in the bundle. The commit stays disabled until
 * a dry run comes back clean, matching the service's all-or-nothing rule.
 */
export function ImportWizard({
  title,
  slug,
  noun,
  hint,
  onDownloadTemplate,
  onUpload,
  onClose,
  onImported,
}: {
  title: string;
  slug: string;
  noun: string;
  hint: ReactNode;
  onDownloadTemplate: () => Promise<void>;
  onUpload: (file: File, commit: boolean) => Promise<{ status: boolean; message: string; data: ImportReport | null }>;
  onClose: () => void;
  onImported: () => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [report, setReport] = useState<ImportReport | null>(null);

  const dryRun = useMutation({
    mutationFn: () => onUpload(file!, false),
    onSuccess: (res) => (res.status && res.data ? setReport(res.data) : toast.error(errorText(res))),
  });
  const commit = useMutation({
    mutationFn: () => onUpload(file!, true),
    onSuccess: (res) => {
      if (res.status && res.data?.committed) {
        toast.success(`Imported ${res.data.created ?? 0} ${noun}.`);
        onImported();
        onClose();
      } else {
        setReport(res.data ?? null);
        toast.error(res.data?.committed === false ? "Fix the errors first." : errorText(res));
      }
    },
  });
  const template = useMutation({
    mutationFn: onDownloadTemplate,
    onError: () => toast.error("Could not download the template."),
  });

  return (
    <Modal title={title} onClose={onClose}>
      <div className="space-y-3">
        <p className="text-caption text-muted-foreground">{hint}</p>

        <Button variant="secondary" size="sm" onClick={() => template.mutate()} disabled={template.isPending}>
          {template.isPending ? <Spinner /> : "Download template (.xlsx)"}
        </Button>

        <div className="flex items-center gap-2 rounded-md border border-dashed border-border p-3">
          <input
            ref={inputRef}
            type="file"
            accept=".xlsx,.csv"
            className="hidden"
            onChange={(e) => {
              const picked = e.target.files?.[0] ?? null;
              if (picked) {
                setFile(picked);
                setReport(null);
              }
              e.target.value = "";
            }}
          />
          <Button variant="secondary" size="sm" onClick={() => inputRef.current?.click()}>
            Choose file…
          </Button>
          <span className="truncate text-caption text-muted-foreground">{file ? file.name : "No file selected (.xlsx or .csv)"}</span>
        </div>

        {report ? (
          <div className="rounded-md border border-border bg-muted/50 p-3 text-body">
            <div className="flex items-start justify-between gap-2">
              <p className="font-medium text-foreground">
                {report.valid} valid · {report.error_count} error(s) · {report.committed ? "committed" : "not written"}
              </p>
              {report.errors.length ? (
                <button
                  type="button"
                  className="shrink-0 text-caption font-medium text-interactive hover:underline"
                  onClick={() => downloadErrorReport(slug, report.errors)}
                >
                  Download errors
                </button>
              ) : null}
            </div>
            {report.errors.length ? (
              <ul className="mt-2 max-h-32 space-y-0.5 overflow-y-auto text-caption text-destructive">
                {report.errors.map((er) => (
                  <li key={`${er.row}:${er.error}`}>
                    Row {er.row}: {er.error}
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}

        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={() => dryRun.mutate()} disabled={dryRun.isPending || !file}>
            {dryRun.isPending ? <Spinner /> : "Validate (dry run)"}
          </Button>
          <Button onClick={() => commit.mutate()} disabled={commit.isPending || !report || report.error_count > 0}>
            {commit.isPending ? <Spinner /> : `Import ${report?.valid ?? 0}`}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
