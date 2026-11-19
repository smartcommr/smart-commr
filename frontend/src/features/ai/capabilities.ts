import { useQuery } from "@tanstack/react-query";

import { api } from "@/lib/api/client";
import { queryKeys } from "@/lib/query-keys";

/** What `GET /ai/capabilities` answers. One endpoint drives every AI affordance in
 * the app — the Reports Studio's drafting buttons (Tier A) and the attendance list's
 * "Digitize photographed sheet" action (Tier B) — so gating is never a guess about
 * configuration. Enforcement is server-side regardless (W-SYS-002). */
export interface AiCapabilities {
  tier: "none" | "a" | "b";
  tier_label: string;
  drafting: boolean;
  vision: boolean;
  model_tag: string;
  vision_model_tag: string;
  prompt_library_version: string;
  /** The tier is enabled but the sidecar may still be down — say so rather than
   * hiding a feature the operator provisioned RAM for. */
  reachable: boolean;
  vision_reachable: boolean;
  message: string;
}

export const getAiCapabilities = () => api<AiCapabilities>("/ai/capabilities");

/** What an instance without the AI tier looks like — which is most of them, and is
 * also what we fall back to if the capabilities call fails. Absence of AI is a
 * supported configuration (ADD-REP §1.1), so it must never block a screen. */
export const NO_AI: AiCapabilities = {
  tier: "none",
  tier_label: "Disabled",
  drafting: false,
  vision: false,
  model_tag: "",
  vision_model_tag: "",
  prompt_library_version: "",
  reachable: false,
  vision_reachable: false,
  message: "The AI tier is not enabled on this instance.",
};

/** Deployment configuration, so it is fetched once and cached for the session. */
export function useAiCapabilities(): AiCapabilities {
  const { data } = useQuery({
    queryKey: queryKeys.aiCapabilities,
    queryFn: async () => (await getAiCapabilities()).data,
    staleTime: 5 * 60_000,
    retry: false,
  });
  return data ?? NO_AI;
}
