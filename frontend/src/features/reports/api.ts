import type { ActivityPhoto } from "@/features/activities/api";
import { api } from "@/lib/api/client";
import { downloadBinary } from "@/lib/api/download";

// Reports Studio response bodies aren't in schema.d.ts (the endpoints declare
// `responses={200: None}`); shapes mirror reporting.services.ReportService and
// reporting.templates_registry.

export type ReportState = "drafting" | "in_review" | "approved" | "superseded";
export type FactsState = "pending" | "building" | "ready" | "failed";
/** Where a report came from (W-REP-008): authored in the Studio, captured on a
 * handset, or synthesised by the AI tier over approved field reports. */
export type ReportSource = "web" | "field" | "synthesis";

export interface UserRef {
  id: string;
  name: string;
  email: string;
}

export interface CommunityRef {
  id: string;
  name: string;
  lga_name: string;
  state_name: string;
}

export interface TemplateCard {
  template: string;
  label: string;
  catalogue_label: string;
  description: string;
  cadence: string;
  available: boolean;
  /** Anchors the create dialog must collect first — e.g. ["tracker_row"] for REP-05. */
  scope_fields: string[];
  /** Exactly one of these anchors is required (REP-05: tracker_row | transition_row | activity_title). */
  scope_any_of?: string[];
  section_count: number;
  gates: { key: string; label: string }[];
  /** The Project Synthesis Report is drafted with AI or not at all (W-REP-011). */
  requires_ai?: boolean;
  /** Generated over the period's approved activity reports and scoped to the project,
   * a state, an LGA, chosen communities or one officer (W-REP-012): REP-01, REP-02. */
  rollup?: boolean;
}

/** A roll-up's scope as the server stores it (W-REP-012). `label` is the human
 * sentence written once at creation, with names resolved — print it, never rebuild it. */
export interface ReportScope {
  community?: string;
  communities?: string[];
  state?: string;
  lga?: string;
  submitted_by?: string;
  label?: string;
  [key: string]: unknown;
}

/** What a roll-up would be generated from right now (W-REP-012). */
export interface SourcePreview {
  template: string;
  scope_label: string;
  approved: number;
  in_review: number;
  communities_in_scope: number;
  communities_reporting: number;
  by_community: { id: string; name: string; approved: number }[];
}

/** A selectable MON-01 activity for the REP-05 anchor picker. */
export interface TrackerRowOption {
  row_id: string;
  activity: string;
  community: string;
  community_name: string;
  start_date: string;
  end_date: string;
  status: string;
}

export interface ScopeOptions {
  tracker_row?: TrackerRowOption[];
}

export interface Approval {
  gate: string;
  user: string | null;
  user_name: string;
  at: string;
  facts_version: number;
}

/** A numeral in prose that isn't in the facts document (W-REP-003). */
export interface NumericFlag {
  numeral: string;
  canonical: string;
  snippet: string;
  status: "open" | "justified";
  justification?: string;
  actor?: string;
  at?: string;
}

/** The in-flight (or finished) AI draft a section is collecting. Empty `{}` when
 * nothing has ever been drafted here. */
export interface AiJob {
  id?: string;
  /** `applied` — landed in the prose · `discarded` — the report was approved first. */
  status?: "pending" | "running" | "done" | "failed" | "applied" | "discarded";
  requested_at?: string;
  error?: string;
}

export interface ReportSection {
  key: string;
  label: string;
  help_text: string;
  ai_draftable: boolean;
  text: string;
  /** A model wrote the first version of this text. Stays true after a human edits
   * it — `edited_after_draft` records that separately (P-QA-7 provenance). */
  ai_drafted: boolean;
  model_tag: string;
  prompt_version: string;
  /** The facts version the draft was grounded in; below `facts_version` means the
   * facts have moved since and the draft is stale. */
  facts_version: number;
  drafted_at: string;
  edited_after_draft: boolean;
  /** The first version of this text was typed by a field officer on the handset
   * (W-REP-008); `submitted_text` keeps it exactly as it arrived. */
  field_authored: boolean;
  submitted_text: string;
  edited_after_submission: boolean;
  ai_job: AiJob;
  flags: NumericFlag[];
  justifications: { numeral: string; canonical: string; justification: string; actor_name: string; at: string }[];
}

