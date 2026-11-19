import { api } from "@/lib/api/client";

// Campaign-execution response bodies aren't in schema.d.ts (@extend_schema
// responses={200: None}); shapes mirror monitoring.services (TallyService,
// NonComplianceService, CampaignService) and reporting.DashboardService.campaign.

export interface TallyTotals {
  households_visited: number;
  children_u5: number;
  children_immunized: number;
  coverage_rate: number | null;
  out_of_house_total: number;
  zero_dose_total: number;
  /** Phase 47 (REP-07 v2): per-band zero-dose, the children missed at the door, the sites tallied. */
  zero_dose_0_11: number;
  zero_dose_12_59: number;
  children_absent: number;
  children_noncompliant: number;
  sites_visited: number;
}

/** The paper's *Revisit Strategy* block, one entry per kind of missed child. */
export interface RevisitKind {
  households: number;
  children: number;
  resolved_households: number;
  resolved_children: number;
  pending_households: number;
}

export interface RevisitByKind {
  child_absent: RevisitKind;
  noncompliance: RevisitKind;
}

export interface FieldUserRef {
  id: string;
  name: string;
}

export interface RevisitSummary {
  identified: number;
  revisited_resolved: number;
  pending: number;
  /** The deterministic value, retained even when the headline numbers are overridden. */
  computed?: { identified: number; revisited_resolved: number; pending: number };
  edited?: boolean;
}

export interface SignOff {
  role: string;
  user: string | null;
  user_name: string;
  at: string;
}

export interface CrossCheckViolation {
  code: string;
  path: string;
  message: string;
}

export interface VaccineBalance {
  vaccine: string;
  label: string;
  vials_received: number;
  vials_used: number;
  vials_returned: number;
  balance: number;
  ok: boolean;
}

export interface HouseholdCounter {
  n?: number;
  children_u5?: number;
  children_immunized?: number;
  // v2 door-side card (phase 47)
  zero_dose_0_11?: number;
  zero_dose_12_59?: number;
  children_absent?: number;
  children_noncompliant?: number;
  head_name?: string;
  location_street?: string;
  absent_reason_code?: string;
  noncompliance_reason_code?: string;
  reason_other?: string;
  /** Derived server-side, never captured: √ / R / N / Rx / — (may hold two). */
  mark?: string[];
}

export interface OutOfHouseSite {
  n?: number;
  site_type?: string;
  children_immunized?: number;
}

export interface RevisitRow {
  household_number?: string;
  revisited?: string;
  revisit_date?: string;
  children_immunized_on_revisit?: number;
  children_not_immunized?: number;
  who_intervened_code?: string;
  who_intervened?: string;
}

export const SITE_TYPE_LABELS: Record<string, string> = {
  street: "Streets",
  motor_park: "Motor parks",
  playground: "Playgrounds",
  school: "Schools",
  water_point: "Water points",
  social_event: "Social events",
  other: "Other",
};

export interface PlanVsActual {
  dip_day: string | null;
  day_date: string | null;
  settlement: string;
  team_code: string;
  households_planned: number;
  households_visited: number;
  households_variance: number;
  vaccine_doses_required: number;
  children_immunized: number;
  vials_given: number;
  vials_used: number;
  tally_count: number;
  /** What the team recorded about the day (W-MOB13-060); `tally_count` stays the execution cross-check. */
  outcome?: { status: string; reason_code: string; comment: string; by: { id: string; name: string } | null; at: string | null; outcome_version: number };
  implementation_status?: "achieved" | "partially_achieved" | "not_achieved" | "not_reported" | "upcoming" | "";
}

export interface DayStatusCounts {
  planned: number;
  achieved: number;
  partially_achieved: number;
  not_achieved: number;
  not_reported: number;
  upcoming: number;
}

export interface TallySummary {
  id: string;
  dip_day: string;
  project: string | null;
  implementation_date: string | null;
  /** 1 = two counters per household; 2 = the door-side card (phase 47). */
  form_version: number;
  team_code: string;
  field_user: FieldUserRef | null;
  identifiers: Record<string, string>;
  totals: TallyTotals;
  /** Children immunized outside the home, keyed by `out_of_house_site_types` code. */
  marks_by_site: Record<string, number>;
  revisit_summary: RevisitSummary;
  sign_offs: SignOff[];
  created_at: string;
}

