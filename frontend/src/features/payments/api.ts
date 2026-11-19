import { api } from "@/lib/api/client";
import { downloadBinary } from "@/lib/api/download";

// REP-03 payment sheets (W-REP-006). Shapes mirror reporting.services.PaymentService.
// The endpoints declare `responses={200: None}`, so these types are hand-kept like
// the rest of the reports surface — never invented: every field below is returned by
// `PaymentService._serialize`.

export type PaymentSheetStatus = "awaiting_attendance" | "draft" | "rejected" | "finalized";

/** How the sheet came into being — provenance, never eligibility (W-REP-013). A
 * `web` sheet was prefilled from a session finance picked and is correct by
 * construction; a `field` sheet was typed at the venue and had to be matched against
 * the attendance for its activity. */
export type PaymentSheetSource = "web" | "field";

/** One payee the attendance sheet does not account for, as finance reads it. */
export interface UnmatchedPayee {
  position: number;
  full_name: string;
  code: string;
  message: string;
}

/** The verdict of matching this sheet's payees against its activity's attendance.
 * `outcome` is why the sheet is in the state it is in. */
export interface PaymentValidation {
  outcome?: "prefilled" | "awaiting" | "matched" | "rejected";
  checked_at?: string;
  session?: string;
  payee_count?: number;
  attendee_count?: number;
  matched?: number;
  unmatched?: UnmatchedPayee[];
  /** A rejected sheet a later re-check found clean. Its submission stays rejected —
   * `rejected` is terminal for a record, and reopening it would promise the worker a
   * second verdict that is not coming. */
  recovered_from_rejection?: boolean;
}

/** A committed attendance session the sheet can be built from (FR-W-071 trigger). */
export interface SessionOption {
  id: string;
  activity_title: string;
  activity_location: string;
  activity_start: string | null;
  activity_end: string | null;
  community: string | null;
  community_name: string;
  project: string | null;
  source: string;
  attendee_count: number;
  /** The sheet this session already has, if any — link to it rather than hide it. */
  payment_sheet: string | null;
}

export interface PaymentRow {
  id: string;
  attendee: string | null;
  position: number;
  full_name: string;
  designation: string;
  /** Masked (tail only) unless the session holds `manage_payments`. */
  phone: string;
  account_name: string;
  /** Masked (last four) unless the session holds `manage_payments`. */
  account_number: string;
  bank_name: string;
  amount: number;
  signature_present: boolean;
  excluded: boolean;
  exclusion_reason: string;
  masked: boolean;
  /** What this payable row still needs before the sheet can be finalized. */
  missing_fields: string[];
}

export interface PaymentSheetSummary {
  id: string;
  /** Null while a field sheet waits for the attendance for its activity. */
  attendance_session: string | null;
  project: string | null;
  community: string | null;
  activity_title: string;
  activity_location: string;
  activity_start: string | null;
  activity_end: string | null;
  activity_source: "action_plan" | "transition_roadmap" | "unplanned";
  activity_row_id: string | null;
  status: PaymentSheetStatus;
  status_label: string;
  source: PaymentSheetSource;
  submission: string | null;
  validation: PaymentValidation;
  /** The server's own answer to "may I freeze this?" — the button mirrors it so a
   * disabled control and a refused request can never disagree. */
  can_finalize: boolean;
  notes: string;
  finalized_by: { user_name?: string; at?: string; total_amount?: number; paid_count?: number };
  row_count: number;
  paid_count: number;
  excluded_count: number;
  total_amount: number;
  signatures_present: number;
  incomplete_count: number;
  /** True when this response came back with account numbers masked. */
  masked: boolean;
  created_at: string;
  updated_at: string | null;
}

export interface PaymentSheetDetail extends PaymentSheetSummary {
  rows: PaymentRow[];
}

export interface PaymentRowPatch {
  id: string;
  phone?: string;
  account_name?: string;
  account_number?: string;
  bank_name?: string;
  amount?: number;
  signature_present?: boolean;
  excluded?: boolean;
  exclusion_reason?: string;
}

