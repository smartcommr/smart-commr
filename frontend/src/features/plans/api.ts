import { api } from "@/lib/api/client";
import { downloadBinary } from "@/lib/api/download";
import { uploadImport } from "@/lib/api/import";
import type { GridError } from "@/components/ui/repeatable-grid";

export type PlanKind = "action" | "resource-mobilization" | "advocacy" | "deployment" | "comms" | "transition" | "sustainability";

// Tabular (Excel/CSV) export resource key per plan (registered in reporting).
export const PLAN_EXPORT_RESOURCE: Record<PlanKind, string> = {
  action: "action-plan",
  "resource-mobilization": "resource-mobilization-plan",
  advocacy: "advocacy-plan",
  deployment: "deployment-plan",
  comms: "comms-plan",
  transition: "transition-roadmap",
  sustainability: "sustainability-plan",
};

export interface Plan {
  kind: string;
  community: string;
  status: "draft" | "final";
  /** Optimistic-concurrency token — echo it on save or the write is refused. */
  version: number;
  rows: Record<string, unknown>[];
  updated_at: string | null;
  organization_name?: string;
  completed_by?: string;
  activity_title?: string;
  activity_location?: string;
  activity_start?: string;
  activity_end?: string;
  program_title?: string;
  project_title?: string;
  project_closure_date?: string;
  /** Row counts per status **code** — keyed by whatever the option list holds, not by
   *  three fixed keys, so a status an admin adds is counted rather than dropped
   *  (W-SYS-013). Ordered by the list's `sort_order`. */
  status_rollup?: Record<string, number>;
  progress?: { by_status: Record<string, number>; contributions_total: number };
  /** Fixed, and deliberately: `readiness_status` is a closed Yes/Partly/No scale whose
   *  values carry meaning through colour (W-MOB19-010). */
  readiness?: { yes: number; partly: number; no: number };
  errors?: GridError[];
}

export interface AdvocacyPrefill {
  objectives: string[];
  stakeholders: string[];
  resources: string[];
}

export interface TransitionPrefill {
  activities: string[];
}

export interface PlanSaveBody {
  rows: Record<string, unknown>[];
  /** The version the editor loaded. Required: the grid is written wholesale, so a
   *  save without it is a save that can erase rows it never saw (FR-W-030). */
  version: number;
  /** One-way publish. Absent means "not now", never "un-publish". */
  finalize?: boolean;
  /** The one way out of `final`. */
  reopen?: boolean;
  completed_by?: string;
  activity_title?: string;
  activity_location?: string;
  activity_start?: string | null;
  activity_end?: string | null;
  program_title?: string;
  project_title?: string;
  project_closure_date?: string | null;
}

export const getPlan = (communityId: string, kind: PlanKind) => api<Plan>(`/communities/${communityId}/plans/${kind}`);

export const savePlan = (communityId: string, kind: PlanKind, body: PlanSaveBody) =>
  api<Plan>(`/communities/${communityId}/plans/${kind}`, { method: "PUT", body: JSON.stringify(body) });

export const getAdvocacyPrefill = (communityId: string) => api<AdvocacyPrefill>(`/plans/advocacy/prefill?community=${communityId}`);

export const getTransitionPrefill = (communityId: string) => api<TransitionPrefill>(`/plans/transition/prefill?community=${communityId}`);

export const downloadPlanPdf = (communityId: string, kind: PlanKind) => downloadBinary(`/communities/${communityId}/plans/${kind}/export.pdf`, `${kind}-plan.pdf`);

/** Phase 52: a plan grid's rows from a filled-in template — appended through the
 * plan's ordinary save (MOB-19's fixed areas are updated in place instead). */
export const downloadPlanImportTemplate = (communityId: string, kind: PlanKind) =>
  downloadBinary(`/communities/${communityId}/plans/${kind}/import/template.xlsx`, `${kind}-plan-import.xlsx`);
export const importPlanFile = (communityId: string, kind: PlanKind, file: File, commit: boolean) => uploadImport(`/communities/${communityId}/plans/${kind}/import`, file, commit);
