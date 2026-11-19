import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router-dom";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { ErrorState } from "@/components/ui/error-state";
import { Spinner } from "@/components/ui/spinner";
import { SummaryChips } from "@/components/ui/summary-chips";
import { groupDigits } from "@/components/ui/number-input";
import { useAuth } from "@/features/auth/context";
import { getCommunitySummary } from "@/features/dashboard/api";
import { downloadCommunityProfile, type Community } from "@/features/projects/api";
import { useOptionLabels } from "@/features/refdata/useOptionItems";
import { queryKeys } from "@/lib/query-keys";
import { communityQueryOptions } from "@/features/projects/queries";

/**
 * The community's own MOB-04 record (W-MOB04-030), exportable as a document
 * (W-MOB04-050).
 *
 * This was the hub's "Profile" tab, and it showed less than MOB-04 captures:
 * `structures`, `nearby_communities` and `priority_needs` all live in the `profile`
 * blob and were rendered nowhere, and state/LGA/ward arrive as uuids, so the page
 * identified a community without saying which ward it is in. All of it is here now,
 * and all of it goes into the export — a document that omitted the ward would be
 * worse than no document.
 */

/** The option lists this card renders codes from. */
const PROFILE_OPTION_LISTS = ["accessibility_status", "security_situation", "yes_no", "transport_type"] as const;

/** The shape of MOB-04's `profile` blob, narrowed once for the whole tab. */
interface CommunityProfileBlob {
  road_accessibility?: string;
  transport_means?: string[];
  structures?: { structure_type?: string; description?: string; functional?: boolean | string; location?: string }[];
  nearby_communities?: string;
  priority_needs?: Record<string, unknown> | string[];
}

export function CommunityProfileTab() {
  const { communityId = "" } = useParams();
  const query = useQuery(communityQueryOptions(communityId));

  if (query.isLoading) return <Spinner />;
  const community = query.data;
  if (!community) return <ErrorState title="Community not found" onRetry={() => query.refetch()} />;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <AtAGlance communityId={communityId} />
        <ExportProfileMenu communityId={communityId} />
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Location</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-5 pt-0 sm:grid-cols-2">
          <Detail label="State" value={community.state_name || "—"} />
          <Detail label="LGA" value={community.lga_name || "—"} />
          <Detail label="Ward" value={community.ward_name || "—"} />
          <Detail label="Settlement" value={community.settlement_name} />
          <Detail label="GPS" value={gps(community)} />
        </CardContent>
      </Card>

      <ProfileCards community={community} />
    </div>
  );
}

function gps(community: Community): string {
  if (community.geo_latitude == null) return "—";
  const point = `${community.geo_latitude.toFixed(4)}, ${community.geo_longitude?.toFixed(4)}`;
  return community.geo_accuracy_m != null ? `${point} (±${Math.round(community.geo_accuracy_m)} m)` : point;
}

