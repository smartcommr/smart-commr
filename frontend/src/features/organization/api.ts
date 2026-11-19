import { api } from "@/lib/api/client";

export interface ComplianceElement {
  key: string;
  label: string;
  supplied: boolean;
  mov_media_ids: string[];
}

export interface Compliance {
  supplied: number;
  total: number;
  percent: number;
  elements: ComplianceElement[];
}

export interface OrgProfile {
  org_name: string;
  logo_media_id: string | null;
  logo_url: string | null;
  profile: Record<string, unknown>;
  compliance: Compliance;
}

export interface ElementSupply {
  content?: unknown;
  supplied?: boolean;
  mov_media_ids?: string[];
}

export interface ProfilePatch {
  org_name?: string;
  logo_media_id?: string;
  elements?: Record<string, ElementSupply>;
}

export const getOnboardingStatus = () => api<{ onboarding_required: boolean; org_name: string }>("/organization/onboarding-status");
export const getProfile = () => api<OrgProfile>("/organization/profile");
export const patchProfile = (body: ProfilePatch) => api<OrgProfile>("/organization/profile", { method: "PATCH", body: JSON.stringify(body) });

export interface ToR {
  id: string | null;
  version: number;
  is_active: boolean;
  position_title: string;
  location_state: string | null;
  location_lga: string | null;
  employment_type: string;
  reports_to: string;
  job_summary: string;
  key_responsibilities: string[];
  qualifications: string[];
  skill_requirements: string;
}

export const getToR = () => api<ToR>("/tor");
export const patchToR = (body: Partial<ToR>) => api<ToR>("/tor", { method: "PATCH", body: JSON.stringify(body) });
export const getToRVersions = () => api<ToR[]>("/tor/versions");
