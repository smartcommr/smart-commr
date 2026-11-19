import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router-dom";

import type { FieldReportFilters } from "./api";
import { periodFilterFromSearchParams, periodFilterToParams, type PeriodFilter } from "./period";

const FILTER_KEYS: (keyof FieldReportFilters)[] = ["template", "project", "report_state", "state", "lga", "community", "submitted_by"];
const PERIOD_KEYS = ["period", "week", "week_from", "week_to", "month", "month_from", "month_to", "year", "period_from", "period_to"];

/**
 * The Field Reports list's filters, URL-synced (W-REP-009): every key is the API's
 * parameter name, plus `period=<mode>` and `page`, so a filtered view is a link and
 * survives a reload. `fixed` values (the hub's project or community) apply without
 * being written to the URL.
 */
export function useFieldReportFilters(fixed: { project?: string; community?: string } = {}) {
  const [params, setParams] = useSearchParams();

  const period = useMemo(() => periodFilterFromSearchParams(params), [params]);
  const page = Math.max(0, Number(params.get("page") ?? "0") || 0);

  const filters = useMemo<FieldReportFilters>(() => {
    const out: FieldReportFilters = {};
    for (const key of FILTER_KEYS) {
      const value = params.get(key);
      if (value) out[key] = value;
    }
    Object.assign(out, periodFilterToParams(period));
    if (fixed.project) out.project = fixed.project;
    if (fixed.community) out.community = fixed.community;
    return out;
  }, [params, period, fixed.project, fixed.community]);

  const write = useCallback(
    (mutate: (next: URLSearchParams) => void) => {
      const next = new URLSearchParams(params);
      mutate(next);
      next.delete("page"); // any filter edit returns to the first page
      setParams(next, { replace: true });
    },
    [params, setParams],
  );

  const set = useCallback(
    (patch: Partial<FieldReportFilters>) =>
      write((next) => {
        for (const [key, value] of Object.entries(patch)) {
          if (value) next.set(key, value);
          else next.delete(key);
        }
      }),
    [write],
  );

  const setPeriod = useCallback(
    (p: PeriodFilter) =>
      write((next) => {
        for (const key of PERIOD_KEYS) next.delete(key);
        if (p.mode !== "any") {
          next.set("period", p.mode);
          for (const [key, value] of Object.entries(periodFilterToParams(p))) if (value) next.set(key, value);
        }
      }),
    [write],
  );

  const setPage = useCallback(
    (n: number) => {
      const next = new URLSearchParams(params);
      if (n > 0) next.set("page", String(n));
      else next.delete("page");
      setParams(next, { replace: true });
    },
    [params, setParams],
  );

  const clear = useCallback(() => setParams(new URLSearchParams(), { replace: true }), [setParams]);

  return { filters, period, page, set, setPeriod, setPage, clear };
}
