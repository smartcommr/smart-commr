import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import { queryKeys } from "@/lib/query-keys";

import { collectAiDrafts, collectEnhancement, type Enhancement, type ReportDetail, type ReportSection } from "./api";

// One capability hook serves every AI affordance in the app (the Studio's drafting
// buttons and the attendance list's paper path), so it lives in features/ai.
export { useAiCapabilities } from "@/features/ai/capabilities";

// Both pollers below keep running while the tab is in the background. A draft or an
// enhancement is minutes of CPU inference (SAD §7.3), so the editor is almost never the
// focused tab when a job finishes — and TanStack pauses `refetchInterval` in a background
// tab unless told otherwise. That left finished jobs uncollected and the Studio showing a
// spinner that never resolved, because the poll had stopped seconds before the first
// section landed.
const POLL_MS = 2000;

const IN_FLIGHT = ["pending", "running"];

export function isDrafting(section: ReportSection): boolean {
  return IN_FLIGHT.includes(section.ai_job?.status ?? "");
}

/**
 * Poll for drafts a worker is still writing, and reload the report when one lands.
 *
 * One poll serves every section: the endpoint collects whatever has finished,
 * applies it server-side (re-running the numeric post-check) and names what moved.
 * It stops the moment nothing is in flight — an editor with no drafts running makes
 * no requests at all.
 */
export function useAiDraftCollection(report: ReportDetail): boolean {
  const queryClient = useQueryClient();
  const running = report.sections.some(isDrafting);

  const { data } = useQuery({
    queryKey: queryKeys.reportAiJobs(report.id),
    queryFn: async () => (await collectAiDrafts(report.template, report.id)).data,
    enabled: running,
    refetchInterval: running ? POLL_MS : false,
    refetchIntervalInBackground: true,
  });

  useEffect(() => {
    if (data?.changed?.length) queryClient.invalidateQueries({ queryKey: queryKeys.report(report.id) });
  }, [data, queryClient, report.id]);

  return running;
}

/** Whether an enhancement is still being written (W-REP-011). */
export function isEnhancementInFlight(enhancement: Enhancement | undefined | null): boolean {
  return IN_FLIGHT.includes(enhancement?.status ?? "");
}

/**
 * Poll for an in-flight enhanced narrative and reload the report when sections land.
 * The same self-terminating shape as `useAiDraftCollection`: no enhancement running,
 * no requests.
 */
export function useEnhancementCollection(report: ReportDetail): boolean {
  const queryClient = useQueryClient();
  const running = isEnhancementInFlight(report.enhancement);

  const { data } = useQuery({
    queryKey: queryKeys.reportEnhancement(report.id),
    queryFn: async () => (await collectEnhancement(report.template, report.id)).data,
    enabled: running,
    refetchInterval: running ? POLL_MS : false,
    refetchIntervalInBackground: true,
  });

  useEffect(() => {
    if (!data) return;
    if (data.changed?.length || (data.enhancement?.status && data.enhancement.status !== report.enhancement?.status)) {
      queryClient.invalidateQueries({ queryKey: queryKeys.report(report.id) });
    }
  }, [data, queryClient, report.id, report.enhancement?.status]);

  return running;
}
