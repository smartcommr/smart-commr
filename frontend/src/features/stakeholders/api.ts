import { api } from "@/lib/api/client";
import { downloadBinary } from "@/lib/api/download";

export interface Stakeholder {
  id: string;
  community: string;
  name: string;
  sex: string;
  age_category: string;
  title_designation: string;
  role_in_community: string;
  contact: string;
  is_primary: boolean;
  is_secondary: boolean;
  is_key: boolean;
  influence_level: string;
  interest_level: string;
  quadrant: string;
  quadrant_label: string;
  reason: string;
  reason_prompt: string;
  engagement_strategy: string[];
  notes: string;
  created_at: string;
  from_mobile: boolean;
}

export interface StakeholderInput {
  name: string;
  sex?: string;
  age_category?: string;
  title_designation?: string;
  role_in_community?: string;
  contact?: string;
  is_primary?: boolean;
  is_secondary?: boolean;
  is_key?: boolean;
  influence_level: string;
  interest_level: string;
  reason?: string;
  engagement_strategy?: string[];
  notes?: string;
}

export interface MatrixChip {
  id: string;
  name: string;
  role: string;
  influence_level: string;
  interest_level: string;
}

export interface MatrixQuadrant {
  key: string;
  label: string;
  stakeholders: MatrixChip[];
}

export interface StakeholderMatrix {
  community: string;
  stakeholder_count: number;
  quadrants: MatrixQuadrant[];
}

export const listStakeholders = (communityId: string, filters: { quadrant?: string; search?: string } = {}) => {
  const qs = new URLSearchParams(Object.entries(filters).filter(([, v]) => v) as [string, string][]).toString();
  return api<Stakeholder[]>(`/communities/${communityId}/stakeholders${qs ? `?${qs}` : ""}`);
};

export const createStakeholder = (communityId: string, body: StakeholderInput) =>
  api<Stakeholder>(`/communities/${communityId}/stakeholders`, { method: "POST", body: JSON.stringify(body) });

export const updateStakeholder = (communityId: string, id: string, body: Partial<StakeholderInput>) =>
  api<Stakeholder>(`/communities/${communityId}/stakeholders/${id}`, { method: "PATCH", body: JSON.stringify(body) });

export const deleteStakeholder = (communityId: string, id: string) =>
  api<null>(`/communities/${communityId}/stakeholders/${id}`, { method: "DELETE" });

export const getStakeholderMatrix = (communityId: string) => api<StakeholderMatrix>(`/communities/${communityId}/stakeholder-matrix?format=json`);

export const downloadStakeholderReport = (communityId: string) => downloadBinary(`/communities/${communityId}/stakeholders/export.pdf`, "stakeholder-analysis.pdf");

export const downloadMatrix = (communityId: string, format: "jpeg" | "pdf") =>
  downloadBinary(`/communities/${communityId}/stakeholder-matrix?format=${format}`, `stakeholder-matrix.${format === "jpeg" ? "jpg" : "pdf"}`);
