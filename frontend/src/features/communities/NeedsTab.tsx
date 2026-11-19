import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, ClipboardList, Download, ListChecks, Smartphone } from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router-dom";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { DataTable, type Column } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { SearchFilterBar } from "@/components/ui/search-filter-bar";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { useAuth } from "@/features/auth/context";
import { ScoreBars } from "@/features/scoring/ScoreBars";
import { sectorLabel } from "@/features/scoring/constants";
import { queryKeys } from "@/lib/query-keys";
import { matchesSearch } from "@/lib/use-list-filters";

import {
  downloadNeedsPdf,
  getAssessment,
  listAssessments,
  listPrioritizations,
  setOverride,
  type NeedsAssessment,
  type PrioritizationItem,
} from "@/features/needs/api";

export function NeedsTab() {
  const { communityId = "" } = useParams();
  const [selected, setSelected] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const assessments = useQuery({ queryKey: queryKeys.needsAssessments(communityId), queryFn: async () => (await listAssessments(communityId)).data ?? [] });
  const prioritizations = useQuery({ queryKey: queryKeys.prioritizations(communityId), queryFn: async () => (await listPrioritizations(communityId)).data ?? [] });

  if (selected) return <AssessmentDetail communityId={communityId} assessmentId={selected} onBack={() => setSelected(null)} />;

  // Filtered here: a community holds a handful of assessments, already loaded (phase 52).
  const rows = (assessments.data ?? []).filter((a) =>
    matchesSearch(search, new Date(a.created_at).toLocaleDateString(), ...(a.final_ranking.length ? a.final_ranking : a.suggested_ranking).map(sectorLabel), a.from_mobile ? "mobile" : "web"),
  );
  const columns: Column<NeedsAssessment>[] = [
    { key: "created_at", header: "Assessed", render: (a) => new Date(a.created_at).toLocaleDateString() },
    { key: "top", header: "Top priority", render: (a) => <Badge variant="outline">{sectorLabel(a.final_ranking[0] ?? a.suggested_ranking[0] ?? "—")}</Badge> },
    { key: "weightset_version", header: "Weight-set", render: (a) => `v${a.weightset_version}` },
    { key: "score_mismatch", header: "", render: (a) => (a.score_mismatch ? <Badge variant="destructive">Score mismatch</Badge> : null) },
    { key: "from_mobile", header: "Source", render: (a) => (a.from_mobile ? <Badge variant="outline"><Smartphone className="mr-1 h-3 w-3" />Mobile</Badge> : <Badge variant="default">Web</Badge>) },
  ];

  return (
    <div className="space-y-6">
      <SearchFilterBar values={search ? { search } : {}} onChange={(patch) => setSearch(patch.search ?? "")} onClear={() => setSearch("")} placeholder="Search sector, need, date or source…" />
      <DataTable
        columns={columns}
        rows={rows}
        loading={assessments.isLoading}
        error={assessments.isError ? "We couldn't load needs assessments." : null}
        onRetry={() => assessments.refetch()}
        onRowClick={(a) => setSelected(a.id)}
        emptyState={<EmptyState icon={ClipboardList} title="No needs assessments yet" description="Approve a mobile-captured Needs Assessment in the review queue to see its deficit scores here." />}
      />

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2"><ListChecks className="h-4 w-4" /> Prioritized needs</CardTitle>
        </CardHeader>
        <CardContent>
          {prioritizations.isLoading ? (
            <Spinner />
          ) : (prioritizations.data ?? []).length === 0 ? (
            <p className="text-small text-muted-foreground">No prioritization captured yet.</p>
          ) : (
            (prioritizations.data ?? []).map((p) => (
              <ol key={p.id} className="space-y-2">
                {p.items.filter((item) => matchesSearch(search, item.need, item.sector ? sectorLabel(item.sector) : "")).map((item) => (
                  <PriorityRow key={`${p.id}-${item.rank}`} item={item} />
                ))}
              </ol>
            ))
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function PriorityRow({ item }: { item: PrioritizationItem }) {
  const impactTone = item.negative_impact === "high" ? "destructive" : item.negative_impact === "medium" ? "default" : "outline";
  return (
    <li className="flex flex-wrap items-center gap-2 rounded-md border border-border bg-card px-3 py-2">
      <span className="flex h-6 w-6 items-center justify-center rounded-full bg-primary text-caption font-semibold text-primary-foreground">{item.rank}</span>
      <span className="font-medium text-foreground">{item.need}</span>
      {item.sector ? <Badge variant="outline">{sectorLabel(item.sector)}</Badge> : null}
      <span className="ml-auto flex items-center gap-1.5">
        <Badge variant={impactTone}>{item.negative_impact} impact</Badge>
        {item.actionable === "yes" ? <Badge variant="outline">Actionable</Badge> : null}
        {item.resources === "available" ? <Badge variant="outline">Resources available</Badge> : null}
        <span className="text-small tabular-nums text-muted-foreground">score {item.score}</span>
      </span>
    </li>
  );
}

function AssessmentDetail({ communityId, assessmentId, onBack }: { communityId: string; assessmentId: string; onBack: () => void }) {
  const { hasPermission } = useAuth();
  const canEdit = hasPermission("edit_community_mapping");
  const queryClient = useQueryClient();
  const [downloading, setDownloading] = useState(false);
  const query = useQuery({ queryKey: queryKeys.needsAssessment(assessmentId), queryFn: async () => (await getAssessment(communityId, assessmentId)).data });

  const [ranking, setRanking] = useState<string[] | null>(null);
  const [justification, setJustification] = useState("");

  // All hooks must run on every render (no hooks after the early returns below).
  const currentRanking = ranking ?? query.data?.final_ranking ?? [];
  const save = useMutation({
    mutationFn: () => setOverride(communityId, assessmentId, currentRanking, justification || query.data?.override_justification || ""),
    onSuccess: (res) => {
      if (res.status) {
        toast.success("Ranking saved");
        queryClient.invalidateQueries({ queryKey: queryKeys.needsAssessment(assessmentId) });
        queryClient.invalidateQueries({ queryKey: queryKeys.needsAssessments(communityId) });
        setRanking(null);
        setJustification("");
      } else {
        toast.error(res.message);
      }
    },
  });

  if (query.isLoading) return <Spinner />;
  const a = query.data;
  if (!a) return <ErrorState title="Assessment not found" onRetry={() => query.refetch()} />;

  const changed = JSON.stringify(currentRanking) !== JSON.stringify(a.suggested_ranking);

  const move = (index: number, dir: -1 | 1) => {
    const next = [...currentRanking];
    const j = index + dir;
    if (j < 0 || j >= next.length) return;
    [next[index], next[j]] = [next[j], next[index]];
    setRanking(next);
  };

  const exportPdf = async () => {
    setDownloading(true);
    try {
      await downloadNeedsPdf(assessmentId);
    } catch {
      toast.error("Export failed");
    } finally {
      setDownloading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Button variant="link" className="h-auto px-0" onClick={onBack}>← Back to assessments</Button>
        <Button variant="secondary" onClick={exportPdf} disabled={downloading}>
          <Download className="h-4 w-4" /> {downloading ? "Preparing…" : "Export PDF"}
        </Button>
      </div>

      {a.score_mismatch ? (
        <div className="rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-small text-destructive">
          Device-computed scores differed from the server recompute (weight-set v{a.weightset_version}). Server values are authoritative and shown below.
        </div>
      ) : null}

      <Card>
        <CardHeader><CardTitle>Sector deficit scores</CardTitle></CardHeader>
        <CardContent>
          <ScoreBars normalized={a.normalized} ranking={a.suggested_ranking} />
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Priority ranking</CardTitle></CardHeader>
        <CardContent className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <div className="mb-1 text-eyebrow uppercase text-muted-foreground">Suggested</div>
              <ol className="space-y-1">
                {a.suggested_ranking.map((s, i) => (
                  <li key={s} className="text-small text-foreground">{i + 1}. {sectorLabel(s)}</li>
                ))}
              </ol>
            </div>
            <div>
              <div className="mb-1 text-eyebrow uppercase text-muted-foreground">Final {changed ? "(overridden)" : ""}</div>
              <ol className="space-y-1">
                {currentRanking.map((s, i) => (
                  <li key={s} className="flex items-center gap-2 text-small text-foreground">
                    <span>{i + 1}. {sectorLabel(s)}</span>
                    {canEdit ? (
                      <span className="flex gap-0.5">
                        <button type="button" aria-label="Move up" className="text-muted-foreground hover:text-foreground disabled:opacity-30" disabled={i === 0} onClick={() => move(i, -1)}><ArrowUp className="h-3.5 w-3.5" /></button>
                        <button type="button" aria-label="Move down" className="text-muted-foreground hover:text-foreground disabled:opacity-30" disabled={i === currentRanking.length - 1} onClick={() => move(i, 1)}><ArrowDown className="h-3.5 w-3.5" /></button>
                      </span>
                    ) : null}
                  </li>
                ))}
              </ol>
            </div>
          </div>

          {canEdit ? (
            <div className="space-y-2 border-t border-border pt-4">
              <Textarea
                placeholder={changed ? "Justification required to override the suggested ranking…" : "Optional note"}
                value={justification || a.override_justification}
                onChange={(e) => setJustification(e.target.value)}
              />
              <Button onClick={() => save.mutate()} disabled={save.isPending}>{save.isPending ? <Spinner /> : "Save ranking"}</Button>
            </div>
          ) : a.override_justification ? (
            <p className="border-t border-border pt-4 text-small text-muted-foreground"><span className="font-medium text-foreground">Override justification:</span> {a.override_justification}</p>
          ) : null}
        </CardContent>
      </Card>

      {Object.keys(a.identified_needs ?? {}).length ? (
        <Card>
          <CardHeader><CardTitle>Identified needs</CardTitle></CardHeader>
          <CardContent className="space-y-2">
            {Object.entries(a.identified_needs).map(([sector, text]) => (
              <div key={sector}>
                <div className="text-eyebrow uppercase text-muted-foreground">{sectorLabel(sector)}</div>
                <div className="text-body text-foreground">{text || "—"}</div>
              </div>
            ))}
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}