/** One attendee on a cited attendance sheet, as the exports print them. */
export interface EvidenceAttendee {
  full_name: string;
  sex: string;
  sex_label?: string;
  designation: string;
  organization: string;
  phone: string;
  signature_present: boolean;
}

/** One payee on a cited payment sheet, as the report prints them.
 *
 * Deliberately **unmasked** — phone, account number and bank included. W-REP-006
 * masks these everywhere else and W-REP-015.1 records the decision to suspend that
 * inside a report, and what it costs (a facts version is immutable, so an account
 * number in one stays there). Do not add a masked variant here without changing that
 * requirement: an export whose content depends on who pressed it is the thing the
 * facts document exists to prevent. */
export interface EvidencePayee {
  full_name: string;
  sex: string;
  sex_label: string;
  designation: string;
  phone: string;
  account_name: string;
  account_number: string;
  bank_name: string;
  amount: number;
  /** `₦5,000` — formatted server-side so Word, PDF and this screen agree. */
  amount_label: string;
  signature_present: boolean;
}

/** One photographed page of a paper attendance register. */
export interface EvidenceSheetPage {
  page_number: number;
  media_id: string;
  /** The full photograph — what opening a page fetches. */
  url: string;
  /** The 400px thumbnail, falling back to `url` while an upload is still processing. */
  thumbnail_url: string;
}

/** One means of verification — an attendance session, a supervision visit, or an
 * uploaded file. The same shape is a candidate and a stored selection. */
export interface EvidenceItem {
  kind: "attendance_session" | "supervision_visit" | "media";
  id: string;
  label: string;
  date: string | null;
  /** The attendee *count*, since phase 20. */
  attendees?: number;
  /** True when this session is the attendance filed for this report's activity
   * (W-MON-04-040) rather than merely one from the same community and period.
   * Anchored sessions are pre-selected on a report's first facts build. */
  anchored?: boolean;
  /** The roster, on attendance candidates only — what the Word and PDF exports
   * print as a table under the MOV line. */
  attendee_rows?: EvidenceAttendee[];
  /** The photographed pages the roster was read off, when the session came from a
   * paper register (phase 41 — a register is a bundle, not one photograph). Signed
   * MinIO URLs, so an `<img src>` works without an Authorization header. */
  sheet_images?: EvidenceSheetPage[];
  /** The payees, on `payment_sheet` items only — what the Word and PDF exports print
   * as a table under the MOV line, beside the photographed pages (W-REP-015). */
  payee_rows?: EvidencePayee[];
  /** Payment sheets: how many were paid, the naira total, and how many rows were
   * excluded and therefore neither printed nor counted. */
  payees?: number;
  total_amount?: number;
  total_amount_label?: string;
  excluded_count?: number;
  /** Candidates only: whether this report cites it. */
  selected?: boolean;
}

export interface EvidenceElement {
  path: string;
  label: string;
  candidates: EvidenceItem[];
  /** Cited items the current facts document no longer offers (uploads, or a record
   * that fell out of the period on a rebuild) — still printed, never dropped. */
  attached: EvidenceItem[];
  selected_count: number;
  /** False until somebody has chosen; an empty selection is a decision, not this. */
  chosen: boolean;
}

/** A deterministic element: the facts value, the manager's edit, and why. */
export interface PrefillRow {
  path: string;
  label: string;
  kind: "number" | "text" | "list" | "evidence" | "rate" | "currency";
  /** Declared by the template but computable from no record — the author supplies it. */
  manual: boolean;
  /** Computed from other elements (REP-05 variance) — displayed, never edited. */
  readonly?: boolean;
  minimum: number | null;
  justification_required: boolean;
  deterministic_value: unknown;
  value: unknown;
  edited: boolean;
  justification: string;
  actor: string;
  at: string;
  deterministic_value_at_edit: unknown;
  /** Evidence elements only: the MOV menu, and how many of it this report cites. */
  candidates?: EvidenceItem[];
  selected_count?: number;
}

