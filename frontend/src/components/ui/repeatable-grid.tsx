import { ArrowDown, ArrowUp, Copy, GripVertical, Plus, Trash2 } from "lucide-react";
import { useCallback, useRef } from "react";

import { cn } from "@/lib/utils";

import { Button } from "./button";

export type GridColType = "text" | "number" | "date" | "month" | "select" | "multiselect" | "textarea";

export interface GridColumn {
  key: string;
  header: string;
  type?: GridColType;
  options?: { value: string; label: string }[];
  suggestions?: string[];
  width?: number;
}

export interface GridError {
  row: number;
  column: string;
  message: string;
}

type Row = Record<string, unknown>;

/**
 * Spreadsheet-like editable grid for the plan tools (W-UI-004). Keyboard: Arrow
 * Up/Down and Enter move between rows in the same column; Tab moves across
 * columns (native). Rows can be added, duplicated, reordered and deleted. Cells
 * are typed (text/number/date/select/multiselect/textarea); validation errors
 * (addressed by row+column) highlight the offending cell. Autosave is owned by
 * the parent (it holds the API); this component emits `onChange` on every edit.
 */
export function RepeatableGrid({
  columns,
  rows,
  onChange,
  errors = [],
  readOnly = false,
  fixedRows = false,
  emptyHint = "No rows yet.",
  rowMenu,
}: {
  columns: GridColumn[];
  rows: Row[];
  onChange: (rows: Row[]) => void;
  errors?: GridError[];
  readOnly?: boolean;
  // Fixed-cardinality grid (e.g. MOB-19's ten sustainability areas): cells stay
  // editable but rows can't be added, deleted, duplicated or reordered.
  fixedRows?: boolean;
  emptyHint?: string;
  /** Extra per-row actions (e.g. phase 50's gallery / MOVs menu), shown even when the
   * grid is read-only — a finalized plan is exactly when its activities have evidence. */
  rowMenu?: (row: Row, index: number) => React.ReactNode;
}) {
  const showRowActions = !readOnly && !fixedRows;
  const showActionsColumn = showRowActions || Boolean(rowMenu);
  const gridRef = useRef<HTMLDivElement>(null);
  const errorAt = useCallback((r: number, c: string) => errors.find((e) => e.row === r && e.column === c)?.message, [errors]);

  const setCell = (r: number, key: string, value: unknown) => {
    const next = rows.map((row, i) => (i === r ? { ...row, [key]: value } : row));
    onChange(next);
  };
  const addRow = () => onChange([...rows, blankRow(columns)]);
  const duplicateRow = (r: number) => onChange([...rows.slice(0, r + 1), { ...rows[r] }, ...rows.slice(r + 1)]);
  const deleteRow = (r: number) => onChange(rows.filter((_, i) => i !== r));
  const moveRow = (r: number, dir: -1 | 1) => {
    const j = r + dir;
    if (j < 0 || j >= rows.length) return;
    const next = [...rows];
    [next[r], next[j]] = [next[j], next[r]];
    onChange(next);
  };

  const focusCell = (r: number, cIndex: number) => {
    const col = columns[cIndex];
    if (!col) return;
    const el = gridRef.current?.querySelector<HTMLElement>(`[data-r="${r}"][data-c="${col.key}"]`);
    el?.focus();
  };

  const onKeyDown = (e: React.KeyboardEvent, r: number, cIndex: number) => {
    if (e.key === "ArrowDown" || (e.key === "Enter" && !(e.target as HTMLElement).matches("textarea"))) {
      e.preventDefault();
      focusCell(Math.min(r + 1, rows.length - 1), cIndex);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      focusCell(Math.max(r - 1, 0), cIndex);
    }
  };

  return (
    <div className="space-y-3">
      <div ref={gridRef} className="overflow-x-auto rounded-lg border border-border">
        <table className="w-full border-collapse text-small">
          <thead className="bg-muted/40">
            <tr>
              <th className="w-8 border-b border-border px-2 py-2" aria-hidden />
              {columns.map((col) => (
                <th key={col.key} className="border-b border-l border-border px-3 py-2 text-left text-eyebrow uppercase text-muted-foreground" style={{ minWidth: col.width ?? 150 }}>
                  {col.header}
                </th>
              ))}
              {showActionsColumn && <th className="w-24 border-b border-l border-border px-2 py-2" aria-hidden />}
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 ? (
              <tr>
                <td colSpan={columns.length + (showActionsColumn ? 2 : 1)} className="px-3 py-6 text-center text-muted-foreground">{emptyHint}</td>
              </tr>
            ) : (
              rows.map((row, r) => (
                <tr key={r} className="group">
                  <td className="border-b border-border px-1 text-center text-muted-foreground">
                    <GripVertical className="mx-auto h-3.5 w-3.5 opacity-40" />
                  </td>
                  {columns.map((col, cIndex) => (
                    <td key={col.key} className="border-b border-l border-border p-0 align-top">
                      <Cell
                        col={col}
                        value={row[col.key]}
                        error={errorAt(r, col.key)}
                        readOnly={readOnly}
                        r={r}
                        onKeyDown={(e) => onKeyDown(e, r, cIndex)}
                        onChange={(v) => setCell(r, col.key, v)}
                      />
                    </td>
                  ))}
                  {showActionsColumn && (
                    <td className="border-b border-l border-border px-1">
                      <div className="flex items-center justify-center gap-0.5">
                        {showRowActions && (
                          <>
                            <IconBtn label="Move up" onClick={() => moveRow(r, -1)} disabled={r === 0}><ArrowUp className="h-3.5 w-3.5" /></IconBtn>
                            <IconBtn label="Move down" onClick={() => moveRow(r, 1)} disabled={r === rows.length - 1}><ArrowDown className="h-3.5 w-3.5" /></IconBtn>
                            <IconBtn label="Duplicate row" onClick={() => duplicateRow(r)}><Copy className="h-3.5 w-3.5" /></IconBtn>
                            <IconBtn label="Delete row" onClick={() => deleteRow(r)}><Trash2 className="h-3.5 w-3.5 text-destructive" /></IconBtn>
                          </>
                        )}
                        {rowMenu?.(row, r)}
                      </div>
                    </td>
                  )}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      {showRowActions && (
        <Button variant="secondary" size="sm" onClick={addRow}>
          <Plus className="h-4 w-4" /> Add row
        </Button>
      )}
    </div>
  );
}

function IconBtn({ label, onClick, disabled, children }: { label: string; onClick: () => void; disabled?: boolean; children: React.ReactNode }) {
  return (
    <button type="button" aria-label={label} title={label} onClick={onClick} disabled={disabled} className="rounded p-1 text-muted-foreground transition-colors hover:bg-accent hover:text-foreground disabled:opacity-30">
      {children}
    </button>
  );
}

const cellClass = (error?: string) =>
  cn(
    "w-full border-0 bg-transparent px-3 py-2 text-body text-foreground outline-none focus:bg-accent/40 focus:ring-2 focus:ring-inset focus:ring-ring",
    error && "bg-destructive/10 ring-1 ring-inset ring-destructive/50",
  );

function Cell({
  col,
  value,
  error,
  readOnly,
  r,
  onChange,
  onKeyDown,
}: {
  col: GridColumn;
  value: unknown;
  error?: string;
  readOnly?: boolean;
  r: number;
  onChange: (v: unknown) => void;
  onKeyDown: (e: React.KeyboardEvent) => void;
}) {
  const common = { "data-r": r, "data-c": col.key, disabled: readOnly, onKeyDown, title: error, className: cellClass(error) } as const;
  const str = (value ?? "") as string;

  if (col.type === "select") {
    return (
      <select {...common} value={str} onChange={(e) => onChange(e.target.value)}>
        <option value="">—</option>
        {col.options?.map((o) => (
          <option key={o.value} value={o.value}>{o.label}</option>
        ))}
      </select>
    );
  }
  if (col.type === "multiselect") {
    const selected = Array.isArray(value) ? (value as string[]) : [];
    return <MultiCell col={col} selected={selected} error={error} readOnly={readOnly} r={r} onKeyDown={onKeyDown} onChange={onChange} />;
  }
  if (col.type === "textarea") {
    return <textarea {...common} rows={1} value={str} onChange={(e) => onChange(e.target.value)} />;
  }
  const listId = col.suggestions?.length ? `sg-${col.key}-${r}` : undefined;
  return (
    <>
      <input {...common} type={col.type === "number" ? "number" : col.type === "date" ? "date" : col.type === "month" ? "month" : "text"} list={listId} value={str} onChange={(e) => onChange(e.target.value)} />
      {listId && (
        <datalist id={listId}>
          {col.suggestions?.map((s) => <option key={s} value={s} />)}
        </datalist>
      )}
    </>
  );
}

function MultiCell({
  col,
  selected,
  error,
  readOnly,
  r,
  onChange,
  onKeyDown,
}: {
  col: GridColumn;
  selected: string[];
  error?: string;
  readOnly?: boolean;
  r: number;
  onChange: (v: string[]) => void;
  onKeyDown: (e: React.KeyboardEvent) => void;
}) {
  const toggle = (v: string) => onChange(selected.includes(v) ? selected.filter((x) => x !== v) : [...selected, v]);
  const labels = selected.map((v) => col.options?.find((o) => o.value === v)?.label ?? v).join(", ");
  return (
    <details className="group/ms">
      <summary data-r={r} data-c={col.key} onKeyDown={onKeyDown} className={cn(cellClass(error), "cursor-pointer list-none marker:content-['']")} title={error}>
        {labels || <span className="text-muted-foreground">Select…</span>}
      </summary>
      {!readOnly && (
        <div className="border-t border-border bg-card px-3 py-2">
          {col.options?.map((o) => (
            <label key={o.value} className="flex items-center gap-2 py-0.5 text-small">
              <input type="checkbox" checked={selected.includes(o.value)} onChange={() => toggle(o.value)} />
              {o.label}
            </label>
          ))}
        </div>
      )}
    </details>
  );
}

function blankRow(columns: GridColumn[]): Row {
  const row: Row = {};
  for (const col of columns) row[col.key] = col.type === "multiselect" ? [] : "";
  return row;
}
