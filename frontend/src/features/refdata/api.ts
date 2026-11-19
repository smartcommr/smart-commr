import { api } from "@/lib/api/client";
import { downloadBinary } from "@/lib/api/download";
import { uploadImport } from "@/lib/api/import";
import { toQuery, type ListFilters } from "@/lib/use-list-filters";

export interface OptionItem {
  id: string;
  code: string;
  label_en: string;
  label_ha: string;
  sort_order: number;
  active: boolean;
  is_system: boolean;
  referenced_count: number;
}

export interface OptionList {
  id: string;
  code: string;
  name: string;
  description: string;
  allows_other_text: boolean;
  is_system: boolean;
  /** Relabel and reorder only — server logic compares against these exact codes. */
  closed: boolean;
  item_count: number;
  items: OptionItem[];
}

export interface GeoNode {
  id: string;
  code: string;
  name_en: string;
  name_ha: string;
  active: boolean;
  sort_order: number;
  is_system: boolean;
  referenced_count: number;
}

export interface RegistryEntry extends GeoNode {
  acronym?: string;
  facility_type?: string;
  /** Health facilities only: the LGA's id, name and state (for the edit form's cascade). */
  lga?: string | null;
  lga_name?: string;
  lga_state?: string | null;
}

/** The editable fields of a geo node or registry entry; `code` never changes. */
export interface EntryEdit {
  name_en: string;
  name_ha?: string;
  sort_order?: number;
  acronym?: string;
  facility_type?: string;
  /** Health facilities: an LGA id, or "" to clear it. */
  lga_id?: string;
}

export type { ImportReport } from "@/lib/api/import";

export type GeoKind = "states" | "lgas" | "wards" | "settlements";
export type RegistryKind = "regulatory-authorities" | "organizations" | "health-facilities";

// Option lists
export const listOptionLists = () => api<OptionList[]>("/refdata/option-lists");
export const createOptionList = (body: { code: string; name: string; description?: string; allows_other_text?: boolean }) =>
  api<OptionList>("/refdata/option-lists", { method: "POST", body: JSON.stringify(body) });
export const addOptionItem = (listId: string, body: { code?: string; label_en: string; label_ha?: string }) =>
  api<OptionItem>(`/refdata/option-lists/${listId}/items`, { method: "POST", body: JSON.stringify(body) });
export const reorderOptionItems = (listId: string, ids: string[]) =>
  api<null>(`/refdata/option-lists/${listId}/reorder`, { method: "POST", body: JSON.stringify({ ids }) });
export const updateOptionItem = (itemId: string, body: Partial<Pick<OptionItem, "label_en" | "label_ha" | "code" | "sort_order">>) =>
  api<OptionItem>(`/refdata/option-items/${itemId}`, { method: "PATCH", body: JSON.stringify(body) });
export const setOptionItemActive = (itemId: string, active: boolean) =>
  api<OptionItem>(`/refdata/option-items/${itemId}/${active ? "activate" : "deactivate"}`, { method: "POST" });
export const updateOptionList = (listId: string, body: Partial<Pick<OptionList, "name" | "description" | "allows_other_text">>) =>
  api<OptionList>(`/refdata/option-lists/${listId}`, { method: "PATCH", body: JSON.stringify(body) });
export const deleteOptionList = (listId: string) => api<null>(`/refdata/option-lists/${listId}`, { method: "DELETE" });
export const deleteOptionItem = (itemId: string) => api<null>(`/refdata/option-items/${itemId}`, { method: "DELETE" });

// Geo
export const listStates = () => api<GeoNode[]>("/refdata/states");
export const listLgas = (stateId: string) => api<GeoNode[]>(`/refdata/states/${stateId}/lgas`);
export const listWards = (lgaId: string) => api<GeoNode[]>(`/refdata/lgas/${lgaId}/wards`);
export const listSettlements = (wardId: string) => api<GeoNode[]>(`/refdata/wards/${wardId}/settlements`);
export const createWard = (lgaId: string, body: { name_en: string; code?: string; name_ha?: string }) =>
  api<GeoNode>(`/refdata/lgas/${lgaId}/wards`, { method: "POST", body: JSON.stringify(body) });
export const createSettlement = (wardId: string, body: { name_en: string; code?: string; name_ha?: string }) =>
  api<GeoNode>(`/refdata/wards/${wardId}/settlements`, { method: "POST", body: JSON.stringify(body) });
export const updateGeoNode = (kind: GeoKind, id: string, body: EntryEdit) =>
  api<GeoNode>(`/refdata/geo/${kind}/${id}`, { method: "PATCH", body: JSON.stringify(body) });
export const deleteGeoNode = (kind: GeoKind, id: string) => api<null>(`/refdata/geo/${kind}/${id}`, { method: "DELETE" });
export const setGeoActive = (kind: GeoKind, id: string, active: boolean) =>
  api<GeoNode>(`/refdata/geo/${kind}/${id}/${active ? "activate" : "deactivate"}`, { method: "POST" });

// Registries
export const listRegistry = (kind: RegistryKind, filters?: ListFilters) => api<RegistryEntry[]>(`/refdata/registries/${kind}${toQuery(filters)}`);
export const createRegistryEntry = (kind: RegistryKind, body: Record<string, unknown>) =>
  api<RegistryEntry>(`/refdata/registries/${kind}`, { method: "POST", body: JSON.stringify(body) });
export const updateRegistryEntry = (kind: RegistryKind, id: string, body: Record<string, unknown>) =>
  api<RegistryEntry>(`/refdata/registries/${kind}/${id}`, { method: "PATCH", body: JSON.stringify(body) });
export const setRegistryActive = (kind: RegistryKind, id: string, active: boolean) =>
  api<RegistryEntry>(`/refdata/registries/${kind}/${id}/${active ? "activate" : "deactivate"}`, { method: "POST" });
export const deleteRegistryEntry = (kind: RegistryKind, id: string) =>
  api<null>(`/refdata/registries/${kind}/${id}`, { method: "DELETE" });

// Imports (.xlsx / .csv upload; dry-run unless commit=true)
export type ImportTarget = "ward" | "settlement";

/** The fill-in-me workbook, its parent-code sheet scoped to `parentId` (a state for wards, an LGA for settlements). */
export const downloadGeoImportTemplate = (target: ImportTarget, parentId?: string | null) =>
  downloadBinary(`/refdata/import/${target}/template.xlsx${parentId ? `?parent=${parentId}` : ""}`, `${target}-import-template.xlsx`);

export const importGeoFile = (target: ImportTarget, file: File, commit: boolean) => uploadImport(`/refdata/import/${target}`, file, commit);

/** Health facilities get an `lga_code` sheet scoped to `parentId` (a state); the flat registries need none. */
export const downloadRegistryImportTemplate = (kind: RegistryKind, parentId?: string | null) =>
  downloadBinary(`/refdata/registries/${kind}/import/template.xlsx${parentId ? `?parent=${parentId}` : ""}`, `${kind}-import-template.xlsx`);

export const importRegistryFile = (kind: RegistryKind, file: File, commit: boolean) => uploadImport(`/refdata/registries/${kind}/import`, file, commit);