/** One cell of a prefill-grid — same provenance shape as a scalar element. */
export interface GridCell {
  path: string;
  deterministic_value: unknown;
  value: unknown;
  edited: boolean;
  justification: string;
  actor: string;
}

export interface PrefillGrid {
  path: string;
  label: string;
  help_text: string;
  columns: { key: string; label: string; kind: string; manual: boolean; justification_required: boolean }[];
  rows: { index: number; label: string; cells: Record<string, GridCell> }[];
}

export interface ReportSummary {
  id: string;
  template: string;
  template_label: string;
  project: string;
  project_name: string;
  period_start: string;
  period_end: string;
  scope: ReportScope;
  state: ReportState;
  state_label: string;
  title: string;
  prepared_by: string;
  facts_state: FactsState;
  /** A queued build that has gone quiet past the server's timeout — offer a retry. */
  facts_stalled: boolean;
  facts_version: number;
  open_flags: number;
  approvals: Approval[];
  created_at: string;
  updated_at: string | null;
  // --- W-REP-008/009: provenance of a field-captured report --------------- //
  source: ReportSource;
  community: CommunityRef | null;
  submitted_by: UserRef | null;
  submission_id: string | null;
  comment_count: number;
  has_enhancement: boolean;
}

/** A reviewer's remark on a report or one of its sections (W-REP-009). */
export interface ReportComment {
  id: string;
  author: UserRef | null;
  body: string;
  section_key: string | null;
  created_at: string;
  can_delete: boolean;
}

/** The worker's own grid rows (monthly activities / performance / sign-off, activity
 * next steps) — as reported, never a computed figure (W-REP-008). */
export interface FieldGrid {
  key: string;
  label: string;
  help_text: string;
  columns: { key: string; label: string; kind: string }[];
  rows: Record<string, unknown>[];
}

/** The AI-enhanced narrative of a field report (W-REP-011, phase 37). `{}` when none. */
export type EnhancementStatus = "pending" | "running" | "ready" | "partial" | "failed";

export interface EnhancedSection {
  text: string;
  flags: NumericFlag[];
  status?: string;
  job_id?: string;
  edited?: boolean;
  error?: string;
}

export interface Enhancement {
  status?: EnhancementStatus;
  requested_by?: string;
  requested_at?: string;
  model_tag?: string;
  prompt_version?: string;
  facts_version?: number;
  generated_at?: string | null;
  error?: string;
  sections?: Record<string, EnhancedSection>;
}

export interface FactsProgress {
  step?: number;
  steps_total?: number;
  step_label?: string;
  queued_at?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
}

export interface ReportDetail extends ReportSummary {
  facts_progress: FactsProgress;
  facts_error: string;
  facts: {
    version: number;
    document: FactsDocument;
    versions: { version: number; builder_version: string; built_at: string }[];
  };
  sections: ReportSection[];
  prefill: PrefillRow[];
  grids: PrefillGrid[];
  gates: { key: string; label: string; recorded: boolean; approval: Approval | null }[];
  /** What a sign-off is about to attest to — empty without the tier (P-QA-7). */
  ai_drafted_sections: { section: string; model_tag: string; prompt_version: string; facts_version: number; edited_after_draft: boolean }[];
  can_approve: boolean;
  approval_blocked_reason: string;
  field_grids: FieldGrid[];
  comments: ReportComment[];
  enhancement: Enhancement;
  /** The mirrored sync record of a field report — what the handset is told. */
  submission: { id: string; state: string | null } | null;
  /** Generated roll-ups only (W-REP-012): activity reports approved after these facts
   * were built. `new > 0` is the cue to regenerate; null for every other report. */
  sources_current: { matched: number; in_facts: number; new: number } | null;
  permissions: { can_edit: boolean; can_approve: boolean; can_comment: boolean; can_export: boolean; can_enhance: boolean };
}

/** The facts document — every template's shape at once; a builder omits the blocks
 * it does not carry (reporting.facts). */
