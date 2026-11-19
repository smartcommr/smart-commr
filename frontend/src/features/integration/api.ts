import { api } from "@/lib/api/client";
import { toQuery, type ListFilters } from "@/lib/use-list-filters";

export interface TokenRow {
  id: string;
  name: string;
  description: string;
  prefix: string;
  principal: string;
  principal_email: string;
  scopes: string[];
  scope_labels: string[];
  active: boolean;
  last_used_at: string | null;
  revoked_at: string | null;
  rotated_from: string | null;
  created_at: string;
  /** Present only in the issue/rotate response — the secret is never readable again. */
  token?: string;
  token_notice?: string;
}

export interface WebhookRow {
  id: string;
  name: string;
  url: string;
  events: string[];
  event_labels: string[];
  active: boolean;
  last_delivery_at: string | null;
  last_delivery_status: string;
  created_at: string;
  /** Present only in the create/rotate response. */
  secret?: string;
  secret_notice?: string;
}

export interface DeliveryRow {
  id: string;
  webhook: string;
  webhook_name: string;
  event: string;
  entity_id: string;
  status: "pending" | "delivered" | "failed";
  attempts: number;
  response_status: number | null;
  response_body: string;
  payload_hash: string;
  last_attempt_at: string | null;
  next_attempt_at: string | null;
  delivered_at: string | null;
  created_at: string;
}

export interface CatalogueEntry {
  code: string;
  label: string;
}

export interface Catalogue {
  events: CatalogueEntry[];
  scopes: CatalogueEntry[];
}

export interface TokenInput {
  name: string;
  description?: string;
  principal?: string | null;
  scopes: string[];
}

export interface WebhookInput {
  name?: string;
  url: string;
  events: string[];
  active?: boolean;
}

export const getCatalogue = () => api<Catalogue>("/integration/catalogue");

export const listTokens = (filters?: ListFilters) => api<TokenRow[]>(`/integration/tokens${toQuery(filters)}`);
export const issueToken = (input: TokenInput) => api<TokenRow>("/integration/tokens", { method: "POST", body: JSON.stringify(input) });
export const rotateToken = (id: string) => api<TokenRow>(`/integration/tokens/${id}/rotate`, { method: "POST" });
export const revokeToken = (id: string) => api<TokenRow>(`/integration/tokens/${id}`, { method: "DELETE" });

export const listWebhooks = (filters?: ListFilters) => api<WebhookRow[]>(`/integration/webhooks${toQuery(filters)}`);
export const createWebhook = (input: WebhookInput) => api<WebhookRow>("/integration/webhooks", { method: "POST", body: JSON.stringify(input) });
export const updateWebhook = (id: string, input: Partial<WebhookInput>) => api<WebhookRow>(`/integration/webhooks/${id}`, { method: "PATCH", body: JSON.stringify(input) });
export const rotateWebhookSecret = (id: string) => api<WebhookRow>(`/integration/webhooks/${id}/rotate-secret`, { method: "POST" });
export const deleteWebhook = (id: string) => api<null>(`/integration/webhooks/${id}`, { method: "DELETE" });

export const listDeliveries = (params: { webhook?: string; status?: string } = {}) => {
  const query = new URLSearchParams(Object.entries(params).filter(([, v]) => v) as [string, string][]).toString();
  return api<DeliveryRow[]>(`/integration/deliveries${query ? `?${query}` : ""}`);
};
export const retryDelivery = (id: string) => api<DeliveryRow>(`/integration/deliveries/${id}/retry`, { method: "POST" });

// --------------------------------------------------------------------------- //
// CoMM-R indicator push (phase 58) — docs/dhis2-indicator-push.md
// --------------------------------------------------------------------------- //
export interface IndicatorDef {
  code: string;
  number: number;
  component: string;
  name: string;
  definition: string;
  source_tool: string;
  disaggregation: string;
  categories: string;
  aggregation: "sum" | "distinct";
  status: "available" | "partial" | "gap";
  emitted: boolean;
  note: string;
}

export interface IndicatorPushOverview {
  event: string;
  subscribers: { id: string; name: string; url: string }[];
  periods: string[];
  next_run_at: string;
  last_delivery: DeliveryRow | null;
  catalogue: IndicatorDef[];
  documentation: string;
}

export interface IndicatorPushResult {
  snapshot_id: string | null;
  periods?: string[];
  count: number;
  deliveries: string[];
}

export const INDICATORS_EVENT = "indicators.snapshot";

export const getIndicatorPush = () => api<IndicatorPushOverview>("/integration/indicators");
export const pushIndicatorsNow = () => api<IndicatorPushResult>("/integration/indicators/push", { method: "POST" });
export const sendIndicatorsToWebhook = (id: string) => api<IndicatorPushResult>(`/integration/webhooks/${id}/send-indicators`, { method: "POST" });
