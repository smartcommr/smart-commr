import { useQuery } from "@tanstack/react-query";

import { queryKeys } from "@/lib/query-keys";

import { listOptionLists, type OptionItem } from "./api";

/**
 * Option lists, read from reference data rather than copied into the bundle.
 *
 * Fifty-five of the sixty admin-editable vocabularies used to live as module-level
 * `const` arrays in this codebase. An admin's edit was therefore invisible — not
 * after a reload, only after a redeploy — and several copies had drifted from the
 * seeded codes, which are the values written into submissions and validated
 * server-side. This is the one read path they all share now.
 *
 * Every caller uses the same `queryKeys.optionLists` cache entry, so the admin
 * screen's existing `invalidateQueries` already reaches all of them: one fetch,
 * one invalidation, no per-consumer wiring. `select` narrows per caller, and
 * TanStack's structural sharing keeps the narrowed result referentially stable
 * between refetches that change nothing.
 *
 * Retired items are filtered out. They still ship — the API returns every item with
 * its `active` flag, deliberately, so a historical answer can still resolve its
 * label — but nothing may offer one for a new answer.
 */
export interface OptionChoice {
  value: string;
  label: string;
}

/** One list's live items, in the admin's chosen order. */
export function useOptionItems(code: string) {
  return useQuery({
    queryKey: queryKeys.optionLists,
    queryFn: async () => (await listOptionLists()).data ?? [],
    select: (lists) => lists.find((l) => l.code === code)?.items?.filter((i) => i.active) ?? [],
  });
}

/**
 * Several lists at once, as `{listCode: [{value, label}]}`.
 *
 * For surfaces that need a whole family — a plan grid binds up to four — so they
 * gate on one query instead of four and cannot render half-populated.
 */
export function useOptionSets(codes: readonly string[]) {
  return useQuery({
    queryKey: queryKeys.optionLists,
    queryFn: async () => (await listOptionLists()).data ?? [],
    select: (lists) => {
      const sets: Record<string, OptionChoice[]> = {};
      for (const code of codes) {
        sets[code] = choicesOf(lists.find((l) => l.code === code)?.items);
      }
      return sets;
    },
  });
}

/** Live items as grid/select choices. Exported for callers holding items already. */
export function choicesOf(items: OptionItem[] | undefined): OptionChoice[] {
  return (items ?? []).filter((i) => i.active).map((i) => ({ value: i.code, label: i.label_en }));
}

/**
 * A code → label map covering **retired** items too.
 *
 * A picker must not offer a retired option; a *display* must still be able to name
 * one, or last month's answer reads as a raw slug. Same reasoning as the server's
 * `option_labels`, which includes inactive items on purpose.
 */
export function useOptionLabels(codes: readonly string[]) {
  return useQuery({
    queryKey: queryKeys.optionLists,
    queryFn: async () => (await listOptionLists()).data ?? [],
    select: (lists) => {
      const labels: Record<string, Record<string, string>> = {};
      for (const code of codes) {
        const items = lists.find((l) => l.code === code)?.items ?? [];
        labels[code] = Object.fromEntries(items.map((i) => [i.code, i.label_en]));
      }
      return labels;
    },
  });
}
