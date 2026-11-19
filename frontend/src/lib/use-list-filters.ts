import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router-dom";

export type ListFilters = Record<string, string>;

/**
 * A list page's search and filters, held in the URL (phase 52) — so a filtered view
 * is a link, survives a reload, and the back button undoes a filter. Every key is the
 * list endpoint's own query parameter name (`search`, `state`, `role`, …), which is
 * what lets `toQuery` hand them straight to the API.
 */
export function useListFilters(keys: readonly string[]) {
  const [params, setParams] = useSearchParams();
  const keyList = keys.join(",");

  const filters = useMemo<ListFilters>(() => {
    const out: ListFilters = {};
    for (const key of keyList.split(",")) {
      const value = params.get(key);
      if (value) out[key] = value;
    }
    return out;
  }, [params, keyList]);

  const set = useCallback(
    (patch: Record<string, string | undefined>) => {
      // Functional, so two filter changes dispatched in one render window (a state
      // pick that also clears its LGA) cannot read the same stale params.
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          for (const [key, value] of Object.entries(patch)) {
            if (value) next.set(key, value);
            else next.delete(key);
          }
          next.delete("page");
          return next;
        },
        { replace: true },
      );
    },
    [setParams],
  );

  const clear = useCallback(() => set(Object.fromEntries(keyList.split(",").map((k) => [k, undefined]))), [set, keyList]);

  return { filters, set, clear, active: Object.keys(filters).length > 0 };
}

/** `{search: "kano", state: "…"}` → `?search=kano&state=…` (or "" when empty). */
export function toQuery(filters: ListFilters | undefined): string {
  const entries = Object.entries(filters ?? {}).filter(([, v]) => v);
  return entries.length ? `?${new URLSearchParams(entries).toString()}` : "";
}

/** The server's search rule, for a list already loaded whole (`common/search.py`'s
 * `matches`): every word of `text` appears, case-insensitively, in some value. */
export function matchesSearch(text: string | undefined, ...values: unknown[]): boolean {
  const words = (text ?? "").toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const haystack = values
    .filter((v) => v !== null && v !== undefined)
    .map(String)
    .join(" ")
    .toLowerCase();
  return words.every((word) => haystack.includes(word));
}
