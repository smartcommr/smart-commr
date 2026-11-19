import { useQuery } from "@tanstack/react-query";

import { SummaryCards } from "@/components/ui/summary-cards";

import { getMonitoringDashboard } from "./api";

/** Monitoring dashboard widgets (W-DASH): tracker roll-ups, open follow-ups,
 * supervision visits, attendance — counts only, donor-safe. Reuses the phase-13
 * SummaryCards machinery. */
export function MonitoringWidgets({ projectId }: { projectId: string }) {
  const query = useQuery({
    queryKey: ["dashboards", "monitoring", projectId],
    queryFn: async () => (await getMonitoringDashboard(projectId)).data,
    enabled: !!projectId,
  });
  const d = query.data;
  const t = d?.tracker_rows ?? { planned: 0, ongoing: 0, completed: 0 };

  return (
    <section className="space-y-3">
      <h2 className="text-h2 text-foreground">Monitoring</h2>
      <SummaryCards
        loading={query.isLoading}
        stats={[
          { label: "Tracker rows ongoing", value: t.ongoing },
          { label: "Tracker rows completed", value: t.completed, highlight: true },
          { label: "Open follow-ups", value: d?.open_follow_ups ?? 0 },
          { label: "Supervision visits", value: d?.supervision_visits ?? 0 },
          { label: "Attendance sessions", value: d?.attendance_sessions ?? 0 },
          { label: "Attendees recorded", value: d?.attendees ?? 0 },
        ]}
      />
    </section>
  );
}
