import { api } from "@/lib/api/client";
import { downloadBinary } from "@/lib/api/download";
import { uploadImport } from "@/lib/api/import";
import { toQuery, type ListFilters } from "@/lib/use-list-filters";

// Response bodies for the DIP endpoints aren't typed in schema.d.ts
// (@extend_schema responses={200: None}); shapes mirror mobilization DIPService._serialize.
export type DIPStatus = "draft" | "submitted" | "approved";
export type DIPRoundType = "ipd" | "sipd" | "mop_up";

export interface DIPSignOff {
  role: string;
  user: string | null;
  user_name: string;
  at: string;
}

export type DayOutcomeStatus = "achieved" | "partially_achieved" | "not_achieved";
export type ImplementationStatus = DayOutcomeStatus | "not_reported" | "upcoming";

export interface DIPDayOutcome {
  status: DayOutcomeStatus | "";
  reason_code: string;
  comment: string;
  by: { id: string; name: string } | null;
  at: string | null;
  /** Presented back on every write; a stale one is refused with the current row. */
  outcome_version: number;
}

export const IMPLEMENTATION_STATUS_LABELS: Record<ImplementationStatus, string> = {
  achieved: "Achieved",
  partially_achieved: "Partially achieved",
  not_achieved: "Not achieved",
  not_reported: "Not reported",
  upcoming: "Upcoming",
};

export interface DIPDay {
  id?: string;
  /** Where the day was authored (W-MOB13-050): the planner, or a team's handset
   *  capture approved in the review queue. A field day is shown read-only here —
   *  the server keeps it across a day-list save whatever the client posts. */
  source?: "web" | "field";
  source_submission_id?: string | null;
  /** The field user whose day this is (W-MOB13-070). Every day has one: the planner
   *  assigns a web day, a field day belongs to whoever filed it. Read as `{id, name}`;
   *  posted back as-is or as a bare id — the server takes either. Null only on a day
   *  saved before the rule, which the plan cannot be submitted with. */
  assigned_to?: { id: string; name: string } | null;
  /** The same person under the name the handset reads — kept as an alias. */
  captured_by?: { id: string; name: string } | null;
  /** What became of the day (W-MOB13-060). `outcome` is what was recorded;
   *  `implementation_status` folds the date in: a recorded status, else
   *  "not_reported" once the date has passed, else "upcoming". */
  outcome?: DIPDayOutcome;
  implementation_status?: ImplementationStatus;
  day_date: string;
  settlement_name?: string;
  distance_from_meeting_point?: string;
  estimated_travel_time?: string;
  transport?: string;
  settlement_profile?: string;
  scattered_households?: boolean;
  scattered_household_heads?: string[];
  high_risk?: boolean;
  start_point?: string;
  via_midpoint?: string;
  end_point?: string;
  important_places?: Record<string, unknown>[];
  team_meeting_point?: string;
  social_event?: string;
  households_planned?: number;
  vaccine_doses_required?: number;
  vials_given?: number;
  safety_boxes?: number;
}

export interface DIPPlace {
  id?: string;
  day?: string | null;
  settlement?: string;
  school_islamic?: boolean;
  school_quranic?: boolean;
  school_nursery?: boolean;
  school_primary?: boolean;
  market_type?: string;
  planned_visit_timing?: string;
  number_target?: number;
}

export interface DIP {
  id: string;
  project: string;
  round_type: DIPRoundType;
  year: number;
  state: string | null;
  lga: string | null;
  ward: string | null;
  team_code: string;
  settlement_head: string;
  status: DIPStatus;
  sign_offs: DIPSignOff[];
  /** Number of day plans — sent on list rows so the grid needn't load every day. */
  day_count?: number;
  submitted_at: string | null;
  approved_at: string | null;
  updated_at: string | null;
  // detail-only
  days?: DIPDay[];
  places?: DIPPlace[];
  catchment_map_media_id?: string | null;
  catchment_map_url?: string | null;
}

export interface DIPCreateBody {
  project: string;
  round_type: DIPRoundType;
  year: number;
  state: string;
  lga: string;
  ward?: string | null;
  team_code?: string;
  settlement_head?: string;
}

export const ROUND_TYPES: { value: DIPRoundType; label: string }[] = [
  { value: "ipd", label: "IPD" },
  { value: "sipd", label: "SIPD" },
  { value: "mop_up", label: "Mop-up" },
];

export const SIGNOFF_ROLES = [
  { value: "team_supervisor", label: "Team Supervisor" },
  { value: "group_supervisor", label: "Group Supervisor" },
  { value: "wfp", label: "WFP" },
];

export const listDips = (projectId: string, filters?: ListFilters) => api<DIP[]>(`/dip${toQuery({ ...filters, project: projectId })}`);
export const getDip = (dipId: string) => api<DIP>(`/dip/${dipId}`);
export const createDip = (body: DIPCreateBody) => api<DIP>("/dip", { method: "POST", body: JSON.stringify(body) });
export const updateDip = (dipId: string, body: Partial<DIPCreateBody> & { catchment_map_media_id?: string | null }) =>
  api<DIP>(`/dip/${dipId}`, { method: "PATCH", body: JSON.stringify(body) });
export const deleteDip = (dipId: string) => api<null>(`/dip/${dipId}`, { method: "DELETE" });
export const recordDayOutcome = (dipId: string, dayId: string, body: { outcome_version: number; status: DayOutcomeStatus; reason_code?: string; comment?: string }) =>
  api<DIPDay>(`/dip/${dipId}/days/${dayId}/outcome`, { method: "PATCH", body: JSON.stringify(body) });
export const saveDipDays = (dipId: string, days: DIPDay[]) => api<DIP>(`/dip/${dipId}/days`, { method: "PUT", body: JSON.stringify({ days }) });
/** Who a day on this plan can be assigned to: the active members of its project. */
export const listDipAssignees = (dipId: string) => api<{ id: string; name: string }[]>(`/dip/${dipId}/assignees`);
/** Hand one day to a field user (W-MOB13-070). Separate from the day-list save because
 *  that one is draft-only: who carries a day out stays correctable after sign-off, and
 *  has to be — a day with nobody on it is a day no handset shows. */
export const assignDipDay = (dipId: string, dayId: string, assignedTo: string) =>
  api<DIPDay>(`/dip/${dipId}/days/${dayId}/assignment`, { method: "PATCH", body: JSON.stringify({ assigned_to: assignedTo }) });
export const saveDipPlaces = (dipId: string, places: DIPPlace[]) => api<DIP>(`/dip/${dipId}/places`, { method: "PUT", body: JSON.stringify({ places }) });
export const submitDip = (dipId: string) => api<DIP>(`/dip/${dipId}/submit`, { method: "POST" });
export const approveDip = (dipId: string, role: string) => api<DIP>(`/dip/${dipId}/approve`, { method: "POST", body: JSON.stringify({ role }) });

export const downloadDipExcel = (dipId: string) => downloadBinary(`/dip/${dipId}/export.xlsx`, "dip.xlsx");

/** Phase 52: a draft DIP's days from a filled-in template — added to the days already on it. */
export const downloadDipDayImportTemplate = (dipId: string) => downloadBinary(`/dip/${dipId}/days/import/template.xlsx`, "dip-days-import.xlsx");
export const importDipDayFile = (dipId: string, file: File, commit: boolean) => uploadImport(`/dip/${dipId}/days/import`, file, commit);