function ProfileCards({ community }: { community: Community }) {
  // Two MOB-04 answers that live in the `profile` blob rather than in columns.
  // Normalized on write (CommunityService), so road access reads yes/no whichever
  // document version captured it and transport is always a list.
  const profile = (community.profile ?? {}) as CommunityProfileBlob;
  const transport = profile.transport_means ?? [];
  const optionLabels = useOptionLabels(PROFILE_OPTION_LISTS).data ?? {};
  const label = (list: string, code: string | undefined) => (code ? optionLabels[list]?.[code] ?? code : "—");
  const structures = profile.structures ?? [];
  const needs = priorityNeedRows(profile.priority_needs);

  return (
    <>
      <Card>
        <CardContent className="grid gap-5 pt-6 sm:grid-cols-2">
          <Detail label="Estimated population" value={groupDigits(community.estimated_population) || "—"} />
          {/* Labelled from reference data. These are stored *codes* (W-SYS-013) and
              this card used to print them raw, so a community read "hard_to_reach"
              and an admin's relabel never showed. The maps include retired options,
              so a community mapped against one still reads as words. */}
          <Detail label="Accessibility" value={label("accessibility_status", community.accessibility_status)} />
          <Detail label="Security situation" value={label("security_situation", community.security_situation)} />
          <Detail label="Road accessibility" value={label("yes_no", profile.road_accessibility)} />
          <Detail label="Means of transport" value={transport.length ? transport.map((code) => label("transport_type", code)).join(", ") : "—"} />
          <Detail label="Volunteers" value={String(community.volunteer_count)} />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Key structures &amp; institutions</CardTitle>
        </CardHeader>
        <CardContent>
          {structures.length ? (
            <div className="overflow-x-auto rounded-lg border">
              <table className="w-full min-w-[560px] text-sm">
                <thead className="bg-muted/50 text-left text-xs uppercase text-muted-foreground">
                  <tr>
                    <th className="px-3 py-2">Structure</th>
                    <th className="px-3 py-2">Description</th>
                    <th className="px-3 py-2 w-28">Functional</th>
                    <th className="px-3 py-2">Location</th>
                  </tr>
                </thead>
                <tbody>
                  {structures.map((s, i) => (
                    <tr key={i} className="border-t">
                      <td className="px-3 py-2 font-medium text-foreground">{s.structure_type || "—"}</td>
                      <td className="px-3 py-2 text-muted-foreground">{s.description || "—"}</td>
                      <td className="px-3 py-2 text-muted-foreground">{functionalLabel(s.functional)}</td>
                      <td className="px-3 py-2 text-muted-foreground">{s.location || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="text-small text-muted-foreground">None recorded.</p>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Catchment area</CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-body text-foreground">{profile.nearby_communities || <span className="text-small text-muted-foreground">None recorded.</span>}</p>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Priority needs</CardTitle>
        </CardHeader>
        <CardContent>
          {needs.length ? (
            <div className="grid gap-5 sm:grid-cols-2">
              {needs.map((row) => (
                <Detail key={row.label} label={row.label} value={row.value} />
              ))}
            </div>
          ) : (
            <p className="text-small text-muted-foreground">None recorded.</p>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Gatekeepers &amp; influencers</CardTitle>
        </CardHeader>
        <CardContent>
          {community.influencers?.length ? (
            <ul className="space-y-1 text-body text-foreground">
              {community.influencers.map((i) => (
                <li key={i.id}>
                  <span className="font-medium">{i.name}</span> {i.title_role ? `— ${i.title_role}` : ""} {i.influence_level ? `(${i.influence_level})` : ""}
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-small text-muted-foreground">None recorded.</p>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>CBOs / FBOs</CardTitle>
        </CardHeader>
        <CardContent>
          {community.organizations?.length ? (
            <ul className="space-y-1 text-body text-foreground">
              {community.organizations.map((o) => (
                <li key={o.id}>
                  <span className="font-medium">{o.org_name}</span> {o.org_type ? `(${o.org_type})` : ""} — {o.active ? "active" : "inactive"}
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-small text-muted-foreground">None recorded.</p>
          )}
        </CardContent>
      </Card>
    </>
  );
}

/** `functional` arrives as a bool or a string depending on the capture version. */
function functionalLabel(value: boolean | string | undefined): string {
  if (value === undefined || value === "") return "—";
  return value === true || value === "true" || value === "yes" || value === "Yes" ? "Yes" : "No";
}

function priorityNeedRows(needs: CommunityProfileBlob["priority_needs"]): { label: string; value: string }[] {
  if (Array.isArray(needs)) return needs.filter(Boolean).map((v, i) => ({ label: `${i + 1}.`, value: String(v) }));
  if (needs && typeof needs === "object") {
    return Object.entries(needs)
      .filter(([, v]) => v !== null && v !== undefined && v !== "" && !(Array.isArray(v) && v.length === 0))
      .map(([k, v]) => ({
        label: k.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()),
        value: Array.isArray(v) ? v.map(String).join(", ") : String(v),
      }));
  }
  return [];
}

/** The roll-up chips of W-DASH-020 — approved records only, computed server-side. */
function AtAGlance({ communityId }: { communityId: string }) {
  const { hasPermission } = useAuth();
  // Same gate as the endpoint, so nobody is offered a strip that will 403
  // (W-UI-006). The exported document omits the section on the same terms.
  const canSee = hasPermission("view_dashboards");
  const query = useQuery({
    queryKey: queryKeys.communitySummary(communityId),
    queryFn: async () => (await getCommunitySummary(communityId)).data,
    enabled: canSee,
  });

  if (!canSee || !query.data) return <div />;
  const s = query.data;
  return (
    <SummaryChips
      chips={[
        { label: "Stakeholders", value: s.stakeholders.total },
        { label: "Resources", value: `${s.resources.total} (${s.resources.functional} functional)` },
        { label: "Needs assessed", value: s.needs.assessed ? "Yes" : "No" },
        { label: "Problem analyses", value: s.problems.analyses },
        { label: "Plans finalized", value: `${s.plans.final} of ${s.plans.total}` },
      ]}
    />
  );
}

function ExportProfileMenu({ communityId }: { communityId: string }) {
  const [busy, setBusy] = useState<"pdf" | "docx" | null>(null);

  const run = async (format: "pdf" | "docx") => {
    setBusy(format);
    try {
      await downloadCommunityProfile(communityId, format);
    } catch (err) {
      // `downloadBinary` throws on a non-OK response, and any fetch can reject
      // outright — without this the spinner blinked and nothing else happened.
      toast.error(err instanceof Error ? err.message : "Export failed");
    } finally {
      setBusy(null);
    }
  };

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="secondary" size="sm" disabled={!!busy}>
          {busy ? <Spinner /> : <Download className="h-4 w-4" />}
          Export
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent>
        <DropdownMenuItem onSelect={() => void run("pdf")}>Download as PDF</DropdownMenuItem>
        <DropdownMenuItem onSelect={() => void run("docx")}>Download as Word</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function Detail({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="text-eyebrow uppercase text-muted-foreground">{label}</div>
      <div className="mt-0.5 text-body text-foreground">{value}</div>
    </div>
  );
}