export interface TallyDetail extends TallySummary {
  households: HouseholdCounter[];
  out_of_house: Record<string, number>;
  out_of_house_sites: OutOfHouseSite[];
  zero_dose: Record<string, number>;
  revisits: RevisitRow[];
  revisit_by_kind: RevisitByKind;
  surveillance: { afp_cases_seen?: number; guinea_worm_seen?: boolean };
  vaccine_accountability: { vaccine: string; vials_received?: number; vials_used?: number; vials_returned?: number }[];
  supervisor_visits: { supervisor_name?: string; household_at_meet?: number; household_at_leave?: number; time?: string }[];
  cross_checks: {
    violations: CrossCheckViolation[];
    vaccine_balance: VaccineBalance[];
    households_flagged: { n?: number; children_u5: number; children_immunized: number }[];
  };
  plan_vs_actual: PlanVsActual;
}

export interface NonComplianceRow {
  settlement?: string;
  household_number?: string;
  head_name?: string;
  location_street?: string;
  children_absent_count?: number;
  children_noncompliant_count?: number;
  reason_code?: string;
  reason_other?: string;
  revisited?: string;
  revisit_date?: string;
  children_immunized_on_revisit?: number;
  children_not_immunized?: number;
  who_intervened?: string;
}

export interface NonComplianceAggregates {
  households: number;
  children_absent: number;
  children_noncompliant: number;
  revisited_resolved: number;
  pending: number;
  children_immunized_on_revisit: number;
  by_reason: { reason_code: string; households: number }[];
}

export interface NonComplianceSummary {
  id: string;
  dip_day: string;
  project: string | null;
  implementation_date: string | null;
  /** Set when the record was derived from a v2 tally's household cards (phase 47). */
  derived_from_tally: string | null;
  aggregates: NonComplianceAggregates;
  created_at: string;
}

export interface NonComplianceDetail extends NonComplianceSummary {
  rows: NonComplianceRow[];
  cross_checks: { violations: CrossCheckViolation[] };
}

export interface CampaignDayDetail {
  day: {
    dip_day: string;
    dip: string;
    project: string | null;
    approved: boolean;
    day_date: string | null;
    identifiers: Record<string, string>;
    targets: { households_planned: number; vaccine_doses_required: number; vials_given: number; safety_boxes: number };
  };
  tallies: TallyDetail[];
  noncompliance_records: NonComplianceDetail[];
  plan_vs_actual: PlanVsActual;
  revisit_summary_computed: { identified: number; revisited_resolved: number; pending: number };
}

export interface CampaignDashboard {
  project: string;
  tally_count: number;
  days?: DayStatusCounts;
  totals: TallyTotals & { coverage_rate: number | null };
  zero_dose: { months_0_11: number; months_12_59: number; total: number };
  surveillance: { afp_cases_seen: number; guinea_worm_reports: number };
  vaccine_accountability: VaccineBalance[];
  by_day: { date: string; tallies: number; households_visited: number; children_u5: number; children_immunized: number }[];
  by_settlement: { settlement: string; tallies: number; households_visited: number; children_u5: number; children_immunized: number }[];
  by_team: { team_code: string; tallies: number; households_visited: number; children_u5: number; children_immunized: number }[];
  revisit: { identified: number; revisited_resolved: number; pending: number };
  revisit_by_kind?: RevisitByKind;
  noncompliance: NonComplianceAggregates & { records: number };
  plan_vs_actual: PlanVsActual[];
  meta: { approved_only: boolean };
}

// --- The tally report (W-REP-007.1, phase 47) ---------------------------------- //
/** Every key is the API's query-parameter name; blank means "no filter". */
export interface TallyReportFilters {
  project?: string;
  dip_day?: string;
  tally?: string;
  state?: string;
  lga?: string;
  ward?: string;
  team_code?: string;
  field_user?: string;
  date_from?: string;
  date_to?: string;
}

