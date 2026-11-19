import { api } from "@/lib/api/client";

// Phase 50 response bodies aren't in schema.d.ts (@extend_schema responses={200: None});
// shapes mirror reporting.services.ActivityEvidenceService.

export type ActivitySourceKind = "action_plan" | "transition_roadmap";

export interface ActivityPhoto {
  id: string;
  media_id: string;
  caption: string;
  position: number;
  taken_at: string | null;
  activity_title: string;
  report_id: string | null;
  url: string;
  thumbnail_url: string;
  created_at: string | null;
}

export interface ActivityGallery {
  tracker_row_ids: string[];
  photos: ActivityPhoto[];
}

export interface MovPage {
  page_number: number;
  media_id: string;
  url: string;
  thumbnail_url: string;
}

export interface MovItem {
  kind: "attendance_extract" | "attendance_session" | "payment_extract" | "payment_sheet";
  id: string;
  extract_id: string | null;
  session_id?: string | null;
  sheet_id?: string | null;
  activity_title: string;
  date: string | null;
  state: string;
  state_label: string;
  processed: boolean;
  row_count?: number;
  pages: MovPage[];
}

export interface ActivityMovs {
  tracker_row_ids: string[];
  attendance: MovItem[];
  payments: MovItem[] | null;
  payments_visible: boolean;
}

const base = (communityId: string, source: ActivitySourceKind, rowId: string) => `/activities/${communityId}/${source}/${rowId}`;

export const getActivityGallery = (communityId: string, source: ActivitySourceKind, rowId: string) => api<ActivityGallery>(`${base(communityId, source, rowId)}/gallery`);
export const getActivityMovs = (communityId: string, source: ActivitySourceKind, rowId: string) => api<ActivityMovs>(`${base(communityId, source, rowId)}/movs`);

/** Where a row's menu sends the reader — one helper, so the plan grid and the tracker
 * grid can never build two different URLs for the same activity. */
export const activityPath = (communityId: string, source: ActivitySourceKind, rowId: string, page: "gallery" | "movs") =>
  `/communities/${communityId}/activities/${source}/${rowId}/${page}`;
