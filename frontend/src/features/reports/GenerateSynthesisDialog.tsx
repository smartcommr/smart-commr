import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Sparkles } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { CheckboxList } from "@/components/ui/checkbox-list";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { listProjects } from "@/features/projects/api";
import { queryKeys } from "@/lib/query-keys";

import { createReport, listFieldReportCommunities, listFieldReportSubmitters, type FieldReportFilters, type TemplateCard } from "./api";
import type { PeriodFilter } from "./period";
import { SYNTHESIS_TEMPLATES, synthesisCreateBody, synthesisDefaults, synthesisReady, type SynthesisTemplate } from "./synthesis";

const TEMPLATE_LABELS: Record<SynthesisTemplate, string> = { weekly: "Weekly reports", monthly: "Monthly narrative reports", activity: "Activity reports" };

/**
 * "Generate project report (AI)" (W-REP-011, FR-W-075): a Project Synthesis Report
 * over the approved field reports the current filters match. The dialog is
 * prefilled from those filters; the scope it sends *is* the filter, so what the
 * user sees in the list is what the digest is built from.
 */
export function GenerateSynthesisDialog({
  open,
  onOpenChange,
  filters,
  period,
  templates,
  projectId,
  onCreated,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  filters: FieldReportFilters;
  period: PeriodFilter;
  templates: TemplateCard[];
  projectId?: string;
  onCreated: (reportId: string) => void;
}) {
  const queryClient = useQueryClient();
  const [choices, setChoices] = useState(() => synthesisDefaults(filters, period, projectId));
  const synthesis = templates.find((t) => t.template === "project_synthesis");

  const projects = useQuery({ queryKey: queryKeys.projects, queryFn: async () => (await listProjects()).data ?? [], enabled: open && !projectId });
  // Names for the read-only scope line — the facets are already cached by the filter bar.
  const communities = useQuery({
    queryKey: queryKeys.fieldReportCommunities(JSON.stringify({ ...filters, community: undefined })),
    queryFn: async () => (await listFieldReportCommunities({ ...filters, community: undefined })).data ?? [],
    enabled: open && Boolean(filters.community),
  });
  const submitters = useQuery({
    queryKey: queryKeys.fieldReportSubmitters(JSON.stringify({ ...filters, submitted_by: undefined })),
    queryFn: async () => (await listFieldReportSubmitters({ ...filters, submitted_by: undefined })).data ?? [],
    enabled: open && Boolean(filters.submitted_by),
  });

  const create = useMutation({
    mutationFn: () => createReport("project_synthesis", synthesisCreateBody(choices, filters)),
    onSuccess: (res) => {
      if (!res.status) {
        toast.error(res.message);
        return;
      }
      toast.success("Synthesis created — digesting the field reports");
      queryClient.invalidateQueries({ queryKey: queryKeys.reports("project_synthesis") });
      onOpenChange(false);
      onCreated(res.data.id);
    },
  });

  const community = communities.data?.find((c) => c.id === filters.community);
  const submitter = submitters.data?.find((s) => s.id === filters.submitted_by);
  const scopeLine = [
    community ? `Community ${community.name}` : filters.state || filters.lga ? "Geography as filtered" : "",
    submitter ? `Submitted by ${submitter.name}` : "",
  ].filter(Boolean);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-interactive" /> Generate project report (AI)
          </DialogTitle>
        </DialogHeader>
        <div className="space-y-4">
          {projectId ? null : (
            <Field label="Project" htmlFor="synthesis-project">
              <Select value={choices.project} onValueChange={(v) => setChoices((c) => ({ ...c, project: v }))}>
                <SelectTrigger id="synthesis-project">
                  <SelectValue placeholder="Select a project" />
                </SelectTrigger>
                <SelectContent>
                  {(projects.data ?? []).map((p) => (
                    <SelectItem key={p.id} value={p.id}>
                      {p.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Synthesis period from" htmlFor="synthesis-start">
              <Input id="synthesis-start" type="date" value={choices.period_start} onChange={(e) => setChoices((c) => ({ ...c, period_start: e.target.value }))} />
            </Field>
            <Field label="Synthesis period to" htmlFor="synthesis-end" error={choices.period_end < choices.period_start ? "The period ends before it starts." : undefined}>
              <Input id="synthesis-end" type="date" value={choices.period_end} onChange={(e) => setChoices((c) => ({ ...c, period_end: e.target.value }))} />
            </Field>
          </div>
          <Field label="Field reports to synthesise" htmlFor="synthesis-templates" hint="Only approved reports in the period are digested.">
            <CheckboxList
              ariaLabel="Field report templates"
              options={SYNTHESIS_TEMPLATES.map((t) => ({ id: t, label: TEMPLATE_LABELS[t] }))}
              selected={choices.templates}
              onChange={(next) => setChoices((c) => ({ ...c, templates: SYNTHESIS_TEMPLATES.filter((t) => next.includes(t)) }))}
            />
          </Field>
          {scopeLine.length ? <p className="text-caption text-muted-foreground">Scope from the current filters: {scopeLine.join(" · ")}.</p> : null}
          <Field label="Title (optional)" htmlFor="synthesis-title" hint="Defaults to the template name and period.">
            <Input id="synthesis-title" value={choices.title} onChange={(e) => setChoices((c) => ({ ...c, title: e.target.value }))} placeholder="Q3 field synthesis" />
          </Field>
          <p className="text-caption text-muted-foreground">
            The AI drafts each section from a digest of the approved field reports plus the platform facts — every figure it writes must exist there. You edit, resolve any flag, and
            approve like any report.{synthesis?.description ? "" : ""}
          </p>
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={() => create.mutate()} disabled={!synthesisReady(choices) || create.isPending}>
            {create.isPending ? "Creating…" : "Create synthesis"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
