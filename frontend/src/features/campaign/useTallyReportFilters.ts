import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router-dom";

import type { TallyReportFilters } from "./api";

const FILTER_KEYS: (keyof TallyReportFilters)[] = ["state", "lga", "ward", "team_code", "field_user", "date_from", "date_to", "dip_day", "tally"];

/**
 * The tally report's filters, URL-synced (W-REP-007.1, the `useFieldReportFilters`
 * pattern): every key is the API's query-parameter name, so a filtered report is a
 * link a ward officer can send to the LGA. The hub's project applies without being
 * written to the URL.
 */
export function useTallyReportFilters(fixed: { project?: string } = {}) {
  const [params, setParams] = useSearchParams();

  const filters = useMemo<TallyReportFilters>(() => {
    const out: TallyReportFilters = {};
    for (const key of FILTER_KEYS) {
      const value = params.get(key);
      if (value) out[key] = value;
    }
    if (fixed.project) out.project = fixed.project;
    return out;
  }, [params, fixed.project]);

  const set = useCallback(
    (patch: Partial<TallyReportFilters>) => {
      const next = new URLSearchParams(params);
      for (const [key, value] of Object.entries(patch)) {
        if (value) next.set(key, value);
        else next.delete(key);
      }
      setParams(next, { replace: true });
    },
    [params, setParams],
  );

  const clear = useCallback(() => setParams(new URLSearchParams(), { replace: true }), [setParams]);
  const active = FILTER_KEYS.some((key) => !!filters[key]);

  return { filters, set, clear, active };
}