function query(params: Record<string, string | undefined>): string {
  const p = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => v && p.set(k, v));
  const qs = p.toString();
  return qs ? `?${qs}` : "";
}

export const listPaymentSessions = (project?: string) => api<SessionOption[]>(`/payments/sessions${query({ project })}`);

export const listPaymentSheets = (filters: { project?: string; community?: string; status?: string; search?: string } = {}) => api<PaymentSheetSummary[]>(`/payments${query(filters)}`);

export const getPaymentSheet = (sheetId: string) => api<PaymentSheetDetail>(`/payments/${sheetId}`);

export const createPaymentSheet = (body: { attendance_session: string; notes?: string }) =>
  api<PaymentSheetDetail>("/payments", { method: "POST", body: JSON.stringify(body) });

export const updatePaymentSheet = (sheetId: string, body: { notes?: string; rows?: PaymentRowPatch[] }) =>
  api<PaymentSheetDetail>(`/payments/${sheetId}`, { method: "PATCH", body: JSON.stringify(body) });

export const finalizePaymentSheet = (sheetId: string) => api<PaymentSheetDetail>(`/payments/${sheetId}/finalize`, { method: "POST" });

/** Re-run the attendance check on a held or rejected sheet (W-REP-013). The manual
 * counterpart to the automatic check that fires when a session commits. */
export const revalidatePaymentSheet = (sheetId: string) => api<PaymentSheetDetail>(`/payments/${sheetId}/revalidate`, { method: "POST" });

export const deletePaymentSheet = (sheetId: string) => api<null>(`/payments/${sheetId}`, { method: "DELETE" });

/** Streams the finance artifact. Server-side audited; `manage_payments` only. */
export const downloadPaymentSheet = (sheetId: string, format: "xlsx" | "pdf") =>
  downloadBinary(`/payments/${sheetId}/export?format=${format}`, `payment-sheet.${format}`);

/** The transcription mid-review, in eHA's payment template (W-REP-016). Finance only,
 *  written unmasked, and the workbook's first row says it is not committed. */
export const downloadPaymentExtract = (extractId: string) =>
  downloadBinary(`/payment-extracts/${extractId}/export`, "payment-transcription.xlsx");

// --- display helpers ------------------------------------------------------- //
export const STATUS_VARIANT: Record<PaymentSheetStatus, "outline" | "success" | "warning" | "destructive"> = {
  awaiting_attendance: "warning",
  draft: "outline",
  rejected: "destructive",
  finalized: "success",
};

export const SOURCE_LABEL: Record<PaymentSheetSource, string> = { web: "Web", field: "Field" };

/** The two states that mean "not checked against an attendance sheet yet", and so
 * the two a re-check can act on. */
export const RECHECKABLE: PaymentSheetStatus[] = ["awaiting_attendance", "rejected"];

/** One sentence saying why a sheet is where it is — the reason finance needs, not
 * the status they can already see. */
export function statusExplanation(sheet: Pick<PaymentSheetSummary, "status" | "source" | "validation">): string {
  const unmatched = sheet.validation?.unmatched ?? [];
  switch (sheet.status) {
    case "awaiting_attendance":
      return "Filed from the field before the attendance for this activity reached the server. It is checked automatically the moment that attendance is committed.";
    case "rejected":
      return unmatched.length === 1
        ? `${unmatched[0].full_name || `Row ${unmatched[0].position}`} is not accounted for by the attendance sheet for this activity.`
        : `${unmatched.length} payees are not accounted for by the attendance sheet for this activity.`;
    case "finalized":
      return "Frozen — this is the disbursement record.";
    default:
      return sheet.source === "field" ? "Payees matched to the attendance for this activity. Complete the bank details to finalize." : "Prefilled from the session's attendees.";
  }
}

/** ₦ with thousands separators and no decimals — amounts are whole naira. */
export const naira = (amount: number | null | undefined) => `₦${(amount ?? 0).toLocaleString()}`;