export interface FactsDocument {
  template?: string;
  builder_version?: string;
  scope?: {
    project: string;
    project_name: string;
    community: string | null;
    period_start: string;
    period_end: string;
    cadence: string;
    communities?: string[] | null;
    state?: string | null;
    lga?: string | null;
    submitted_by?: string | null;
    label?: string;
  };
  organization?: { org_name: string };
  locations_covered?: { count: number; names: string[]; communities: { id: string; settlement_name: string }[] };
  activities?: { count: number; by_status: Record<string, number>; rows: FactsActivityRow[] };
  targets?: Record<string, number>;
  achieved?: Record<string, number | null>;
  participants?: { session_count?: number; total: number; by_sex: Record<string, number>; special_need: number; without_special_need: number; matrix?: Record<string, Record<string, number>> };
  /** Roll-ups (W-REP-012): sums over the digested activity reports and the scope's coverage. */
  budget?: { amount_budgeted: number; amount_spent: number; variance: number };
  coverage?: { communities_in_scope: number; communities_reporting: number; without_reports: string[] };
  /** REP-05 names its participants block `gesi`; same shape, plus the window it counted. */
  gesi?: { session_count: number; total: number; by_sex: Record<string, number>; special_need: number; without_special_need: number; window_start?: string; window_end?: string };
  /** REP-05 activity header / REP-02 + REP-04 basic info. */
  header?: Record<string, string>;
  basic_info?: Record<string, string | null>;
  /** REP-04 deliverables (rows are rendered through the prefill-grid, not here). */
  deliverables?: { count: number; completed_count: number; rows: Record<string, unknown>[] };
  program_performance?: { rows: Record<string, unknown>[] };
  milestones?: { count: number; rows: Record<string, unknown>[] };
  feedback?: { count: number; rows: FactsNote[] };
  challenges?: { count: number; rows: (FactsNote & { source?: string; comments?: string; activity?: string })[] };
  evidence?: EvidenceItem[];
  meta?: {
    approved_only: boolean;
    sources: string[];
    notes?: string[];
    /** How the attendance was matched: `row` is the plan row's own sessions,
     * `title` an unplanned activity's title match, `inferred` the community + date
     * window fallback (REP-05 only). */
    anchor?: { mode: "row" | "title" | "inferred" | "none"; session_ids: string[] };
  };
  /** Synthesis (W-REP-011) and roll-ups (W-REP-012): what the digest holds and what its budget dropped. */
  sources?: {
    report_count: number;
    reports_matched: number;
    reports_omitted: number;
    by_template?: Record<string, number>;
    by_community?: Record<string, number>;
    by_status?: Record<string, number>;
    weekly_report_count?: number;
    weekly_reports_matched?: number;
    weekly_reports_omitted?: number;
  };
  reports?: DigestEntry[];
  /** Monthly roll-up: the month's approved weekly reports, as narrative context. */
  weekly_reports?: DigestEntry[];
}

/** One digested report inside a facts document (reporting.facts.digest_reports). */
export interface DigestEntry {
  id: string;
  template: string;
  source?: ReportSource;
  title: string;
  activity?: string;
  status?: string;
  start_date?: string;
  end_date?: string;
  community: string | null;
  community_id?: string | null;
  lga: string | null;
  state_name?: string | null;
  period_start: string;
  period_end: string;
  submitted_by: string;
  submitted_by_id?: string | null;
  scope_label?: string;
  figures?: Record<string, unknown>;
  sections?: Record<string, string>;
}

export interface FactsActivityRow {
  /** MON-01 rows (REP-05 / handover) carry `row_id`; roll-up rows carry `report_id`. */
  row_id?: string;
  report_id?: string;
  community_name: string;
  activity: string;
  objective?: string;
  start_date: string;
  end_date: string;
  status: string;
  responsible?: string;
  mov?: string;
  comments?: string;
  updated_in_period?: boolean;
  participants?: number;
  amount_spent?: number;
  submitted_by?: string;
  source?: ReportSource;
}

export interface FactsNote {
  visit?: string;
  visit_date?: string | null;
  community_name?: string;
  area?: string;
  label?: string;
  observations?: string;
  follow_up_action?: string;
}

export interface FactsDiff {
  from_version: number | null;
  to_version: number;
  added: { path: string; value: unknown }[];
  removed: { path: string; value: unknown }[];
  changed: { path: string; from: unknown; to: unknown }[];
  changed_paths: string[];
  affected_prefill_paths: string[];
}

