import { getAccessToken, unparseableEnvelope, type Envelope } from "@/lib/api/client";

/** A dry run's (or a commit's) report — the shape every template importer returns:
 * reference data (W-SYS-011), communities and the plan grids (phase 52). */
export interface ImportReport {
  target: string;
  total: number;
  valid: number;
  error_count: number;
  errors: { row: number; error: string }[];
  committed: boolean;
  created?: number;
}

/**
 * Multipart upload — `api<T>` hardcodes a JSON content type, and the browser has to
 * set the multipart boundary itself, so this needs its own fetch.
 */
export async function uploadImport(path: string, file: File, commit: boolean): Promise<Envelope<ImportReport | null>> {
  const token = getAccessToken();
  const body = new FormData();
  body.append("file", file);
  const sep = path.includes("?") ? "&" : "?";
  const res = await fetch(`/api/v1${path}${sep}commit=${commit ? "true" : "false"}`, {
    method: "POST",
    credentials: "include",
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    body,
  });
  return (await res.json().catch(() => unparseableEnvelope<ImportReport | null>(path, res))) as Envelope<ImportReport | null>;
}
