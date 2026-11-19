import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Loader2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { CheckboxList } from "@/components/ui/checkbox-list";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { MonthInput, WeekInput } from "@/components/ui/period-input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { listCommunities, listProjects } from "@/features/projects/api";
import { listLgas, listStates } from "@/features/refdata/api";
import { queryKeys } from "@/lib/query-keys";

import { createReport, isoWeek, listFieldReportSubmitters, listScopeOptions, sourcePreview, type TemplateCard } from "./api";
import {
  EMPTY_SCOPE,
  GEO_MODE_LABELS,
  defaultPeriodLabel,
  periodLabelToRange,
  previewSentence,
  rollupCreateBody,
  rollupPreviewParams,
  rollupScopeComplete,
  type RollupGeoMode,
  type RollupScopeChoice,
} from "./rollup";
import { projectQueryOptions } from "@/features/projects/queries";

/** Period labels follow the template's cadence — a monthly report has no "week". */
const PERIOD_LABELS: Record<string, [string, string]> = {
  project_week: ["Week starts", "Week ends"],
  project_month: ["Month starts", "Month ends"],
  activity: ["Reporting period from", "Reporting period to"],
  synthesis: ["Synthesis period from", "Synthesis period to"],
};

/**
 * New-instance form (FR-W-070 step 1): template + period + scope. Facts assembly
 * starts server-side as soon as the instance exists, so the editor opens with a
 * progress indicator rather than an empty shell.
 *
 * A roll-up (REP-01 weekly, REP-02 monthly — W-REP-012) is generated over the
 * period's approved activity reports, so its form asks *which* week or month with
 * a one-tap picker, *over what* — the whole project, a state, an LGA, chosen
 * communities, one field officer — and shows live what that scope would be built
 * from, so nobody creates an empty weekly by surprise.
 */