export interface CreateReportBody {
  project: string;
  period_start: string;
  period_end: string;
  /** A synthesis carries `templates: string[]` — the filter it was generated from. */
  scope?: Record<string, string | string[]>;
  title?: string;
}

export interface UpdateReportBody {
  sections?: Record<string, { text: string }>;
  prefill_overrides?: { path: string; value?: unknown; justification?: string; reset?: boolean }[];
  title?: string;
  prepared_by?: string;
  period_start?: string;
  period_end?: string;
}

function query(params: Record<string, string | undefined>): string {
  const p = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => v && p.set(k, v));
  const qs = p.toString();
  return qs ? `?${qs}` : "";
}

export const listReportTemplates = () => api<TemplateCard[]>("/reports/templates");

/** Selectable MON-01 activities (and any future anchor) for a template + project. */
export const listScopeOptions = (template: string, project: string) => api<ScopeOptions>(`/reports/${template}/scope-options${query({ project })}`);

/** What a roll-up would digest for this period and scope — read live by the create dialog (W-REP-012). */
export const sourcePreview = (template: string, params: Record<string, string | undefined>) => api<SourcePreview>(`/reports/${template}/source-preview${query(params)}`);

export const listReports = (template: string, filters: { project?: string; state?: string; community?: string; search?: string } = {}) =>
  api<ReportSummary[]>(`/reports/${template}${query(filters)}`);

export const getReport = (template: string, reportId: string) => api<ReportDetail>(`/reports/${template}/${reportId}`);

export const createReport = (template: string, body: CreateReportBody) => api<ReportDetail>(`/reports/${template}`, { method: "POST", body: JSON.stringify(body) });

export const updateReport = (template: string, reportId: string, body: UpdateReportBody) =>
  api<ReportDetail>(`/reports/${template}/${reportId}`, { method: "PATCH", body: JSON.stringify(body) });

export const deleteReport = (template: string, reportId: string) => api<null>(`/reports/${template}/${reportId}`, { method: "DELETE" });

export const regenerateFacts = (template: string, reportId: string) => api<ReportDetail>(`/reports/${template}/${reportId}/facts`, { method: "POST" });

export const getFactsDiff = (template: string, reportId: string, params: { from?: number; to?: number } = {}) =>
  api<FactsDiff>(`/reports/${template}/${reportId}/facts-diff${query({ from: params.from?.toString(), to: params.to?.toString() })}`);

export const justifyFlag = (template: string, reportId: string, body: { section: string; numeral: string; justification: string }) =>
  api<ReportDetail>(`/reports/${template}/${reportId}/flags`, { method: "POST", body: JSON.stringify(body) });

export const submitReport = (template: string, reportId: string) => api<ReportDetail>(`/reports/${template}/${reportId}/submit`, { method: "POST" });

/** Record one sign-off gate. `signatory` is what the printed block shows (REP-02/REP-04). */
export const approveReport = (template: string, reportId: string, gate = "", signatory: { name?: string; role?: string } = {}) =>
  api<ReportDetail>(`/reports/${template}/${reportId}/approve`, {
    method: "POST",
    body: JSON.stringify({ gate, signatory_name: signatory.name ?? "", signatory_role: signatory.role ?? "" }),
  });

/**
 * Download an approved report's PDF.
 *
 * Through the API client, **not** an `<a href>`: the access token lives in memory
 * (W-SYS-001), so a plain link sends no Authorization header and the endpoint
 * answers 401 — which is exactly what it did for every user until phase 25's e2e
 * suite clicked the button. `downloadBinary` attaches the token and honours the
 * server's Content-Disposition filename, the same way the DIP Excel export does.
 */
export const downloadReportPdf = (template: string, reportId: string) => downloadBinary(`/reports/${template}/${reportId}/export.pdf`, `${template}-report.pdf`);

export type ExportVariant = "official" | "enhanced";

