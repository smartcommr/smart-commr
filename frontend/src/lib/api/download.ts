import { getAccessToken } from "./client";

const BASE = "/api/v1";

/**
 * Download a binary export (PDF/JPEG) from an authenticated endpoint. The
 * generic `api<T>` client parses JSON, so binary streams need their own fetch
 * that forwards the in-memory access token and turns the response into a blob.
 * Returns the server-provided filename (from Content-Disposition) when present.
 */
export async function downloadBinary(path: string, fallbackName: string): Promise<void> {
  const token = getAccessToken();
  const res = await fetch(`${BASE}${path}`, {
    credentials: "include",
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) throw new Error(`Export failed (${res.status})`);

  const disposition = res.headers.get("Content-Disposition") ?? "";
  const match = /filename="?([^"]+)"?/.exec(disposition);
  const filename = match?.[1] ?? fallbackName;

  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}
