import type { Bilingual } from "@/features/forms/render-contract";
import { api } from "@/lib/api/client";

/**
 * The resolved answer tree that rides beside `payload` on the detail response.
 *
 * Hand-written, like every other feature's server types here: `/review/{id}`
 * declares `@extend_schema(responses={200: None})`, so `make openapi` has nothing
 * to generate from. The shape is `forms_engine.display.describe_payload`.
 */
export type DisplayKind = "scalar" | "reference" | "option" | "option_multi" | "geo" | "media" | "group" | "repeatable_group" | "computed";

/** `hidden` = cleared by skip logic. A hidden field that still carries a value is
 * a device/renderer discrepancy the reviewer is meant to see, not a bug to hide. */
export type DisplayState = "answered" | "empty" | "hidden";

export interface DisplayField {
  id: string;
  widget: string;
  kind: DisplayKind;
  label: Bilingual;
  help?: Bilingual;
  raw?: unknown;
  text: string;
  /** false = the id or code could not be named; `text` falls back to the raw value. */
  resolved?: boolean;
  state: DisplayState;
  values?: { raw: unknown; text: string }[];
  geo?: { lat?: number; lng?: number; accuracy_m?: number; captured_at?: string };
  media?: { id: string; filename: string; mime: string; size: number | null; kind: string };
  fields?: DisplayField[];
  items?: { index: number; label: string; fields: DisplayField[] }[];
  count?: number;
  rule?: string;
}

export interface DisplaySection {
  id: string;
  label: Bilingual;
  fields: DisplayField[];
}

export interface DisplayTree {
  contract: string | null;
  tool: string;
  form_version: number;
  mode: string;
  title: Bilingual;
  sections: DisplaySection[];
  /** `render.hidden` properties — machine-filled, but never dropped from the review. */
  system: { key: string; value: unknown }[];
  /** Stored keys the render block accounted for in neither direction. */
  extra: { key: string; value: unknown }[];
  /** Non-null when the tree could not be built; the raw payload is still present. */
  unavailable: string | null;
}

export interface Submission {
  id: string;
  tool_code: string;
  tool_name: string;
  form_version: number;
  state: string;
  project: string | null;
  community: string | null;
  community_name: string | null;
  submitted_by: string | null;
  reason_code: string;
  reviewed_at: string | null;
  created_at: string;
  payload?: Record<string, unknown>;
  display?: DisplayTree;
  reason?: string;
  captured_at?: string | null;
  device_id?: string;
}

export type ReviewActionKind = "approve" | "reject" | "request_redo";

/** One server page of the queue (W-NFR-001) — `count` is the whole backlog. */
export interface QueuePage {
  items: Submission[];
  count: number;
  limit: number;
  offset: number;
}

export function listQueue(filters: Record<string, string>) {
  const qs = new URLSearchParams(filters).toString();
  return api<QueuePage>(`/review/${qs ? `?${qs}` : ""}`);
}

export const getSubmission = (id: string) => api<Submission>(`/review/${id}`);

export const reviewAction = (id: string, action: ReviewActionKind, reasonCode = "", reason = "") =>
  api<Submission>(`/review/${id}/action`, { method: "POST", body: JSON.stringify({ action, reason_code: reasonCode, reason }) });
