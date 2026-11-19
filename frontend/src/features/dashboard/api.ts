import { api } from "@/lib/api/client";

// Dashboard + Audit Explorer response bodies aren't typed in schema.d.ts
// (@extend_schema responses={200: None}); shapes mirror reporting.DashboardService
// and audit.services.AuditService.search.

export interface QuadrantCounts {
  q1_key_players: number;
  q2_keep_satisfied: number;
  q3_keep_informed: number;
  q4_monitor: number;
}

export interface PlanStatusCounts {
  final: number;
  /** Present only when the operational (unreviewed) view is on. */
  draft?: number;
}

export interface DipStatusCounts {
  approved: number;
  submitted?: number;
  draft?: number;
}

export interface GeoPoint {
  id: string;
  settlement_name: string;
  latitude: number | null;
  longitude: number | null;
  accessibility_status: string;
}

export interface MobilizationDashboard {
  project: { id: string; name: string; status: string; community_count: number };
  communities: { mapped: number; assessed: number; prioritized: number };
  geo_points: GeoPoint[];
  stakeholders_by_quadrant: QuadrantCounts;
  screening_total: number;
  resources: { functional: number; non_functional: number };
  plans_by_status: Record<string, PlanStatusCounts>;
  dip_by_status: DipStatusCounts;
  meta: { approved_only: boolean; operational: boolean; date_from: string | null; date_to: string | null };
}

export interface Provenance {
  widget: string;
  entity_type: string;
  count: number;
  record_ids: string[];
}

export type Interval = "day" | "week" | "month";

/** One metric series carried per aligned period point (missing periods → 0). */
export type TimeseriesMetric = "communities" | "stakeholders" | "needs" | "plans_final" | "dip_approved" | "screenings";

export interface TimeseriesPoint {
  period: string;
  communities: number;
  stakeholders: number;
  needs: number;
  plans_final: number;
  dip_approved: number;
  screenings: number;
}

export interface Timeseries {
  interval: Interval;
  series: TimeseriesMetric[];
  points: TimeseriesPoint[];
}

export interface DashboardQuery {
  operational?: boolean;
  dateFrom?: string;
  dateTo?: string;
}

function dashboardParams(q: DashboardQuery): string {
  const p = new URLSearchParams();
  if (q.operational) p.set("operational", "true");
  if (q.dateFrom) p.set("date_from", q.dateFrom);
  if (q.dateTo) p.set("date_to", q.dateTo);
  const qs = p.toString();
  return qs ? `?${qs}` : "";
}

export const getMobilizationDashboard = (projectId: string, q: DashboardQuery = {}) =>
  api<MobilizationDashboard>(`/dashboards/mobilization/${projectId}${dashboardParams(q)}`);

export interface MonitoringDashboard {
  project: string;
  tracker_rows: { planned: number; ongoing: number; completed: number };
  supervision_visits: number;
  open_follow_ups: number;
  attendance_sessions: number;
  attendees: number;
}

export const getMonitoringDashboard = (projectId: string) => api<MonitoringDashboard>(`/dashboards/monitoring/${projectId}`);

export const getTimeseries = (projectId: string, interval: Interval, q: DashboardQuery = {}) => {
  const p = new URLSearchParams({ interval });
  if (q.dateFrom) p.set("date_from", q.dateFrom);
  if (q.dateTo) p.set("date_to", q.dateTo);
  return api<Timeseries>(`/dashboards/mobilization/${projectId}/timeseries?${p.toString()}`);
};

export const getProvenance = (projectId: string, widget: string, q: DashboardQuery = {}) => {
  const p = new URLSearchParams({ widget });
  if (q.dateFrom) p.set("date_from", q.dateFrom);
  if (q.dateTo) p.set("date_to", q.dateTo);
  return api<Provenance>(`/dashboards/mobilization/${projectId}/provenance?${p.toString()}`);
};

// -- Audit Explorer (W-SYS-041) ------------------------------------------- //
export interface AuditEvent {
  id: string;
  actor: string | null;
  actor_email: string;
  verb: string;
  entity_type: string;
  entity_id: string;
  ip: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface AuditPage {
  results: AuditEvent[];
  count: number;
  limit: number;
  offset: number;
}

export interface AuditFilters {
  actor_email?: string;
  verb?: string;
  entity_type?: string;
  entity_id?: string;
  date_from?: string;
  date_to?: string;
  limit?: number;
  offset?: number;
}

export const searchAudit = (filters: AuditFilters) => {
  const params = new URLSearchParams();
  Object.entries(filters).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  });
  const qs = params.toString();
  return api<AuditPage>(`/identity/audit${qs ? `?${qs}` : ""}`);
};

// Verbs mirror audit.enums.AuditVerb (label map for the filter + table).
export const AUDIT_VERBS: { value: string; label: string }[] = [
  { value: "login", label: "Login" },
  { value: "login_failed", label: "Login failed" },
  { value: "logout", label: "Logout" },
  { value: "token_refresh", label: "Token refresh" },
  { value: "lockout", label: "Account locked" },
  { value: "unlock", label: "Account unlocked" },
  { value: "password_reset_request", label: "Password reset requested" },
  { value: "password_reset_confirm", label: "Password reset confirmed" },
  { value: "permission_bypass", label: "Superuser bypass" },
  { value: "create", label: "Create" },
  { value: "update", label: "Update" },
  { value: "delete", label: "Delete" },
  { value: "review", label: "Review" },
  { value: "export", label: "Export" },
];

/** One community's roll-up chips for the hub's Community Profile tab (W-DASH-020). */
export interface CommunitySummary {
  community: string;
  stakeholders: { total: number; by_quadrant: Record<string, number> };
  resources: { total: number; functional: number; non_functional: number };
  needs: { assessed: boolean; prioritized: boolean };
  problems: { trees: number; analyses: number };
  plans: { final: number; total: number };
}

export const getCommunitySummary = (communityId: string) => api<CommunitySummary>(`/dashboards/community/${communityId}`);
