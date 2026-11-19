import { api } from "@/lib/api/client";

// Response bodies for the forms endpoints are not in schema.d.ts
// (@extend_schema responses={200: None}), so the shape is hand-written here to
// match forms_engine.services._serialize. The list returns the latest published
// version per code, each already carrying its full JSON-Schema `document`.
export interface FormSchema {
  id: string;
  code: string;
  version: number;
  title: string;
  category: string;
  document: Record<string, unknown>;
  published: boolean;
  published_at: string | null;
}

export const listFormSchemas = () => api<FormSchema[]>("/forms/");
