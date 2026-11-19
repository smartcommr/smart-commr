import { ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";

export interface LightboxImage {
  url: string;
  caption?: string;
  alt: string;
}

/**
 * One image at a time, full size, with zoom and previous/next — the gallery's
 * "open a picture". Arrow keys move between images; Escape closes (Radix).
 */
export function ImageLightbox({ images, index, onIndexChange, onClose }: { images: LightboxImage[]; index: number | null; onIndexChange: (index: number) => void; onClose: () => void }) {
  const [zoom, setZoom] = useState(1);
  const open = index !== null && index >= 0 && index < images.length;
  const current = open ? images[index] : null;

  useEffect(() => setZoom(1), [index]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "ArrowRight" && index! < images.length - 1) onIndexChange(index! + 1);
      if (event.key === "ArrowLeft" && index! > 0) onIndexChange(index! - 1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, index, images.length, onIndexChange]);

  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="max-w-5xl">
        <DialogTitle className="pr-8 text-base">{current?.caption || current?.alt}</DialogTitle>
        <DialogDescription className="sr-only">
          Image {index !== null ? index + 1 : 0} of {images.length}
        </DialogDescription>
        <div className="flex items-center gap-1 text-xs text-muted-foreground">
          <span className="tabular-nums">
            {index !== null ? index + 1 : 0} / {images.length}
          </span>
          <div className="ml-auto flex items-center gap-1">
            <Button size="sm" variant="ghost" onClick={() => setZoom((z) => Math.max(0.5, z - 0.25))} aria-label="Zoom out">
              −
            </Button>
            <span className="w-12 text-center tabular-nums">{Math.round(zoom * 100)}%</span>
            <Button size="sm" variant="ghost" onClick={() => setZoom((z) => Math.min(4, z + 0.25))} aria-label="Zoom in">
              +
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setZoom(1)} aria-label="Reset zoom">
              Fit
            </Button>
          </div>
        </div>
        <div className="relative max-h-[70vh] overflow-auto rounded border bg-muted/30">
          {current ? <img src={current.url} alt={current.alt} style={{ width: `${zoom * 100}%`, maxWidth: "none" }} className="mx-auto block" /> : null}
        </div>
        <div className="flex justify-between">
          <Button variant="outline" size="sm" disabled={!open || index === 0} onClick={() => onIndexChange(index! - 1)}>
            <ChevronLeft className="mr-1 h-4 w-4" /> Previous
          </Button>
          <Button variant="outline" size="sm" disabled={!open || index === images.length - 1} onClick={() => onIndexChange(index! + 1)}>
            Next <ChevronRight className="ml-1 h-4 w-4" />
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
