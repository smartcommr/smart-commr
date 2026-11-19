import { Pencil, Power, Trash2 } from "lucide-react";

import type { RowAction } from "@/components/ui/row-action-menu";

import type { GeoNode } from "./api";

/**
 * Edit / Deactivate / Delete for one geo node or registry entry (W-SYS-011/014).
 *
 * Delete is offered only for a row nothing references; a referenced one keeps the
 * item, disabled, with the count — so the admin learns why, and that Deactivate is
 * the way (the server refuses the delete anyway). System rows are relabel-only.
 */
export function entryActions(entry: GeoNode, handlers: { onEdit: () => void; onToggle: () => void; onDelete: () => void }): RowAction[] {
  const actions: RowAction[] = [{ label: "Edit", icon: Pencil, onSelect: handlers.onEdit }];
  if (entry.is_system) return actions;
  actions.push({ label: entry.active ? "Deactivate" : "Activate", icon: Power, onSelect: handlers.onToggle });
  if (entry.referenced_count > 0) {
    const n = entry.referenced_count;
    actions.push({ label: `Delete — in use by ${n} record${n === 1 ? "" : "s"}`, icon: Trash2, onSelect: () => undefined, disabled: true });
  } else {
    actions.push({ label: "Delete", icon: Trash2, onSelect: handlers.onDelete });
  }
  return actions;
}
