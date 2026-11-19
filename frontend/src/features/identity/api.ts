import { api, type Envelope } from "@/lib/api/client";
import { toQuery, type ListFilters } from "@/lib/use-list-filters";

export interface RoleRef {
  id: string;
  name: string;
}

/** A project a user is assigned to (W-SYS-024). */
export interface ProjectRef {
  id: string;
  name?: string;
  status?: string;
  states?: { id: string; code: string; name: string }[];
}

export interface UserRow {
  id: string;
  email: string;
  first_name: string;
  last_name: string;
  full_name: string;
  phone?: string;
  language: string;
  is_active: boolean;
  is_superuser: boolean;
  is_locked: boolean;
  locked_until: string | null;
  roles: RoleRef[];
  /** Empty means this account cannot sign in on a handset (W-SYS-025). */
  projects: ProjectRef[];
  created_at: string;
}

export interface RoleRow {
  id: string;
  name: string;
  description: string;
  permissions: string[];
  is_system: boolean;
  user_count: number;
  created_at: string;
}

export interface PermissionEntry {
  code: string;
  label: string;
}

export interface CreateUserInput {
  email: string;
  password: string;
  first_name?: string;
  last_name?: string;
  phone?: string;
  role_ids?: string[];
  /** Assign at invite time — without one, a field worker cannot sign in at all. */
  project_ids?: string[];
}

export interface RoleInput {
  name: string;
  description?: string;
  permissions: string[];
}

export const listUsers = (filters?: ListFilters) => api<UserRow[]>(`/identity/users${toQuery(filters)}`);
export const createUser = (input: CreateUserInput) => api<UserRow>("/identity/users", { method: "POST", body: JSON.stringify(input) });
export const updateUser = (id: string, input: Partial<CreateUserInput> & { is_active?: boolean }) =>
  api<UserRow>(`/identity/users/${id}`, { method: "PATCH", body: JSON.stringify(input) });
/** Reversible switch-off. `DELETE` on the detail route means deactivate, not remove. */
export const deactivateUser = (id: string) => api<null>(`/identity/users/${id}`, { method: "DELETE" });
export const reactivateUser = (id: string) => updateUser(id, { is_active: true });
/** Removes the account from the platform; the row survives so the audit trail keeps its subject. */
export const archiveUser = (id: string) => api<null>(`/identity/users/${id}/archive`, { method: "POST" });
export const unlockUser = (id: string) => api<UserRow>(`/identity/users/${id}/unlock`, { method: "POST" });
/** Replace a user's project assignments (W-SYS-024). PUT, because the body is the whole set
 *  and an empty list is an instruction — stand this person down — not a no-op. */
export const setUserProjects = (id: string, projectIds: string[]) =>
  api<ProjectRef[]>(`/identity/users/${id}/projects`, { method: "PUT", body: JSON.stringify({ project_ids: projectIds }) });

export const listRoles = (filters?: ListFilters) => api<RoleRow[]>(`/identity/roles${toQuery(filters)}`);
export const createRole = (input: RoleInput) => api<RoleRow>("/identity/roles", { method: "POST", body: JSON.stringify(input) });
export const updateRole = (id: string, input: Partial<RoleInput>) => api<RoleRow>(`/identity/roles/${id}`, { method: "PATCH", body: JSON.stringify(input) });
export const deleteRole = (id: string) => api<null>(`/identity/roles/${id}`, { method: "DELETE" });
export const listPermissions = () => api<PermissionEntry[]>("/identity/permissions");

export type { Envelope };