export function NewReportDialog({
  template,
  open,
  onOpenChange,
  onCreated,
  fixedProject,
  fixedCommunity,
  initialProject,
}: {
  template: TemplateCard;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated: (reportId: string) => void;
  fixedProject?: string;
  fixedCommunity?: string;
  /**
   * Pre-select a project while leaving the field editable — distinct from
   * `fixedProject`, which hides it entirely because the caller opened the dialog
   * from inside one project.
   *
   * Without it the Activity field opened greyed out ("Choose a project first")
   * even for a user who had *already* picked a project to filter the page by, and
   * a disabled dropdown that will not open reads as a broken field.
   */
  initialProject?: string;
}) {
  const queryClient = useQueryClient();
  const week = isoWeek();
  const rollup = Boolean(template.rollup);
  const [project, setProject] = useState(fixedProject ?? initialProject ?? "");
  const [periodStart, setPeriodStart] = useState(week.period_start);
  const [periodEnd, setPeriodEnd] = useState(week.period_end);
  const [periodLabel, setPeriodLabel] = useState(() => defaultPeriodLabel(template.cadence));
  const [title, setTitle] = useState("");
  const [trackerRow, setTrackerRow] = useState("");
  const [scope, setScope] = useState<RollupScopeChoice>(EMPTY_SCOPE);

  const needsActivity = template.scope_fields.includes("tracker_row");
  const [startLabel, endLabel] = PERIOD_LABELS[template.cadence] ?? ["Period starts", "Period ends"];
  // A roll-up's period comes from the one-tap picker; everything else from the two dates.
  const period = rollup ? periodLabelToRange(template.cadence, periodLabel) : { period_start: periodStart, period_end: periodEnd };

  const projects = useQuery({
    queryKey: queryKeys.projects,
    queryFn: async () => (await listProjects()).data ?? [],
    enabled: open && !fixedProject,
  });

  const scopeOptions = useQuery({
    queryKey: queryKeys.reportScopeOptions(template.template, project),
    queryFn: async () => (await listScopeOptions(template.template, project)).data ?? {},
    enabled: open && needsActivity && Boolean(project),
  });
  const activities = scopeOptions.data?.tracker_row ?? [];

  // --- roll-up scope sources (W-REP-012) --------------------------------- //
  const showScope = rollup && !fixedCommunity;
  const projectDetail = useQuery({ ...projectQueryOptions(project), enabled: open && showScope && Boolean(project) });
  const allStates = useQuery({ queryKey: queryKeys.states, queryFn: async () => (await listStates()).data ?? [], enabled: open && showScope && Boolean(project) });
  // Only the states the project covers (W-SYS-023) — the server refuses the rest.
  const covered = projectDetail.data?.states;
  const states = covered ? (allStates.data ?? []).filter((s) => covered.some((c) => c.id === s.id)) : (allStates.data ?? []);
  const lgas = useQuery({ queryKey: ["refdata", "lgas", scope.state], queryFn: async () => (await listLgas(scope.state)).data ?? [], enabled: open && showScope && Boolean(scope.state) });
  const communities = useQuery({ queryKey: queryKeys.communities(project), queryFn: async () => (await listCommunities(project)).data ?? [], enabled: open && showScope && Boolean(project) });
  const officers = useQuery({
    queryKey: queryKeys.fieldReportSubmitters(JSON.stringify({ project, template: "activity" })),
    queryFn: async () => (await listFieldReportSubmitters({ project, template: "activity" })).data ?? [],
    enabled: open && rollup && Boolean(project),
  });

  const scopeReady = !showScope || rollupScopeComplete(scope);
  const previewParams = project && period && scopeReady ? rollupPreviewParams(project, period, fixedCommunity ? { ...EMPTY_SCOPE, mode: "communities", communities: [fixedCommunity], officer: scope.officer } : scope) : null;
  const preview = useQuery({
    queryKey: queryKeys.reportSourcePreview(template.template, JSON.stringify(previewParams)),
    queryFn: async () => (await sourcePreview(template.template, previewParams!)).data ?? null,
    enabled: open && rollup && Boolean(previewParams),
  });

  const setMode = (mode: RollupGeoMode) => setScope((prev) => ({ ...prev, mode }));

  const create = useMutation({
    mutationFn: () =>
      rollup
        ? createReport(template.template, rollupCreateBody(project, period!, scope, title, fixedCommunity))
        : createReport(template.template, {
            project,
            period_start: periodStart,
            period_end: periodEnd,
            title: title.trim(),
            scope: {
              ...(fixedCommunity ? { community: fixedCommunity } : {}),
              ...(needsActivity && trackerRow ? { tracker_row: trackerRow } : {}),
            },
          }),
    onSuccess: (res) => {
      if (!res.status) {
        toast.error(res.message);
        return;
      }
      toast.success(rollup ? "Report created — rolling up the activity reports" : "Report created — assembling facts");
      queryClient.invalidateQueries({ queryKey: queryKeys.reports(template.template) });
      onOpenChange(false);
      onCreated(res.data.id);
    },
  });

  const ready = Boolean(project && period && period.period_start && period.period_end) && period!.period_end >= period!.period_start && (!needsActivity || Boolean(trackerRow)) && scopeReady;
  const verb = rollup ? "Generate" : "Create";

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>
            {verb} {template.label}
          </DialogTitle>
        </DialogHeader>
        <div className="space-y-4">
          {fixedProject ? null : (
            <Field label="Project" htmlFor="report-project">
              <Select value={project} onValueChange={setProject}>
                <SelectTrigger id="report-project">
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
          {needsActivity ? (
            <Field
              label="Activity"
              htmlFor="report-activity"
              hint={project ? "The report headers itself from this activity, and its participants become the GESI block." : "Choose a project first."}
            >
              <Select value={trackerRow} onValueChange={setTrackerRow} disabled={!project || scopeOptions.isLoading}>
                <SelectTrigger id="report-activity">
                  <SelectValue placeholder={scopeOptions.isLoading ? "Loading activities…" : activities.length ? "Select an activity" : "No tracker activities on this project"} />
                </SelectTrigger>
                <SelectContent>
                  {activities.map((a) => (
                    <SelectItem key={a.row_id} value={a.row_id}>
                      {a.activity || "Untitled activity"} — {a.community_name}
                      {a.start_date ? ` (${a.start_date})` : ""}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {/* An empty list here is the review gate doing its job, not a fault: activities
                  come from MON-01 implementation trackers, whose rows are seeded from an
                  *approved* MOB-08 Action Plan. Saying only "No tracker activities" leaves the
                  user with nothing to do about it. */}
              {project && scopeOptions.isSuccess && activities.length === 0 ? (
                <p className="mt-1 text-caption text-muted-foreground">
                  This project has no tracked activities yet. Open a community's Monitoring tab and create its implementation tracker — its rows are seeded from the
                  community's approved Action Plan, so the plan has to be approved first.
                </p>
              ) : null}
            </Field>
          ) : null}

          {rollup ? (
            <Field label={template.cadence === "project_month" ? "Month" : "Week"} htmlFor="report-period" hint={period ? `${period.period_start} → ${period.period_end}` : "Pick a complete period."}>
              {template.cadence === "project_month" ? (
                <MonthInput id="report-period" value={periodLabel} onChange={setPeriodLabel} aria-label="Month" />
              ) : (
                <WeekInput id="report-period" value={periodLabel} onChange={setPeriodLabel} aria-label="Week" />
              )}
            </Field>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label={startLabel} htmlFor="report-period-start">
                <Input id="report-period-start" type="date" value={periodStart} onChange={(e) => setPeriodStart(e.target.value)} />
              </Field>
              <Field label={endLabel} htmlFor="report-period-end" error={periodEnd < periodStart ? "The period ends before it starts." : undefined}>
                <Input id="report-period-end" type="date" value={periodEnd} onChange={(e) => setPeriodEnd(e.target.value)} />
              </Field>
            </div>
          )}

          {showScope ? (
            <div className="space-y-3 rounded-md border border-border p-3">
              <Field label="Scope" htmlFor="report-scope-mode" hint="Which approved activity reports the roll-up is generated from.">
                <Select value={scope.mode} onValueChange={(v) => setMode(v as RollupGeoMode)} disabled={!project}>
                  <SelectTrigger id="report-scope-mode">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {(Object.keys(GEO_MODE_LABELS) as RollupGeoMode[]).map((mode) => (
                      <SelectItem key={mode} value={mode}>
                        {GEO_MODE_LABELS[mode]}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </Field>
              {scope.mode === "state" || scope.mode === "lga" ? (
                <Field label="State" htmlFor="report-scope-state">
                  <Select value={scope.state} onValueChange={(v) => setScope((prev) => ({ ...prev, state: v, lga: "" }))} disabled={!project}>
                    <SelectTrigger id="report-scope-state">
                      <SelectValue placeholder={allStates.isLoading ? "Loading states…" : "Select a state"} />
                    </SelectTrigger>
                    <SelectContent>
                      {states.map((s) => (
                        <SelectItem key={s.id} value={s.id}>
                          {s.name_en}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </Field>
              ) : null}
              {scope.mode === "lga" ? (
                <Field label="LGA" htmlFor="report-scope-lga" hint={scope.state ? undefined : "Choose the state first."}>
                  <Select value={scope.lga} onValueChange={(v) => setScope((prev) => ({ ...prev, lga: v }))} disabled={!scope.state || lgas.isLoading}>
                    <SelectTrigger id="report-scope-lga">
                      <SelectValue placeholder={lgas.isLoading ? "Loading LGAs…" : "Select an LGA"} />
                    </SelectTrigger>
                    <SelectContent>
                      {(lgas.data ?? []).map((l) => (
                        <SelectItem key={l.id} value={l.id}>
                          {l.name_en}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </Field>
              ) : null}
              {scope.mode === "communities" ? (
                <Field label="Communities" htmlFor="report-scope-communities" hint="Tick every community the roll-up should cover.">
                  <CheckboxList
                    ariaLabel="Communities"
                    options={(communities.data ?? []).map((c) => ({ id: c.id, label: c.settlement_name }))}
                    selected={scope.communities}
                    onChange={(next) => setScope((prev) => ({ ...prev, communities: next }))}
                    filterable={(communities.data ?? []).length > 8}
                    filterPlaceholder="Search communities…"
                    loading={communities.isLoading}
                    emptyText={project ? "This project has no communities yet." : "Choose a project first."}
                  />
                </Field>
              ) : null}
              <Field label="Field officer" htmlFor="report-scope-officer" hint="Optional — only this officer's activity reports.">
                <Select value={scope.officer || "_all"} onValueChange={(v) => setScope((prev) => ({ ...prev, officer: v === "_all" ? "" : v }))} disabled={!project}>
                  <SelectTrigger id="report-scope-officer">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="_all">Everyone</SelectItem>
                    {(officers.data ?? []).map((u) => (
                      <SelectItem key={u.id} value={u.id}>
                        {u.name || u.email} ({u.count})
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </Field>
            </div>
          ) : null}

          {rollup && previewParams ? (
            <p className="flex items-start gap-2 text-caption text-muted-foreground" aria-live="polite">
              {preview.isLoading ? (
                <>
                  <Loader2 className="mt-0.5 h-3.5 w-3.5 shrink-0 animate-spin" /> Counting the approved activity reports in this scope…
                </>
              ) : preview.data ? (
                <>
                  {preview.data.approved === 0 ? <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" /> : null}
                  <span>
                    {previewSentence(preview.data, template.cadence)}.
                    {preview.data.approved === 0 ? " The report can still be generated; its figures stay empty until activity reports are approved and the facts are regenerated." : ""}
                  </span>
                </>
              ) : null}
            </p>
          ) : null}

          <Field label="Title (optional)" htmlFor="report-title" hint="Defaults to the template name and period.">
            <Input id="report-title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder={rollup ? "Week 32 mobilization roll-up" : "Week 32 mobilization report"} />
          </Field>
          <p className="text-caption text-muted-foreground">
            {rollup
              ? "Figures are summed from the approved activity reports in this scope and period only. Prose sections start empty for you to write."
              : "Figures are assembled from approved records for this period only. Prose sections start empty for you to write."}
          </p>
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={() => create.mutate()} disabled={!ready || create.isPending}>
            {create.isPending ? `${verb.replace(/e$/, "")}ing…` : `${verb} report`}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
