import { api } from "@/lib/api/client";
import { downloadBinary } from "@/lib/api/download";

// Monitoring response bodies aren't in schema.d.ts (@extend_schema responses={200: None});
// shapes mirror monitoring.services.

export interface TrackerRow {
  row_id: string;
  row_version: number;
  source_link: { tool: string; activity?: string } | null;
  activity?: string;
  activity_description?: string;
  objective?: string;
  start_date?: string;
  end_date?: string;
  status?: string;
  frequency_of_reporting?: string;
  mov?: string;
  responsible?: string;
  comments?: string;
  [key: string]: unknown;
}

/**
 * Row counts per status **code**, keyed by whatever the option list holds.
 *
 * It was `{planned, ongoing, completed}` — three fixed keys mirroring three counters
 * the server also hardcoded, so a status an admin added was accepted by every write
 * door and then silently dropped from the chips (W-SYS-013). The server orders these
 * by the list's `sort_order`, so render them in insertion order and resolve the labels
 * through `useOptionLabels` rather than title-casing a code.
 */
export type StatusRollup = Record<string, number>;

export interface ImplementationTracker {
  id: string;
  community: string;
  organization_name: string;
  activity_location: string;
  rows: TrackerRow[];
  status_rollup: StatusRollup;
  updated_at: string | null;
}

export interface RowChange {
  row_id: string;
  row_version: number;
  diff: Record<string, { from: unknown; to: unknown }>;
  source: string;
  actor: string | null;
  at: string;
}

export interface DisseminationChecklist {
  id: string;
  project: string | null;
  organization_name: string;
  rows: TrackerRow[];
  status_rollup: StatusRollup;
  updated_at: string | null;
}

// MON-01 Implementation Plan Tracker
export const getImplementationTracker = (communityId: string) => api<ImplementationTracker>(`/communities/${communityId}/trackers/implementation`);

export const createImplementationTracker = (communityId: string) =>
  api<ImplementationTracker>(`/communities/${communityId}/trackers/implementation`, { method: "POST", body: JSON.stringify({}) });

export const patchTrackerRow = (communityId: string, rowId: string, rowVersion: number, changes: Record<string, unknown>) =>
  api<{ row: TrackerRow; diff: Record<string, unknown> }>(`/communities/${communityId}/trackers/implementation/rows/${rowId}`, {
    method: "PATCH",
    body: JSON.stringify({ row_version: rowVersion, changes }),
  });

export const addTrackerRow = (communityId: string, values: Record<string, unknown>) =>
  api<{ row: TrackerRow }>(`/communities/${communityId}/trackers/implementation/rows`, { method: "POST", body: JSON.stringify({ values }) });

export const getTrackerHistory = (communityId: string, rowId?: string) =>
  api<RowChange[]>(`/communities/${communityId}/trackers/implementation/history${rowId ? `?row_id=${rowId}` : ""}`);

// MON-03 Program Transition Tracker
export const getTransitionTracker = (communityId: string) => api<ImplementationTracker>(`/communities/${communityId}/trackers/transition`);

export const createTransitionTracker = (communityId: string) =>
  api<ImplementationTracker>(`/communities/${communityId}/trackers/transition`, { method: "POST", body: JSON.stringify({}) });

export const syncImplementationRows = (communityId: string) =>
  api<ImplementationTracker>(`/communities/${communityId}/trackers/implementation/sync-rows`, { method: "POST", body: JSON.stringify({}) });

export const syncTransitionRows = (communityId: string) =>
  api<ImplementationTracker>(`/communities/${communityId}/trackers/transition/sync-rows`, { method: "POST", body: JSON.stringify({}) });

export const patchTransitionRow = (communityId: string, rowId: string, rowVersion: number, changes: Record<string, unknown>) =>
  api<{ row: TrackerRow; diff: Record<string, unknown> }>(`/communities/${communityId}/trackers/transition/rows/${rowId}`, {
    method: "PATCH",
    body: JSON.stringify({ row_version: rowVersion, changes }),
  });

export const addTransitionRow = (communityId: string, values: Record<string, unknown>) =>
  api<{ row: TrackerRow }>(`/communities/${communityId}/trackers/transition/rows`, { method: "POST", body: JSON.stringify({ values }) });

// MON-02 Monitoring & Supervision Checklist
export interface FocusArea {
  area: string;
  label: string;
  status: string;
  observations: string;
  follow_up_action: string;
}

export interface SupervisionVisitSummary {
  id: string;
  community: string;
  visit_date: string | null;
  supervisors: string;
  compliance: { done: number; not_done: number; not_applicable: number };
  reviewed_by: { name?: string; designation?: string; date?: string };
  created_at: string;
}