/** Word or PDF of an approved report; `enhanced` prints the AI-enhanced narrative (W-REP-010/011). */
export const downloadReportExport = (template: string, reportId: string, format: "docx" | "pdf", variant: ExportVariant = "official") =>
  downloadBinary(
    `/reports/${template}/${reportId}/export.${format}${variant === "enhanced" ? "?variant=enhanced" : ""}`,
    `${template}-report${variant === "enhanced" ? "-enhanced" : ""}.${format}`,
  );

// --- Field reports (W-REP-009) --------------------------------------------- //

/** Keys are the backend's query-parameter names, verbatim. `report_state` is the
 * lifecycle state; `state`/`lga`/`community` are geography ids. */
export interface FieldReportFilters {
  template?: string;
  project?: string;
  report_state?: string;
  state?: string;
  lga?: string;
  community?: string;
  submitted_by?: string;
  week?: string;
  week_from?: string;
  week_to?: string;
  month?: string;
  month_from?: string;
  month_to?: string;
  year?: string;
  period_from?: string;
  period_to?: string;
}

export interface Paged<T> {
  results: T[];
  count: number;
  limit: number;
  offset: number;
}

export const listFieldReports = (filters: FieldReportFilters, page: { limit: number; offset: number }) =>
  api<Paged<ReportSummary>>(`/reports/field${query({ ...(filters as Record<string, string | undefined>), limit: String(page.limit), offset: String(page.offset) })}`);

export const listFieldReportSubmitters = (filters: FieldReportFilters) => api<(UserRef & { count: number })[]>(`/reports/field/submitters${query(filters as Record<string, string | undefined>)}`);

export const listFieldReportCommunities = (filters: FieldReportFilters) =>
  api<(CommunityRef & { count: number })[]>(`/reports/field/communities${query(filters as Record<string, string | undefined>)}`);

export const addReportComment = (template: string, reportId: string, body: { body: string; section_key?: string | null }) =>
  api<ReportComment>(`/reports/${template}/${reportId}/comments`, { method: "POST", body: JSON.stringify(body) });

export const deleteReportComment = (template: string, reportId: string, commentId: string) =>
  api<{ id: string; deleted: boolean }>(`/reports/${template}/${reportId}/comments/${commentId}`, { method: "DELETE" });

/** An export job as the reporting module returns it — `meta` carries what a bundle
 * included and what it deliberately left out (W-REP-010). */
export interface ReportExportJob {
  id: string;
  resource: string;
  format: string;
  status: string;
  row_count: number;
  download_url: string | null;
  error: string;
  meta: { included?: number; skipped_unapproved?: number; capped?: boolean };
}

export type FieldReportBundleBody = { ids: string[] } | { filters: FieldReportFilters };

/** Start the zip of one Word document per **approved** report in the selection or the filter. */
export const startFieldReportBundle = (body: FieldReportBundleBody) =>
  api<ReportExportJob>(`/exports/field-reports?format=zip`, { method: "POST", body: JSON.stringify(body) });

export const getReportExportJob = (jobId: string) => api<ReportExportJob>(`/exports/jobs/${jobId}`);

// --- AI drafting (Tier A — optional, SAD §7.3) ----------------------------- //

/** What this instance's AI tier can do. Every AI affordance is gated on it, and
 * `{drafting: false}` is the expected answer on most instances — the flow is
 * complete without the tier (ADD-REP §1.1). */
// The capability envelope is shared with the monitoring feature's Tier-B paper path,
// so it lives in features/ai and is re-exported here for the Studio's call sites.
export { getAiCapabilities } from "@/features/ai/capabilities";
export type { AiCapabilities } from "@/features/ai/capabilities";

/** Queue a facts-grounded draft for one prose section. */
export const draftSection = (template: string, reportId: string, section: string) =>
  api<ReportDetail>(`/reports/${template}/${reportId}/draft`, { method: "POST", body: JSON.stringify({ section }) });

/** Poll for drafts a worker has finished; the server lands them and re-runs the
 * numeric post-check. `changed` names the sections whose prose just moved. */
export const collectAiDrafts = (template: string, reportId: string) =>
  api<{ jobs: (AiJob & { section: string })[]; running: number; changed: string[] }>(`/reports/${template}/${reportId}/draft`);

