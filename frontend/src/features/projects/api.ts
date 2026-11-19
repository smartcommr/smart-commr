import { api } from "@/lib/api/client";
import { toQuery, type ListFilters } from "@/lib/use-list-filters";
import { downloadBinary } from "@/lib/api/download";
import { uploadImport } from "@/lib/api/import";

/** A state a project covers (W-SYS-023). */
export interface ProjectStateRef {
  id: string;
  code: string;
  name: string;
}

export interface Project {
  id: string;
  name: string;
  programme_type: string;
  start_date: string | null;
  end_date: string | null;
  status: string;
  community_count: number;
  state_count: number;
  /** Detail reads only — the list shape carries `state_count` instead. */
  states?: ProjectStateRef[];
  /** Returned by an update that narrowed the states under existing communities. */
  communities_outside_scope?: number;
}

export const PROJECT_STATUSES = [
  { value: "active", label: "Active" },
  { value: "inactive", label: "Inactive" },
  { value: "paused", label: "Paused" },
];

export interface Influencer {
  id?: string;
  name: string;
  title_role?: string;
  contact?: string;
  influence_level?: string;
}

export interface CommunityOrg {
  id?: string;
  org_name: string;
  org_type?: string;
  active?: boolean;
}

export interface Community {
  id: string;
  project: string;
  state: string;
  lga: string;
  ward: string;
  /** Geo names, detail responses only — the list payload carries the ids alone. */
  state_name?: string;
  lga_name?: string;
  ward_name?: string;
  settlement: string | null;
  settlement_name: string;
  estimated_population: number | null;
  accessibility_status: string;
  security_situation: string;
  geo_latitude: number | null;
  geo_longitude: number | null;
  geo_accuracy_m: number | null;
  volunteer_count: number;
  created_at: string;
  profile?: Record<string, unknown>;
  influencers?: Influencer[];
  organizations?: CommunityOrg[];
}

export interface CommunityInput {
  state: string;
  lga: string;
  ward: string;
  settlement_name: string;
  estimated_population?: number | null;
  accessibility_status?: string;
  security_situation?: string;
  geo_latitude?: number | null;
  geo_longitude?: number | null;
  geo_accuracy_m?: number | null;
  volunteer_count?: number;
  // The MOB-04 answers that are not columns — road_accessibility, transport_means,
  // structures, nearby_communities, priority_needs. The mobile materializer fills
  // the same blob, so web CRUD writing here keeps one shape per community instead
  // of a second, web-only place to look.
  profile?: Record<string, unknown>;
  influencers?: Influencer[];
  organizations?: CommunityOrg[];
}

/** Create/update body — `state_ids` is the write shape of `states` (W-SYS-023). */
export type ProjectInput = Partial<Omit<Project, "states">> & { state_ids?: string[] };

export const listProjects = (filters?: ListFilters) => api<Project[]>(`/projects/${toQuery(filters)}`);
export const createProject = (body: ProjectInput) => api<Project>("/projects/", { method: "POST", body: JSON.stringify(body) });
export const updateProject = (id: string, body: ProjectInput) => api<Project>(`/projects/${id}`, { method: "PATCH", body: JSON.stringify(body) });
export const getProject = (id: string) => api<Project>(`/projects/${id}`);

export const listCommunities = (projectId: string, filters?: ListFilters) => api<Community[]>(`/projects/${projectId}/communities${toQuery(filters)}`);
export const getCommunity = (id: string) => api<Community>(`/communities/${id}`);

/**
 * The community's own MOB-04 record as a document — PDF or Word (W-MOB04-050).
 *
 * Through the API client, **not** an `<a href>`: the access token lives in memory
 * (W-SYS-001), so a plain link sends no Authorization header and the endpoint
 * answers 401. A single rendered document, so this streams directly rather than
 * going through the job-and-poll path `ExportMenu` uses for tabular list exports.
 */
export const downloadCommunityProfile = (communityId: string, format: "pdf" | "docx") =>
  downloadBinary(`/communities/${communityId}/profile/export?format=${format}`, `community-profile.${format}`);
export const createCommunity = (projectId: string, body: CommunityInput) =>
  api<Community>(`/projects/${projectId}/communities`, { method: "POST", body: JSON.stringify(body) });

export interface ExportJob {
  id: string;
  resource: string;
  format: string;
  status: string;
  row_count: number;
  download_url: string | null;
  error: string;
}

export const startExport = (resource: string, format: "csv" | "xlsx", filters: Record<string, string>) => {
  const params = new URLSearchParams({ format, ...filters }).toString();
  return api<ExportJob>(`/exports/${resource}?${params}`, { method: "POST" });
};
export const getExportJob = (id: string) => api<ExportJob>(`/exports/jobs/${id}`);

// The bytes come from `downloadBinary("/exports/jobs/<id>/download", …)`. There used
// to be a hand-rolled `downloadUrl` here that fetched `job.download_url` — the
// presigned media URL — with `headers: getAccessToken() ? {} : {}`, a ternary whose
// branches were identical, and no `res.ok` check, so a 403 from an expired signature
// was saved to disk as the .csv. Deleted rather than repaired: the download is
// same-origin now, and `downloadBinary` is the one sanctioned path (CLAUDE.md).

/** Phase 52: communities from a filled-in template. A duplicate (same state, LGA,
 * ward and name in the project) is refused, against the project and within the file. */
export const downloadCommunityImportTemplate = (projectId: string) =>
  downloadBinary(`/projects/${projectId}/communities/import/template.xlsx`, "communities-import.xlsx");
export const importCommunityFile = (projectId: string, file: File, commit: boolean) => uploadImport(`/projects/${projectId}/communities/import`, file, commit);