export interface SupervisionVisitDetail extends SupervisionVisitSummary {
  project_title: string;
  focus_areas: FocusArea[];
  general_comments: string;
  prepared_by: { name?: string; designation?: string };
  open_follow_ups: { area: string; follow_up_action: string }[];
}

export interface SupervisionVisitInput {
  visit_date: string;
  supervisors?: string;
  focus_areas?: Partial<FocusArea>[];
  general_comments?: string;
  prepared_by?: { name?: string; designation?: string };
}

export const listSupervisionVisits = (communityId: string) => api<SupervisionVisitSummary[]>(`/communities/${communityId}/supervision-visits`);
export const createSupervisionVisit = (communityId: string, body: SupervisionVisitInput) =>
  api<SupervisionVisitDetail>(`/communities/${communityId}/supervision-visits`, { method: "POST", body: JSON.stringify(body) });
export const getSupervisionVisit = (visitId: string) => api<SupervisionVisitDetail>(`/supervision-visits/${visitId}`);
export const reviewSupervisionVisit = (visitId: string, reviewedBy: { name: string; designation?: string; date?: string }) =>
  api<SupervisionVisitDetail>(`/supervision-visits/${visitId}/review`, { method: "POST", body: JSON.stringify(reviewedBy) });

// MON-04 Attendance Template
export interface AttendeeRow {
  id?: string;
  full_name: string;
  sex?: string;
  special_need?: boolean;
  location_community?: string;
  organization?: string;
  designation?: string;
  phone?: string;
  email?: string;
  signature_present?: boolean;
  possible_duplicate?: boolean;
}

/** Where the activity a record is about comes from (W-MON-04-040). The three codes
 * are the `report_activity_source` option list's, shared with REP-05 and REP-03. */
export type ActivitySource = "action_plan" | "transition_roadmap" | "unplanned";

export const ACTIVITY_SOURCE_LABEL: Record<ActivitySource, string> = {
  action_plan: "Action Plan",
  transition_roadmap: "Transition Road Map",
  unplanned: "Unplanned activity",
};

/** The two sources that name a plan row, so `activity_row_id` is required. */
export const PLANNED_SOURCES: ActivitySource[] = ["action_plan", "transition_roadmap"];

/** One selectable plan row, as the picker renders it. */
export interface ActivityRowOption {
  row_id: string;
  activity: string;
  community: string;
  community_name: string;
  start_date: string;
  end_date: string;
  status: string;
}

/** Keyed by source code, because the code is what gets stored. */
export type ActivityRowOptions = Record<string, ActivityRowOption[]>;

export const listActivityRows = (projectId: string, communityId?: string) =>
  api<ActivityRowOptions>(`/attendance-sessions/activity-rows?project=${projectId}${communityId ? `&community=${communityId}` : ""}`);

export interface AttendanceSessionSummary {
  id: string;
  community: string | null;
  activity_title: string;
  activity_location: string;
  activity_start: string | null;
  activity_end: string | null;
  activity_source: ActivitySource;
  activity_row_id: string | null;
  source: string;
  attendee_count: number;
  created_at: string;
}

export interface AttendanceSessionDetail extends AttendanceSessionSummary {
  attendees: AttendeeRow[];
}

/** The activity anchor every MON-04 capture path carries. */
export interface ActivityAnchor {
  activity_source: ActivitySource;
  activity_row_id?: string | null;
}

export const listAttendanceSessions = (communityId: string) => api<AttendanceSessionSummary[]>(`/attendance-sessions?community=${communityId}`);
export const getAttendanceSession = (sessionId: string) => api<AttendanceSessionDetail>(`/attendance-sessions/${sessionId}`);

/** The committed register as Excel, in eHA's template geometry (W-REP-016). */
export const downloadAttendanceSession = (sessionId: string) =>
  downloadBinary(`/attendance-sessions/${sessionId}/export`, "attendance-sheet.xlsx");
export const createAttendanceSession = (
  body: {
    community?: string;
    project?: string;
    activity_title: string;
    activity_location?: string;
    activity_start?: string | null;
    activity_end?: string | null;
    attendees: AttendeeRow[];
  } & ActivityAnchor,
) => api<AttendanceSessionDetail>(`/attendance-sessions`, { method: "POST", body: JSON.stringify(body) });

// MON-04 path (c) — AI Tier B paper digitization (W-MON04-100, FR-W-062)
export type ExtractState = "uploaded" | "extracting" | "ready_for_review" | "committed" | "rejected" | "failed";

