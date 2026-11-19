import type { ReactNode } from "react";

import { Dialog, DialogContent, DialogHeader, DialogTitle } from "./dialog";

/**
 * Compatibility shim over the Radix Dialog. Preserves the legacy
 * {title, onClose, children} API (parent mounts to open) so existing call sites
 * instantly gain focus trap, Escape, scroll lock, and ARIA. New screens should
 * use ./dialog directly; this shim is removed once every caller has migrated.
 */
export function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
        </DialogHeader>
        {children}
      </DialogContent>
    </Dialog>
  );
}
