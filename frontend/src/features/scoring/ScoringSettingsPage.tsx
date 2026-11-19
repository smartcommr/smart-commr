import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { FullScreenSpinner, Spinner } from "@/components/ui/spinner";
import { useAuth } from "@/features/auth/context";
import { queryKeys } from "@/lib/query-keys";

import { createWeightSet, listWeightSets, previewScore, type ScoreResult, type Weights } from "./api";
import { indicatorLabel, SAMPLE_SECTIONS, sectorLabel } from "./constants";
import { ScoreBars } from "./ScoreBars";

export function ScoringSettingsPage() {
  const { hasPermission } = useAuth();
  const canEdit = hasPermission("manage_forms");
  const queryClient = useQueryClient();
  const query = useQuery({ queryKey: queryKeys.weightSets, queryFn: async () => (await listWeightSets()).data });

  const [weights, setWeights] = useState<Weights | null>(null);
  const [label, setLabel] = useState("");
  const [preview, setPreview] = useState<ScoreResult | null>(null);

  const current = query.data?.versions.find((v) => v.version === query.data?.current_version);
  useEffect(() => {
    if (current && !weights) setWeights(structuredClone(current.weights));
  }, [current, weights]);

  const dirty = useMemo(() => (current && weights ? JSON.stringify(weights) !== JSON.stringify(current.weights) : false), [current, weights]);

  // Live preview against a representative sample (W-MOB09-040).
  useEffect(() => {
    if (!weights) return;
    let cancelled = false;
    const t = setTimeout(async () => {
      const res = await previewScore(SAMPLE_SECTIONS, weights);
      if (!cancelled && res.status) setPreview(res.data);
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [weights]);

  const publish = useMutation({
    mutationFn: () => createWeightSet(weights!, label || `v${(query.data?.current_version ?? 0) + 1}`),
    onSuccess: (res) => {
      if (res.status) {
        toast.success(`Weight-set v${res.data.version} published`);
        setLabel("");
        queryClient.invalidateQueries({ queryKey: queryKeys.weightSets });
        setWeights(null); // reload from new current
      } else {
        toast.error(res.message);
      }
    },
  });

  if (query.isLoading || !weights) return <FullScreenSpinner />;
  if (query.isError || !current) return <ErrorState title="Couldn't load scoring weights" onRetry={() => query.refetch()} />;

  const setWeight = (sector: string, indicator: string, value: number) =>
    setWeights((w) => ({ ...w!, [sector]: { ...w![sector], [indicator]: value } }));

  return (
    <div className="space-y-6">
      <PageHeader
        title="Scoring weights"
        description={`Needs deficit weights — active version v${current.version}. Editing publishes a new version; past assessments keep their version.`}
      />

      <div className="grid gap-6 lg:grid-cols-[1fr_360px]">
        <div className="space-y-4">
          {Object.entries(weights).map(([sector, indicators]) => (
            <Card key={sector}>
              <CardHeader>
                <CardTitle>{sectorLabel(sector)}</CardTitle>
              </CardHeader>
              <CardContent className="grid gap-3 sm:grid-cols-2">
                {Object.entries(indicators).map(([indicator, weight]) => (
                  <Field key={indicator} label={indicatorLabel(indicator)} htmlFor={`w-${sector}-${indicator}`}>
                    <Input
                      id={`w-${sector}-${indicator}`}
                      type="number"
                      min={0}
                      step={1}
                      value={weight}
                      disabled={!canEdit}
                      onChange={(e) => setWeight(sector, indicator, Number(e.target.value))}
                    />
                  </Field>
                ))}
              </CardContent>
            </Card>
          ))}
        </div>

        <div className="space-y-4">
          <Card className="lg:sticky lg:top-20">
            <CardHeader>
              <CardTitle>Live preview</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <p className="text-caption text-muted-foreground">Normalized deficit against a representative sample assessment.</p>
              {preview ? <ScoreBars normalized={preview.normalized} ranking={preview.suggested_ranking} /> : <Spinner />}
              {canEdit ? (
                <div className="space-y-2 border-t border-border pt-4">
                  <Field label="New version label" htmlFor="ws-label">
                    <Input id="ws-label" value={label} placeholder="e.g. 2025 review" onChange={(e) => setLabel(e.target.value)} />
                  </Field>
                  <div className="flex gap-2">
                    <Button onClick={() => publish.mutate()} disabled={!dirty || publish.isPending}>
                      {publish.isPending ? <Spinner /> : "Publish new version"}
                    </Button>
                    <Button variant="secondary" onClick={() => setWeights(structuredClone(current.weights))} disabled={!dirty}>
                      Reset
                    </Button>
                  </div>
                  {!dirty ? <p className="text-caption text-muted-foreground">Change a weight to publish a new version.</p> : null}
                </div>
              ) : null}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
