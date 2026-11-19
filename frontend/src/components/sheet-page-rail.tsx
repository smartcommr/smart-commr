import { AlertTriangle, Check, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { FileDrop } from "@/features/media/FileDrop";
import { cn } from "@/lib/utils";

/** The shape both review screens' pages share. Structural rather than imported from
 *  either feature: `monitoring.ExtractPage` and `payments.PaymentExtractPage` are the
 *  same record described in two modules, and a shared component must not pick one. */
export interface SheetPage {
  id: string;
  page_number: number;
  state: "uploaded" | "extracting" | "extracted" | "failed";
  state_label: string;
  row_count: number;
  error: string;
  source_image_url: string;
}

const STATE_VARIANT: Record<SheetPage["state"], "outline" | "warning" | "success" | "destructive"> = {
  uploaded: "outline",
  extracting: "warning",
  extracted: "success",
  failed: "destructive",
};

/**
 * The photograph half of a paper-sheet review, when the paper is a **bundle** of
 * continuation pages (phase 41).
 *
 * A real CoMM-R sheet is not one page. The Dambam WDC payment bundle that prompted
 * this is 160 payees over sixteen photographs, each re-copying the same header, with
 * the S/No column running unbroken 1 → 160 — and the reviewer's job is to compare a
 * 160-row grid against the right one of those sixteen images. So:
 *
 *   * **the grid stays one continuous list** and this shows one page at a time. The
 *     serial numbers run across the paper and the review should read the same way;
 *     splitting the grid per page would break every check that spans pages;
 *   * **`activePage` is driven from outside.** Clicking row 137 or its flag has to
 *     bring up page 14, and only the caller knows which row is in focus. A rail that
 *     owned its own selection would leave a reviewer checking an account number
 *     against the wrong photograph, which is the one failure this screen exists to
 *     prevent;
 *   * **the page is what gets fixed.** Re-photograph page 7 and page 7's rows are
 *     dropped; the six reviewed pages above it and the nine below keep every
 *     correction and every check.
 */
export function SheetPageRail({
  pages,
  activePage,
  onActivePageChange,
  onAddPages,
  onReplacePage,
  onRemovePage,
  busy = false,
  readOnly = false,
  label = "Photographed sheet",
  imageAlt = "Photographed sheet",
}: {
  pages: SheetPage[];
  /** The page to show. Falls back to the first page when it names none. */
  activePage?: string | null;
  onActivePageChange?: (pageId: string) => void;
  onAddPages?: (mediaIds: string[]) => void;
  onReplacePage?: (pageId: string, mediaId: string) => void;
  onRemovePage?: (pageId: string) => void;
  busy?: boolean;
  readOnly?: boolean;
  label?: string;
  imageAlt?: string;
}) {
  const [zoom, setZoom] = useState(1);
  // Pages picked but not yet handed to the server. Held here so a bundle of five is
  // one request rather than five — and so the reviewer sees the count grow while the
  // uploads run.
  const [staged, setStaged] = useState<string[]>([]);
  const current = pages.find((page) => page.id === activePage) ?? pages[0];

  // A page that was just re-photographed or removed can leave `activePage` pointing at
  // nothing; the reviewer should land on a real page rather than an empty pane.
  useEffect(() => {
    if (pages.length && !pages.some((page) => page.id === activePage)) onActivePageChange?.(pages[0].id);
  }, [pages, activePage, onActivePageChange]);

  if (!pages.length) {
    return <div className="flex min-h-0 flex-1 items-center justify-center rounded-lg border bg-muted/30 p-4 text-sm text-muted-foreground">This sheet has no photograph.</div>;
  }

  return (
    <div className="flex min-h-0 flex-col overflow-hidden rounded-lg border">
      <div className="flex flex-wrap items-center gap-2 border-b px-3 py-2">
        <span className="text-xs font-medium uppercase text-muted-foreground">{label}</span>
        {pages.length > 1 ? (
          <span className="text-xs text-muted-foreground">
            page {current.page_number} of {pages.length}
          </span>
        ) : null}
        <div className="ml-auto flex items-center gap-1">
          <Button size="sm" variant="ghost" onClick={() => setZoom((z) => Math.max(0.5, z - 0.25))} aria-label="Zoom out">
            −
          </Button>
          <span className="w-12 text-center text-xs tabular-nums text-muted-foreground">{Math.round(zoom * 100)}%</span>
          <Button size="sm" variant="ghost" onClick={() => setZoom((z) => Math.min(4, z + 0.25))} aria-label="Zoom in">
            +
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setZoom(1)} aria-label="Reset zoom">
            Fit
          </Button>
        </div>
      </div>

      {/* The rail. A row per page rather than thumbnails: sixteen signed image URLs
          rendered at once is sixteen downloads for a strip nobody reads as pictures —
          what a reviewer navigates by is the page number and how many rows came off
          it. */}
      <div className="flex gap-1 overflow-x-auto border-b bg-muted/20 px-2 py-1.5">
        {pages.map((page) => (
          <button
            key={page.id}
            type="button"
            onClick={() => onActivePageChange?.(page.id)}
            className={cn(
              "flex shrink-0 items-center gap-1.5 rounded border px-2 py-1 text-xs transition-colors",
              page.id === current.id ? "border-primary bg-background font-medium" : "border-transparent hover:bg-background/70",
            )}
            aria-current={page.id === current.id}
          >
            <span className="tabular-nums">p{page.page_number}</span>
            {page.state === "extracted" ? (
              <span className="tabular-nums text-muted-foreground">{page.row_count}</span>
            ) : page.state === "failed" ? (
              <AlertTriangle className="h-3 w-3 text-destructive" />
            ) : (
              <span className="text-muted-foreground">{page.state === "extracting" ? "…" : "—"}</span>
            )}
          </button>
        ))}
      </div>

      <div className="min-h-0 flex-1 overflow-auto bg-muted/30 p-2">
        {current.source_image_url ? (
          <img src={current.source_image_url} alt={`${imageAlt}, page ${current.page_number}`} style={{ width: `${zoom * 100}%`, maxWidth: "none" }} className="rounded border bg-white" />
        ) : (
          <p className="p-4 text-sm text-muted-foreground">The photograph for page {current.page_number} could not be loaded.</p>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t px-3 py-2">
        <Badge variant={STATE_VARIANT[current.state]} className="text-[10px]">
          {current.state === "extracted" ? (
            <>
              <Check className="mr-1 h-3 w-3" /> {current.row_count} rows read
            </>
          ) : (
            current.state_label
          )}
        </Badge>
        {current.error ? <span className="text-xs text-destructive">{current.error}</span> : null}
        {!readOnly ? (
          <div className="ml-auto flex items-center gap-2">
            {onReplacePage ? (
              <FileDrop
                kind="image"
                accept="image/jpeg,image/png,image/webp"
                label={`Re-photograph p${current.page_number}`}
                onUploaded={(media) => onReplacePage(current.id, media.id)}
              />
            ) : null}
            {onAddPages ? (
              <>
                <FileDrop
                  kind="image"
                  accept="image/jpeg,image/png,image/webp"
                  multiple
                  label={staged.length ? `Add ${staged.length} more…` : "Add pages"}
                  onUploaded={(media) => setStaged((current) => [...current, media.id])}
                />
                {staged.length ? (
                  <Button
                    size="sm"
                    disabled={busy}
                    onClick={() => {
                      onAddPages(staged);
                      setStaged([]);
                    }}
                  >
                    Add {staged.length} page{staged.length === 1 ? "" : "s"}
                  </Button>
                ) : null}
              </>
            ) : null}
            {onRemovePage && pages.length > 1 ? (
              <Button size="sm" variant="ghost" disabled={busy} onClick={() => onRemovePage(current.id)} aria-label={`Remove page ${current.page_number}`}>
                <Trash2 className="h-4 w-4" />
              </Button>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}
