/**
 * The one query each for a project and a community, shared by every component
 * that reads them (phase 53).
 *
 * They must be shared: TanStack Query runs whichever observer's `queryFn` fetches
 * first, so a single consumer that turned a refusal into `null` would hide the
 * `FORBIDDEN` from the hub that redirects on it.
 */
import { orThrow, retryUnlessDenied } from "@/app/denied";
import { queryKeys } from "@/lib/query-keys";

import { getCommunity, getProject } from "./api";

export const projectQueryOptions = (projectId: string) => ({
  queryKey: queryKeys.project(projectId),
  queryFn: () => orThrow(getProject(projectId)),
  retry: retryUnlessDenied,
});

export const communityQueryOptions = (communityId: string) => ({
  queryKey: queryKeys.community(communityId),
  queryFn: () => orThrow(getCommunity(communityId)),
  retry: retryUnlessDenied,
});