/** NUBAN is exactly ten digits (common/validators.validate_nuban). */
export const isNuban = (value: string) => /^\d{10}$/.test(value);

/** NG 11-digit local format (common/validators.validate_ng_phone_number). */
export const isNgPhone = (value: string) => /^0[789][01]\d{8}$/.test(value);

// --- REP-03 path (c): the photographed payment sheet (W-REP-014) ----------- //
export type PaymentExtractState = "uploaded" | "extracting" | "ready_for_review" | "committed" | "rejected" | "failed";

export interface PaymentExtractCell {
  value: string | number | boolean | null;
  /** The model's own 0–1 confidence. Highlights a cell; never gates a commit
   * (P-ADR-007). On this sheet it barely even highlights — the placeholder VLM
   * reports 1.00 on cells it reads wrong — so the arithmetic and format flags are
   * the real defence. */
  confidence: number;
  /** What the model read, frozen. Every edit overwrites `value` and leaves this, which
   * is what makes the commit diff a measurement. Masked too for a masked reader: the
   * extracted value is the account number as well. */
  extracted: string | number | boolean | null;
  edited: boolean;
}

export interface PaymentExtractRow {
  row_id: string;
  /** The bundle-wide display position, so row 137 of sixteen sheets says 137. */
  index: number;
  /** Which page of the bundle this row was read off (phase 41). */
  page: string | null;
  page_number: number;
  /** Position within that page — what the page rail counts. */
  page_row_index: number;
  cells: Record<string, PaymentExtractCell>;
  visited_at: string | null;
}

/** One photographed page of a bundle (phase 41). A real disbursement runs to
 *  continuation sheets — the Dambam WDC bundle is 160 payees over sixteen of them —
 *  and the page is the unit that fails, gets re-shot and gets re-read on its own. */
export interface PaymentExtractPage {
  id: string;
  page_number: number;
  state: "uploaded" | "extracting" | "extracted" | "failed";
  state_label: string;
  row_count: number;
  model_tag: string;
  prompt_version: string;
  error: string;
  /** A ≤15-min signed URL, re-minted on every read. */
  source_image_url: string;
}

