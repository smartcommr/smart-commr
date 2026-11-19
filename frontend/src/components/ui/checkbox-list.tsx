import { useMemo, useState } from "react";

import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";

export interface CheckboxListOption {
  id: string;
  label: string;
  /** Secondary text shown after the label — a code, a count, a status. */
  hint?: string;
}

/**
 * A scrolling list of checkboxes with an optional filter box (W-UI-005).
 *
 * Extracted when project scoping needed the same control three times over
 * (a project's states, a user's roles, a user's projects) and one of those is
 * 37 Nigerian states — long enough that scrolling for "Zamfara" is the whole
 * interaction. `filterable` turns on the search box; below a dozen options it
 * is noise, so it stays off by default.
 *
 * Selection is fully controlled. Every caller here sends the complete set to a
 * replace-in-place endpoint, so a half-populated list would silently revoke the
 * rest — the parent owning the array is what keeps that honest.
 */
export function CheckboxList({
  options,
  selected,
  onChange,
  filterable = false,
  filterPlaceholder = "Search…",
  emptyText = "Nothing to choose from yet.",
  loading = false,
  ariaLabel,
}: {
  options: CheckboxListOption[];
  selected: string[];
  onChange: (next: string[]) => void;
  filterable?: boolean;
  filterPlaceholder?: string;
  emptyText?: string;
  /** While true, say nothing about emptiness — an in-flight list is not an empty one. */
  loading?: boolean;
  ariaLabel?: string;
}) {
  const [query, setQuery] = useState("");

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return options;
    return options.filter((o) => o.label.toLowerCase().includes(q) || (o.hint ?? "").toLowerCase().includes(q));
  }, [options, query]);

  const toggle = (id: string, checked: boolean) =>
    // Derive from `selected` rather than a stale local copy: two toggles
    // dispatched before a re-render must not both read the same array.
    onChange(checked ? [...selected.filter((s) => s !== id), id] : selected.filter((s) => s !== id));

  return (
    <div className="space-y-2">
      {filterable && options.length > 8 ? (
        <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder={filterPlaceholder} aria-label={filterPlaceholder} />
      ) : null}
      <div role="group" aria-label={ariaLabel} className="max-h-56 space-y-2 overflow-y-auto rounded-md border border-border p-3">
        {loading ? (
          // Never render `emptyText` over a list that is still arriving. This
          // instance has been bitten by exactly that: a slow LGA response read as
          // missing seed data, and the fix is recorded in the e2e suite
          // (10-geo-cascade-fixture). "No states in the reference data yet" would
          // send an administrator to Reference Data to fix a non-problem.
          <div aria-busy="true" className="space-y-2">
            <Skeleton className="h-4 w-32" />
            <Skeleton className="h-4 w-24" />
            <Skeleton className="h-4 w-28" />
          </div>
        ) : options.length === 0 ? (
          <p className="text-caption text-muted-foreground">{emptyText}</p>
        ) : visible.length === 0 ? (
          <p className="text-caption text-muted-foreground">Nothing matches “{query}”.</p>
        ) : (
          visible.map((option) => (
            <label key={option.id} className="flex items-center gap-2 text-body text-foreground">
              <Checkbox checked={selected.includes(option.id)} onCheckedChange={(v) => toggle(option.id, !!v)} />
              <span>{option.label}</span>
              {option.hint ? <span className="text-caption text-muted-foreground">{option.hint}</span> : null}
            </label>
          ))
        )}
      </div>
    </div>
  );
}
