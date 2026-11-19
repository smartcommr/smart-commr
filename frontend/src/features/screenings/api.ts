import { api } from "@/lib/api/client";
import { downloadBinary } from "@/lib/api/download";

export interface Screening {
  id: string;
  mobilizer: string | null;
  name: string;
  phone: string;
  email: string;
  state: string | null;
  lga: string | null;
  ward: string | null;
  settlement_name: string;
  experience_band: string;
  qualifications: string[];
  /** A `disciplines` option code; blank for screenings captured before MOB-02 v3. */
  discipline: string;
  languages: string[];
  created_at: string;
  from_mobile: boolean;
}

export interface ScreeningDetail extends Screening {
  state_name: string;
  lga_name: string;
  ward_name: string;
  date_of_birth: string | null;
  residential_address: string;
  settlement: string | null;
  trainings: string[];
  core_skills: string[];
  it_skills: string[];
  applications: string[];
  details: Record<string, unknown>;
}

export interface ScreeningSummary {
  total: number;
  by_qualification: Record<string, number>;
  by_discipline: Record<string, number>;
  by_experience: Record<string, number>;
  by_lga: Record<string, number>;
}

export interface ScreeningList {
  results: Screening[];
  summary: ScreeningSummary;
}

export interface ScreeningInput {
  /** Set when captured inside a project hub; the mobile path derives it from the submission. */
  project?: string;
  name: string;
  phone: string;
  email?: string;
  date_of_birth?: string | null;
  residential_address?: string;
  state?: string | null;
  lga?: string | null;
  ward?: string | null;
  settlement?: string | null;
  settlement_name?: string;
  experience_band?: string;
  qualifications?: string[];
  discipline?: string;
  trainings?: string[];
  languages?: string[];
  core_skills?: string[];
  it_skills?: string[];
  applications?: string[];
}

// `project` accepts a project id or the literal "unassigned" — the screenings
// captured before the anchor existed are exactly the ones somebody has to find.
export type ScreeningFilters = Partial<Record<"project" | "state" | "lga" | "ward" | "experience_band" | "qualification" | "discipline" | "language" | "search", string>>;

export function listScreenings(filters: ScreeningFilters) {
  const qs = new URLSearchParams(Object.entries(filters).filter(([, v]) => v) as [string, string][]).toString();
  return api<ScreeningList>(`/screenings${qs ? `?${qs}` : ""}`);
}

export const getScreening = (id: string) => api<ScreeningDetail>(`/screenings/${id}`);

export const createScreening = (body: ScreeningInput) => api<ScreeningDetail>("/screenings", { method: "POST", body: JSON.stringify(body) });

export const deleteScreening = (id: string) => api<null>(`/screenings/${id}`, { method: "DELETE" });

export const downloadScreeningPdf = (id: string, name: string) => downloadBinary(`/screenings/${id}/export.pdf`, `screening-${name}.pdf`);
