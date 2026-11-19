/**
 * Onboarding gate (W-SYS-003): on a fresh instance the user cannot reach any
 * page until the organization name is saved — they are redirected to /onboarding.
 */
import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Navigate } from "react-router-dom";

import { FullScreenSpinner } from "@/components/ui/spinner";
import { getOnboardingStatus } from "@/features/organization/api";
import { queryKeys } from "@/lib/query-keys";

export function OnboardingGate({ children }: { children: ReactNode }) {
  const statusQuery = useQuery({
    queryKey: queryKeys.onboardingStatus,
    queryFn: async () => (await getOnboardingStatus()).data,
  });

  if (statusQuery.isLoading) return <FullScreenSpinner />;
  if (statusQuery.data?.onboarding_required) return <Navigate to="/onboarding" replace />;
  return <>{children}</>;
}
