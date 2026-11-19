import type { ReactNode } from "react";

import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";

import { Checkbox } from "./checkbox";
import { EmptyState } from "./empty-state";
import { ErrorState } from "./error-state";
import { Skeleton } from "./skeleton";

export interface Column<T> {
  key: string;
  header: string;
  render?: (row: T) => ReactNode;
  className?: string;
}

export function DataTable<T extends { id: string }>({
  columns,
  rows,
  loading,
  error,
  onRetry,
  onRowClick,
  empty,
  emptyState,
  selectable = false,
  selectedIds = [],
  onSelectionChange,
  selectionLabel,
}: {
  columns: Column<T>[];
  rows: T[];
  loading?: boolean;
  error?: string | null;
  onRetry?: () => void;
  onRowClick?: (row: T) => void;
  empty?: string;
  emptyState?: ReactNode;
  /** Opt-in row selection (W-REP-010 bulk export): a leading checkbox column, a
   * header checkbox that toggles the **current page** and leaves off-page ids alone. */
  selectable?: boolean;
  selectedIds?: string[];
  onSelectionChange?: (ids: string[]) => void;
  selectionLabel?: (row: T) => string;
}) {
  const { t } = useI18n();
  const interactive = Boolean(onRowClick);
  const emptyMessage = empty ?? t("table.empty");
  const span = columns.length + (selectable ? 1 : 0);
  const selected = new Set(selectedIds);
  const pageIds = rows.map((r) => r.id);
  const pageSelected = pageIds.filter((id) => selected.has(id)).length;
  const headerState: boolean | "indeterminate" = pageIds.length > 0 && pageSelected === pageIds.length ? true : pageSelected > 0 ? "indeterminate" : false;

  const togglePage = () => {
    if (!onSelectionChange) return;
    const offPage = selectedIds.filter((id) => !pageIds.includes(id));
    onSelectionChange(headerState === true ? offPage : [...offPage, ...pageIds]);
  };
  const toggleRow = (id: string) => {
    if (!onSelectionChange) return;
    onSelectionChange(selected.has(id) ? selectedIds.filter((x) => x !== id) : [...selectedIds, id]);
  };

  return (
    <div className="overflow-hidden rounded-lg border border-border bg-card shadow-xs">
      <div className="overflow-x-auto">
        <table className="w-full text-body">
          <thead className="border-b border-border bg-muted/40 text-left">
            <tr>
              {selectable ? (
                <th className="w-10 px-4 py-3">
                  <Checkbox aria-label="Select all rows on this page" checked={headerState} disabled={!rows.length} onCheckedChange={togglePage} />
                </th>
              ) : null}
              {columns.map((c) => (
                <th key={c.key} className={cn("px-4 py-3 text-eyebrow uppercase text-muted-foreground", c.className)}>
                  {c.header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {loading ? (
              Array.from({ length: 5 }).map((_, r) => (
                <tr key={r}>
                  {selectable ? <td className="px-4 py-3" /> : null}
                  {columns.map((c) => (
                    <td key={c.key} className="px-4 py-3">
                      <Skeleton className="h-4" style={{ width: `${60 + ((r * 13 + c.key.length * 7) % 35)}%` }} />
                    </td>
                  ))}
                </tr>
              ))
            ) : error ? (
              <tr>
                <td colSpan={span} className="p-0">
                  <ErrorState title="Couldn't load this list" description={error} onRetry={onRetry} />
                </td>
              </tr>
            ) : rows.length === 0 ? (
              <tr>
                <td colSpan={span} className="p-0">
                  {emptyState ?? <EmptyState title={emptyMessage} />}
                </td>
              </tr>
            ) : (
              rows.map((row) => (
                <tr
                  key={row.id}
                  className={cn("transition-colors", interactive && "cursor-pointer hover:bg-accent/50 focus-visible:bg-accent/50 focus-visible:outline-none")}
                  tabIndex={interactive ? 0 : undefined}
                  role={interactive ? "button" : undefined}
                  onClick={() => onRowClick?.(row)}
                  onKeyDown={
                    interactive
                      ? (e) => {
                          if (e.key === "Enter" || e.key === " ") {
                            e.preventDefault();
                            onRowClick?.(row);
                          }
                        }
                      : undefined
                  }
                >
                  {selectable ? (
                    // The checkbox cell swallows its click so the row's own handler does
                    // not also open the record.
                    <td className="w-10 px-4 py-3" onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
                      <Checkbox aria-label={selectionLabel ? selectionLabel(row) : `Select row ${row.id}`} checked={selected.has(row.id)} onCheckedChange={() => toggleRow(row.id)} />
                    </td>
                  ) : null}
                  {columns.map((c) => (
                    <td key={c.key} className={cn("px-4 py-3 text-foreground", c.className)}>
                      {c.render ? c.render(row) : String((row as Record<string, unknown>)[c.key] ?? "—")}
                    </td>
                  ))}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