/** Queue a draft for every draftable section at once — the synthesis report's "Draft all" (W-REP-011). */
export const draftAllSections = (template: string, reportId: string) =>
  api<ReportDetail & { queued: string[]; skipped: string[] }>(`/reports/${template}/${reportId}/draft-all`, { method: "POST" });

// --- Enhanced narrative of a field report (W-REP-011) ----------------------- //

/** Queue the AI-enhanced narrative: every section the field officer wrote, expanded
 * against the facts. Lands in `enhancement`, never over the author's sections. */
export const queueEnhancement = (template: string, reportId: string) => api<ReportDetail>(`/reports/${template}/${reportId}/enhance`, { method: "POST" });

/** Poll for finished enhancement jobs; the server lands them with their numeric flags. */
export const collectEnhancement = (template: string, reportId: string) =>
  api<{ jobs: { section: string; id?: string; status?: string; error?: string }[]; running: number; changed: string[]; enhancement: Enhancement }>(
    `/reports/${template}/${reportId}/enhance`,
  );

/** A reviewer's fix to the enhanced text of a section (flags are recomputed). */
export const updateEnhancement = (template: string, reportId: string, sections: Record<string, { text: string }>) =>
  api<ReportDetail>(`/reports/${template}/${reportId}/enhance`, { method: "PATCH", body: JSON.stringify({ sections }) });

export const discardEnhancement = (template: string, reportId: string) => api<ReportDetail>(`/reports/${template}/${reportId}/enhance`, { method: "DELETE" });

/** Candidate MOVs per evidence element, with this report's selection marked. */
export const listReportEvidence = (template: string, reportId: string) =>
  api<{ elements: EvidenceElement[]; facts_version: number; activity_photos?: ActivityPhoto[] }>(`/reports/${template}/${reportId}/evidence`);

/** Save an evidence selection — it rides the prefill-override machinery, so the
 * choice keeps the same provenance and audit trail as an edited figure. */
export const selectEvidence = (template: string, reportId: string, path: string, items: EvidenceItem[]) =>
  updateReport(template, reportId, { prefill_overrides: [{ path, value: items.map(({ kind, id, label, date }) => ({ kind, id, label, date })) }] });

// --- Official pool (ADD-REP §1.1) ------------------------------------------ //
export interface PoolFilters {
  template?: string;
  project?: string;
  state?: string;
  period_from?: string;
  period_to?: string;
}

export const listOfficialPool = (filters: PoolFilters = {}) =>
  api<{ state: string; count: number; reports: ReportSummary[] }>(`/reports/pool${query(filters as Record<string, string | undefined>)}`);

export interface ReportChips {
  by_template: { template: string; label: string; total: number; drafting: number; in_review: number; approved: number }[];
  by_state: Record<ReportState, number>;
  total: number;
  project: string | null;
}

export const getReportChips = (project?: string) => api<ReportChips>(`/dashboards/reports${query({ project })}`);

/** Kick off the pool's tabular export (approved instances only, server-side). */
export const exportOfficialPool = (format: "csv" | "xlsx", filters: PoolFilters = {}) =>
  api<ReportExportJob>(`/exports/reports?format=${format}`, {
    method: "POST",
    body: JSON.stringify({ filters }),
  });

// --- display helpers ------------------------------------------------------- //
export const STATE_VARIANT: Record<ReportState, "outline" | "warning" | "success" | "destructive"> = {
  drafting: "outline",
  in_review: "warning",
  approved: "success",
  superseded: "destructive",
};

/** Render any facts/prefill leaf for display. */
export function showValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (Array.isArray(value)) return value.length ? value.join(", ") : "—";
  if (typeof value === "number") return value.toLocaleString();
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

/** The Monday–Sunday week containing `date`, as the default weekly period. */
export function isoWeek(date = new Date()): { period_start: string; period_end: string } {
  const day = date.getDay();
  const monday = new Date(date);
  monday.setDate(date.getDate() - ((day + 6) % 7));
  const sunday = new Date(monday);
  sunday.setDate(monday.getDate() + 6);
  const iso = (d: Date) => d.toISOString().slice(0, 10);
  return { period_start: iso(monday), period_end: iso(sunday) };
}