export interface ExtractCell {
  value: string | boolean | number | null;
  /** The model's own 0–1 confidence. Highlights a cell; never gates a commit
   * (P-ADR-007 — the prototype's misread name scored 0.88). */
  confidence: number;
  /** What the model read, frozen. Every edit overwrites `value` and leaves this. */
  extracted: string | boolean | number | null;
  edited: boolean;
}

export interface ExtractRow {
  row_id: string;
  /** The bundle-wide display position, so row 137 of sixteen sheets says 137. */
  index: number;
  /** Which page of the bundle this row was read off (phase 41). */
  page: string | null;
  page_number: number;
  /** Position within that page — what the page rail counts. */
  page_row_index: number;
  cells: Record<string, ExtractCell>;
  visited_at: string | null;
}

/** One photographed page of a bundle (phase 41). A CoMM-R register runs to
 *  continuation sheets, and the page is the unit that fails, gets re-shot and gets
 *  re-read on its own — so fifteen good transcriptions never ride on the worst
 *  photograph. */
export interface ExtractPage {
  id: string;
  page_number: number;
  state: "uploaded" | "extracting" | "extracted" | "failed";
  state_label: string;
  row_count: number;
  model_tag: string;
  prompt_version: string;
  error: string;
  /** ≤15-min signed URL (P-ADR-008); re-minted on every read. */
  source_image_url: string;
}

export interface ExtractFlag {
  id: string;
  code: string;
  severity: "error" | "warning" | "info";
  row_id: string | null;
  row_index: number | null;
  /** Set on a flag about a *page* rather than a row — a page that came back empty. */
  page_number: number | null;
  column: string;
  message: string;
  visited_at: string | null;
}

export interface ExtractColumn {
  key: string;
  label: string;
  type: "text" | "number" | "boolean";
  hint: string;
}

export interface AttendanceExtractSummary {
  id: string;
  community: string | null;
  project: string | null;
  activity_title: string;
  activity_location: string;
  activity_start: string | null;
  activity_end: string | null;
  activity_source: ActivitySource;
  activity_row_id: string | null;
  state: ExtractState;
  row_count: number;
  page_count: number;
  flag_count: number;
  unvisited_row_count: number;
  unvisited_flag_count: number;
  /** The server's own answer to "may I commit?" — the button mirrors it so a
   * disabled control and a refused request can never disagree. */
  can_commit: boolean;
  model_tag: string;
  prompt_version: string;
  error: string;
  rejection_reason: string;
  committed_session: string | null;
  created_at: string;
}

export interface AttendanceExtractDetail extends AttendanceExtractSummary {
  rows: ExtractRow[];
  header: { stated_total?: { value: number | null; confidence: number } };
  flags: ExtractFlag[];
  columns: ExtractColumn[];
  reviewed_by: { user_name?: string; at?: string };
  commit_diff: { rows_committed?: number; cells_edited?: number; changes?: { row: number; column: string; from: unknown; to: unknown }[] };
  preprocessing: { steps?: string[]; deskew_degrees?: number; opencv?: boolean };
  review_blockers: string[];
  /** The bundle's pages, in order, each with its own signed URL. */
  pages: ExtractPage[];
}

export interface ExtractReviewPayload {
  /** The full row list in display order: omit a row_id to delete that row, send a
   * row without one to add a row the model missed. */
  rows: { row_id?: string; page?: string | null; values: Record<string, unknown> }[];
  visited_rows?: string[];
  visited_flags?: string[];
  stated_total?: number | null;
}

/**
 * Whether a bundle still has something landing (phase 41).
 *
 * The bundle's own state is not enough any more: one that gained a late page stays
 * `ready_for_review` while that page reads — deliberately, so the reviewer is not thrown
 * out of the pages they are part-way through — so a screen watching only the state would
 * never see the new rows arrive. Neither a page **nor a bundle** at `uploaded` is
 * in flight: that is a sheet parked from a phone with no job behind it, waiting for
 * somebody to start it, and polling it would poll for ever.
 */
export const extractIsSettling = (extract?: { state: ExtractState; pages?: { state: string }[] } | null): boolean =>
  !!extract && (extract.state === "extracting" || (extract.pages ?? []).some((page) => page.state === "extracting"));

export const listAttendanceExtracts = (communityId?: string) =>
  api<AttendanceExtractSummary[]>(`/attendance-extracts${communityId ? `?community=${communityId}` : ""}`);

export const getAttendanceExtract = (extractId: string) => api<AttendanceExtractDetail>(`/attendance-extracts/${extractId}`);

/** The transcription mid-review as Excel — each row carrying the page it was read from
 *  and any flag still open. The workbook's first row says it is not committed. */
