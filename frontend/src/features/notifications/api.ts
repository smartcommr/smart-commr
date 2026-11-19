import { api } from "@/lib/api/client";

export interface Notification {
  id: string;
  kind: string;
  title: string;
  body: string;
  /** An SPA path, or "" when there is nowhere to go (a verdict on a handset record). */
  link: string;
  count: number;
  project: string | null;
  read: boolean;
  created_at: string;
  updated_at: string;
}

export interface NotificationPage {
  items: Notification[];
  count: number;
  limit: number;
  offset: number;
}

export interface UnreadSummary {
  count: number;
  latest_at: string | null;
}

export type EmailMode = "immediate" | "digest" | "off";

export interface NotificationPreference {
  kind: string;
  label: string;
  in_app: boolean;
  email_mode: EmailMode;
  default_email_mode: EmailMode;
}

export const notificationKeys = {
  all: ["notifications"] as const,
  unread: ["notifications", "unread"] as const,
  list: (filters: string) => ["notifications", "list", filters] as const,
  preferences: ["notifications", "preferences"] as const,
};

export const getUnreadSummary = () => api<UnreadSummary>("/notifications/unread-count");

export function listNotifications(params: { unread?: boolean; limit?: number; offset?: number }) {
  const qs = new URLSearchParams();
  if (params.unread) qs.set("unread", "true");
  if (params.limit) qs.set("limit", String(params.limit));
  if (params.offset) qs.set("offset", String(params.offset));
  const query = qs.toString();
  return api<NotificationPage>(`/notifications/${query ? `?${query}` : ""}`);
}

export const markRead = (id: string) => api<Notification>(`/notifications/${id}/read`, { method: "POST" });

export const markAllRead = () => api<{ updated: number }>("/notifications/read-all", { method: "POST" });

export const getPreferences = () => api<{ items: NotificationPreference[] }>("/notifications/preferences");

export const savePreferences = (items: Pick<NotificationPreference, "kind" | "in_app" | "email_mode">[]) =>
  api<{ items: NotificationPreference[] }>("/notifications/preferences", { method: "PUT", body: JSON.stringify({ items }) });

/** "3 min ago" — enough precision for a bell. */
export function timeAgo(iso: string, now: Date = new Date()): string {
  const seconds = Math.max(0, Math.round((now.getTime() - new Date(iso).getTime()) / 1000));
  if (seconds < 60) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  return days === 1 ? "yesterday" : `${days} days ago`;
}
