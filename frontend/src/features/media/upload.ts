import { api, getAccessToken } from "@/lib/api/client";

export type MediaKind = "image" | "document" | "other";

export interface UploadedMedia {
  id: string;
  url?: string;
  thumbnail_url?: string;
}

/**
 * Signed-URL upload (P-ADR-008): ask the API for a PUT URL, upload the bytes
 * straight to MinIO, then confirm. Returns the media id + a signed GET URL.
 */
export async function uploadFile(file: File, kind: MediaKind): Promise<{ media?: UploadedMedia; error?: string }> {
  const issued = await api<{ id: string; upload_url: string }>("/media/uploads", {
    method: "POST",
    body: JSON.stringify({ filename: file.name, mime: file.type, size: file.size, kind }),
  });
  if (!issued.status || !issued.data) return { error: issued.message || "Could not start upload." };

  const put = await fetch(issued.data.upload_url, { method: "PUT", body: file, headers: { "Content-Type": file.type } });
  if (!put.ok) return { error: "Upload to storage failed." };

  const confirmed = await api<UploadedMedia>(`/media/uploads/${issued.data.id}/confirm`, { method: "POST" });
  if (!confirmed.status || !confirmed.data) return { error: confirmed.message || "Could not confirm upload." };
  return { media: confirmed.data };
}

/** POST /exports/tor returns a PDF blob (not the JSON envelope). */
export async function exportToRPdf(): Promise<{ blob?: Blob; error?: string }> {
  const token = getAccessToken();
  const res = await fetch("/api/v1/exports/tor", {
    method: "POST",
    credentials: "include",
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) return { error: "Export failed." };
  return { blob: await res.blob() };
}