export const downloadAttendanceExtract = (extractId: string) =>
  downloadBinary(`/attendance-extracts/${extractId}/export`, "attendance-transcription.xlsx");

export const requestAttendanceExtract = (
  body: {
    /** One page, or `source_images` for a bundle of continuation sheets (phase 41). */
    source_image?: string;
    source_images?: string[];
    community?: string;
    project?: string;
    activity_title: string;
    activity_location?: string;
    activity_start?: string | null;
    activity_end?: string | null;
  } & ActivityAnchor,
) => api<AttendanceExtractDetail>(`/attendance-extracts`, { method: "POST", body: JSON.stringify(body) });

/** Ask the model to read a sheet that is already parked.
 *
 * The endpoint has existed since the device could park one, but the web never called
 * it — so a handset-parked sheet had no way forward on this screen at all. Answers
 * `SERVICE_UNAVAILABLE` with Tier B off, and the reviewer types it in instead. */
export const digitizeAttendanceExtract = (extractId: string) =>
  api<AttendanceExtractDetail>(`/attendance-extracts/${extractId}/digitize`, { method: "POST" });

export const saveAttendanceExtractReview = (extractId: string, body: ExtractReviewPayload) =>
  api<AttendanceExtractDetail>(`/attendance-extracts/${extractId}`, { method: "PATCH", body: JSON.stringify(body) });

export const commitAttendanceExtract = (extractId: string) =>
  api<{ extract: AttendanceExtractDetail; session: AttendanceSessionDetail }>(`/attendance-extracts/${extractId}/commit`, { method: "POST" });

export const rejectAttendanceExtract = (extractId: string, reason: string) =>
  api<AttendanceExtractDetail>(`/attendance-extracts/${extractId}/reject`, { method: "POST", body: JSON.stringify({ reason }) });

/** Append pages to a bundle already handed in. */
export const addAttendanceExtractPages = (extractId: string, sourceImages: string[]) =>
  api<AttendanceExtractDetail>(`/attendance-extracts/${extractId}/pages`, { method: "POST", body: JSON.stringify({ source_images: sourceImages }) });

/** Re-photograph one page in place, keeping every other page's transcription. */
export const replaceAttendanceExtractPage = (extractId: string, pageId: string, sourceImage: string) =>
  api<AttendanceExtractDetail>(`/attendance-extracts/${extractId}/pages/${pageId}`, { method: "PATCH", body: JSON.stringify({ source_image: sourceImage }) });

/** Drop a page shot twice. The pages after it are renumbered so the bundle stays 1..n. */
export const removeAttendanceExtractPage = (extractId: string, pageId: string) =>
  api<AttendanceExtractDetail>(`/attendance-extracts/${extractId}/pages/${pageId}`, { method: "DELETE" });

// MON-05 Program Dissemination Checklist
export const listDisseminationChecklists = () => api<DisseminationChecklist[]>(`/dissemination-checklists`);

export const createDisseminationChecklist = (body: { rows?: TrackerRow[] }) =>
  api<DisseminationChecklist>(`/dissemination-checklists`, { method: "POST", body: JSON.stringify(body) });

export const patchDisseminationRow = (checklistId: string, rowId: string, rowVersion: number, changes: Record<string, unknown>) =>
  api<{ row: TrackerRow; diff: Record<string, unknown> }>(`/dissemination-checklists/${checklistId}/rows/${rowId}`, {
    method: "PATCH",
    body: JSON.stringify({ row_version: rowVersion, changes }),
  });

export const addDisseminationRow = (checklistId: string, values: Record<string, unknown>) =>
  api<{ row: TrackerRow }>(`/dissemination-checklists/${checklistId}/rows`, { method: "POST", body: JSON.stringify({ values }) });

/**
 * Remove a checklist. The row-change trail survives it on purpose — the record
 * that work happened outlives the container it happened in (see the service).
 */
export const deleteDisseminationChecklist = (checklistId: string) => api<null>(`/dissemination-checklists/${checklistId}`, { method: "DELETE" });

/**
 * A roll-up as chips, in the order the server sent (the option list's own order).
 *
 * Shared by the tracker grid and the dissemination checklist because both used to
 * hardcode the same three chips. `labels` comes from `useOptionLabels`, which covers
 * retired items too — a status no longer offered can still be *held* by a row, and it
 * must be counted and named rather than dropped. A code with no label at all falls back
 * to the code itself: honest, and visible enough that somebody fixes the list.
 */
export const rollupChips = (rollup: StatusRollup, labels: Record<string, string> = {}) =>
  Object.entries(rollup).map(([code, value]) => ({ label: labels[code] ?? code, value }));
