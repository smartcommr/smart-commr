import { api } from "@/lib/api/client";
import { downloadBinary } from "@/lib/api/download";

export interface NeedsAssessment {
  id: string;
  community: string;
  weightset_version: number;
  normalized: Record<string, number>;
  suggested_ranking: string[];
  final_ranking: string[];
  score_mismatch: boolean;
  created_at: string;
  from_mobile: boolean;
}

export interface NeedsAssessmentDetail extends NeedsAssessment {
  sections: Record<string, unknown>;
  sector_scores: Record<string, number>;
  max_possible: Record<string, number>;
  device_normalized: Record<string, number>;
  override_justification: string;
  identified_needs: Record<string, string>;
  completed_by: { name: string; org: string; designation: string; date: string | null };
}

export interface PrioritizationItem {
  need: string;
  sector?: string;
  negative_impact: string;
  actionable: string;
  resources: string;
  score: number;
  rank: number;
}

export interface Prioritization {
  id: string;
  community: string;
  assessment: string | null;
  items: PrioritizationItem[];
  created_at: string;
  from_mobile: boolean;
}

export const listAssessments = (communityId: string) => api<NeedsAssessment[]>(`/communities/${communityId}/needs-assessments`);
export const getAssessment = (communityId: string, id: string) => api<NeedsAssessmentDetail>(`/communities/${communityId}/needs-assessments/${id}`);
export const setOverride = (communityId: string, id: string, finalRanking: string[], justification: string) =>
  api<NeedsAssessmentDetail>(`/communities/${communityId}/needs-assessments/${id}`, { method: "PATCH", body: JSON.stringify({ final_ranking: finalRanking, override_justification: justification }) });
export const listPrioritizations = (communityId: string) => api<Prioritization[]>(`/communities/${communityId}/prioritizations`);
export const downloadNeedsPdf = (id: string) => downloadBinary(`/needs-assessments/${id}/export.pdf`, "needs-assessment.pdf");