export interface TallyReportRow extends TallyTotals {
  id: string;
  dip_day: string;
  implementation_date: string | null;
  form_version: number;
  state: string;
  lga: string;
  ward: string;
  settlement: string;
  team_code: string;
  field_user: FieldUserRef | null;
  vaccinator_names: string;
  recorder_name: string;
  first_household_landmark: string;
  last_household_landmark: string;
  marks_by_site: Record<string, number>;
  afp_cases_seen: number;
  guinea_worm_seen: boolean;
  vaccine_accountability: VaccineBalance[];
  supervisor_visits: number;
  revisit: { identified: number; revisited_resolved: number; pending: number };
  revisit_by_kind: RevisitByKind;
  sign_offs: string[];
}

export interface TallyReport {
  scope: TallyReportFilters & {
    states: string[];
    lgas: string[];
    wards: string[];
    settlements: string[];
    teams: string[];
    workers: string[];
    date_from: string | null;
    date_to: string | null;
    tally_count: number;
    approved_only: boolean;
  };
  summary: {
    households_visited: number;
    children_u5: number;
    children_immunized: number;
    coverage_rate: number | null;
    out_of_house_total: number;
    zero_dose_total: number;
    zero_dose_0_11: number;
    zero_dose_12_59: number;
    children_absent: number;
    children_noncompliant: number;
    sites_visited: number;
    afp_cases_seen: number;
    guinea_worm_reports: number;
    supervisor_visits: number;
    marks_by_site: { site_type: string; label: string; children_immunized: number }[];
    vaccine_accountability: VaccineBalance[];
    revisit: { identified: number; revisited_resolved: number; pending: number };
    revisit_by_kind: RevisitByKind;
    sign_offs_by_role: Record<string, number>;
  };
  tallies: TallyReportRow[];
  /** Only when the filter resolves to exactly one tally: the household grid rides along. */
  detail: TallyDetail | null;
}

export interface TallyReportFilterOptions {
  teams: string[];
  workers: FieldUserRef[];
}

// REP-07 sign-off roles (monitoring.enums.TallySignOffRole).
export const TALLY_SIGNOFF_ROLES: { value: string; label: string }[] = [
  { value: "team_supervisor", label: "Team Supervisor" },
  { value: "vws", label: "Volunteer Ward Supervisor" },
  { value: "wfp", label: "Ward Focal Person" },
  { value: "settlement_head", label: "Settlement Head" },
];

function query(params: object): string {
  const p = new URLSearchParams();
  Object.entries(params as Record<string, string | undefined>).forEach(([k, v]) => v && p.set(k, v));
  const qs = p.toString();
  return qs ? `?${qs}` : "";
}

export const listTallies = (filters: TallyReportFilters = {}) => api<TallySummary[]>(`/tally-sheets${query(filters)}`);
export const getTallyReport = (filters: TallyReportFilters = {}) => api<TallyReport>(`/tally-sheets/report${query(filters)}`);
export const getTallyReportFilters = (filters: TallyReportFilters = {}) => api<TallyReportFilterOptions>(`/tally-sheets/filters${query(filters)}`);
/** The Excel of the same report (routed in `reporting`) — fetch it with `downloadBinary`, never an `<a href>`. */
export const tallyReportExportPath = (filters: TallyReportFilters = {}) => `/tally-sheets/export${query(filters)}`;
export const getTally = (tallyId: string) => api<TallyDetail>(`/tally-sheets/${tallyId}`);
export const signOffTally = (tallyId: string, role: string) => api<TallyDetail>(`/tally-sheets/${tallyId}/sign-offs`, { method: "POST", body: JSON.stringify({ role }) });
export const editRevisitSummary = (tallyId: string, values: Partial<Pick<RevisitSummary, "identified" | "revisited_resolved" | "pending">>) =>
  api<TallyDetail>(`/tally-sheets/${tallyId}/revisit-summary`, { method: "PATCH", body: JSON.stringify(values) });

export const listNonCompliance = (filters: { project?: string; dip_day?: string } = {}) => api<NonComplianceSummary[]>(`/noncompliance-records${query(filters)}`);
export const getNonComplianceRecord = (recordId: string) => api<NonComplianceDetail>(`/noncompliance-records/${recordId}`);

export const getCampaignDay = (dayId: string) => api<CampaignDayDetail>(`/dip-days/${dayId}/campaign`);
export const getCampaignDashboard = (projectId: string) => api<CampaignDashboard>(`/dashboards/campaign/${projectId}`);