export interface PaymentExtractFlag {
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

export interface PaymentExtractColumn {
  key: string;
  label: string;
  type: "text" | "number" | "boolean";
  hint?: string;
}

export interface PaymentExtractSummary {
  id: string;
  community: string | null;
  project: string | null;
  activity_title: string;
  activity_location: string;
  activity_start: string | null;
  activity_end: string | null;
  activity_source: "action_plan" | "transition_roadmap" | "unplanned";
  activity_row_id: string | null;
  state: PaymentExtractState;
  state_label: string;
  row_count: number;
  page_count: number;
  flag_count: number;
  unvisited_row_count: number;
  unvisited_flag_count: number;
  /** The server's own answer to "may I commit?" — the button mirrors it, so a
   * disabled control and a refused request can never disagree. */
  can_commit: boolean;
  model_tag: string;
  prompt_version: string;
  error: string;
  rejection_reason: string;
  committed_sheet: string | null;
  created_at: string;
}

export interface PaymentExtractDetail extends PaymentExtractSummary {
  rows: PaymentExtractRow[];
  header: { stated_total?: { value: number | null }; stated_amount?: { value: number | null } };
  flags: PaymentExtractFlag[];
  columns: PaymentExtractColumn[];
  header_fields: PaymentExtractColumn[];
  reviewed_by: { user_name?: string; at?: string };
  commit_diff: { rows_committed?: number; cells_edited?: number };
  preprocessing: Record<string, unknown>;
  review_blockers: string[];
  unvisited_rows: string[];
  unvisited_flags: string[];
  /** True when this response came back with account numbers masked. */
  masked: boolean;
  /** The bundle's pages, in order. The screen is useless without them — it exists to
   * compare a transcription with a page — so their URLs are re-minted on every read. */
  pages: PaymentExtractPage[];
}

export interface PaymentExtractReviewPayload {
  /** Omit to leave the rows alone; send `[]` to delete them all. Not the same thing —
   * a client correcting only a stated total must not wipe who gets paid. */
  rows?: { row_id?: string; page?: string | null; values: Record<string, string | number | boolean | null> }[];
  visited_rows?: string[];
  visited_flags?: string[];
  stated_total?: number | null;
  stated_amount?: number | null;
}

export const listPaymentExtracts = (filters: { community?: string; state?: string } = {}) =>
  api<PaymentExtractSummary[]>(`/payment-extracts${query(filters)}`);

export const getPaymentExtract = (extractId: string) => api<PaymentExtractDetail>(`/payment-extracts/${extractId}`);

export const digitizePaymentExtract = (extractId: string) =>
  api<PaymentExtractDetail>(`/payment-extracts/${extractId}/digitize`, { method: "POST" });

export const savePaymentExtractReview = (extractId: string, body: PaymentExtractReviewPayload) =>
  api<PaymentExtractDetail>(`/payment-extracts/${extractId}`, { method: "PATCH", body: JSON.stringify(body) });

export const commitPaymentExtract = (extractId: string) =>
  api<{ extract: PaymentExtractDetail; sheet: PaymentSheetDetail }>(`/payment-extracts/${extractId}/commit`, { method: "POST" });

export const rejectPaymentExtract = (extractId: string, reason: string) =>
  api<PaymentExtractDetail>(`/payment-extracts/${extractId}/reject`, { method: "POST", body: JSON.stringify({ reason }) });

/** Append pages to a bundle already handed in — the sixteenth sheet found in the
 *  folder, or the page a handset could not upload before the signal went. */
export const addPaymentExtractPages = (extractId: string, sourceImages: string[]) =>
  api<PaymentExtractDetail>(`/payment-extracts/${extractId}/pages`, { method: "POST", body: JSON.stringify({ source_images: sourceImages }) });

/** Re-photograph one page in place. Only that page's rows are dropped — the reviewed
 *  pages either side of it keep every correction and every check. */
export const replacePaymentExtractPage = (extractId: string, pageId: string, sourceImage: string) =>
  api<PaymentExtractDetail>(`/payment-extracts/${extractId}/pages/${pageId}`, { method: "PATCH", body: JSON.stringify({ source_image: sourceImage }) });

/** Drop a page — the same sheet photographed twice, which would otherwise pay ten
 *  people twice. The pages after it are renumbered so the bundle stays 1..n. */
export const removePaymentExtractPage = (extractId: string, pageId: string) =>
  api<PaymentExtractDetail>(`/payment-extracts/${extractId}/pages/${pageId}`, { method: "DELETE" });

/** In-flight states worth polling for — the transcription lands asynchronously. */
export const EXTRACT_IN_FLIGHT: PaymentExtractState[] = ["uploaded", "extracting"];

/**
 * Whether a bundle still has something landing (phase 41).
 *
 * The bundle's own state is not enough any more: a bundle that gained a sixteenth page
 * stays `ready_for_review` while that page reads — deliberately, so finance is not
 * thrown out of the fifteen pages they are part-way through — so a screen watching only
 * the state would never notice the new rows arrive. Neither a page **nor a bundle** sitting at
 * `uploaded` is in flight: that is a sheet parked from a phone with no job behind it,
 * waiting for somebody to start it, and polling it would poll for ever.
 */
export const extractIsSettling = (extract?: { state: PaymentExtractState; pages?: { state: string }[] } | null): boolean =>
  !!extract && (extract.state === "extracting" || (extract.pages ?? []).some((page) => page.state === "extracting"));

export const EXTRACT_STATE_VARIANT: Record<PaymentExtractState, "outline" | "warning" | "success" | "destructive"> = {
  uploaded: "warning",
  extracting: "warning",
  ready_for_review: "outline",
  committed: "success",
  rejected: "destructive",
  failed: "destructive",
};
