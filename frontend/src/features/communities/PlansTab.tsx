import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Download, FileCheck2, FileUp, Images } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import { ImportWizard } from "@/components/import-wizard";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { RepeatableGrid, type GridColumn, type GridError } from "@/components/ui/repeatable-grid";
import { RowActionMenu } from "@/components/ui/row-action-menu";
import { activityPath, type ActivitySourceKind } from "@/features/activities/api";
import { Spinner } from "@/components/ui/spinner";
import { Tabs } from "@/components/ui/tabs";
import { useAuth } from "@/features/auth/context";
import { downloadPlanImportTemplate, downloadPlanPdf, getAdvocacyPrefill, getPlan, getTransitionPrefill, importPlanFile, PLAN_EXPORT_RESOURCE, savePlan, type Plan, type PlanKind, type PlanSaveBody } from "@/features/plans/api";
import { PLAN_OPTION_LISTS, type OptionSets } from "@/features/plans/columns";
import { useOptionLabels, useOptionSets } from "@/features/refdata/useOptionItems";

import { actionColumns, advocacyColumns, commsColumns, deploymentColumns, resmobColumns, sustainabilityColumns, transitionColumns } from "@/features/plans/columns";
import { ExportMenu } from "@/features/projects/ExportMenu";
import { queryKeys } from "@/lib/query-keys";

// All seven web-owned plan tools (MOB-08/14/15 + MOB-16/17/18/19).
const PLAN_TABS: { key: PlanKind; label: string }[] = [
  { key: "action", label: "Action" },
  { key: "deployment", label: "Deployment" },
  { key: "comms", label: "Communication" },
  { key: "resource-mobilization", label: "Resource mobilization" },
  { key: "advocacy", label: "Advocacy" },
  { key: "transition", label: "Transition" },
  { key: "sustainability", label: "Sustainability" },
];

const SUBTABS = [{ key: "overview", label: "Overview" }, ...PLAN_TABS];

export function PlansTab() {
  const { communityId = "" } = useParams();
  const [tab, setTab] = useState<string>("overview");
  return (
    <div className="space-y-4">
      <Tabs tabs={SUBTABS} active={tab} onChange={setTab} />
      {tab === "overview" ? <PlansOverview communityId={communityId} onOpen={setTab} /> : <PlanEditor key={tab} communityId={communityId} kind={tab as PlanKind} />}
    </div>
  );
}

// --- Overview: per-plan status chips across all seven plan tools ----------- #
function PlansOverview({ communityId, onOpen }: { communityId: string; onOpen: (kind: PlanKind) => void }) {
  const results = useQueries({
    queries: PLAN_TABS.map((t) => ({
      queryKey: queryKeys.plan(communityId, t.key),
      queryFn: async () => (await getPlan(communityId, t.key)).data,
    })),
  });

  if (results.some((r) => r.isLoading))
    return (
      <div className="flex justify-center py-12">
        <Spinner className="h-6 w-6" />
      </div>
    );

  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
      {PLAN_TABS.map((t, i) => {
        const plan = results[i].data;
        const status = plan?.status ?? "draft";
        const rowCount = plan?.rows?.length ?? 0;
        return (
          <button key={t.key} type="button" onClick={() => onOpen(t.key)} className="text-left">
            <Card className="h-full transition-colors hover:border-primary/50">
              <CardContent className="flex items-center justify-between gap-3 pt-6">
                <div>
                  <div className="text-body font-medium text-foreground">{t.label}</div>
                  <div className="mt-1 text-caption text-muted-foreground">
                    {rowCount} {rowCount === 1 ? "row" : "rows"}
                  </div>
                </div>
                <Badge variant={status === "final" ? "outline" : "default"}>{status === "final" ? "Final" : "Draft"}</Badge>
              </CardContent>
            </Card>
          </button>
        );
      })}
    </div>
  );
}

type Header = Pick<PlanSaveBody, "completed_by" | "activity_title" | "activity_location" | "activity_start" | "activity_end" | "program_title" | "project_title" | "project_closure_date">;

function PlanEditor({ communityId, kind }: { communityId: string; kind: PlanKind }) {
  const { hasPermission } = useAuth();
  // The two plans whose rows are activities with evidence (phase 50).
  const activitySource: ActivitySourceKind | null = kind === "action" ? "action_plan" : kind === "transition" ? "transition_roadmap" : null;
  const canEdit = hasPermission("edit_community_mapping");
  const queryClient = useQueryClient();

  const planQuery = useQuery({
    queryKey: queryKeys.plan(communityId, kind),
    queryFn: async () => (await getPlan(communityId, kind)).data,
  });
  const advocacyPrefill = useQuery({
    queryKey: queryKeys.advocacyPrefill(communityId),
    queryFn: async () => (await getAdvocacyPrefill(communityId)).data,
    enabled: kind === "advocacy",
  });
  const transitionPrefill = useQuery({
    queryKey: queryKeys.transitionPrefill(communityId),
    queryFn: async () => (await getTransitionPrefill(communityId)).data,
    enabled: kind === "transition",
  });
  // The coded columns' options are reference data now, not constants in the bundle
  // (W-SYS-013), so an admin's addition reaches the grid. Gated below with the plan
  // itself: a select whose stored value matches no option renders as "—", and a user
  // who touches it during that window writes "" which the 10s autosave then persists.
  const optionSets = useOptionSets(PLAN_OPTION_LISTS);

  const [rows, setRows] = useState<Record<string, unknown>[]>([]);
  const [header, setHeader] = useState<Header>({});
  const [errors, setErrors] = useState<GridError[]>([]);
  const [saveState, setSaveState] = useState<"idle" | "saving" | "saved">("idle");
  const [pdfBusy, setPdfBusy] = useState(false);
  const [importing, setImporting] = useState(false);
  const dirty = useRef(false);
  const loaded = useRef(false);
  // The version this editor is editing on top of. Sent with every save so a write
  // that would erase rows added since (a field worker's approved activity, another
  // editor's row) is refused rather than silently winning.
  const version = useRef(0);

  // Hydrate when the plan loads, and again whenever the server's version has moved
  // past ours while we have nothing unsaved — otherwise a row added elsewhere stays
  // invisible until a full page reload.
  useEffect(() => {
    const p = planQuery.data;
    const behind = p && loaded.current && !dirty.current && p.version !== version.current;
    if (p && (!loaded.current || behind)) {
      loaded.current = true;
      version.current = p.version;
      setRows(p.rows ?? []);
      setHeader({
        completed_by: p.completed_by,
        activity_title: p.activity_title,
        activity_location: p.activity_location,
        activity_start: p.activity_start,
        activity_end: p.activity_end,
        program_title: p.program_title,
        project_title: p.project_title,
        project_closure_date: p.project_closure_date,
      });
    }
  }, [planQuery.data]);

  const persist = useCallback(
    async (mode: "draft" | "finalize" | "reopen" = "draft") => {
      setSaveState("saving");
      const body: PlanSaveBody = {
        rows,
        version: version.current,
        finalize: mode === "finalize",
        reopen: mode === "reopen",
        ...header,
      };
      const res = await savePlan(communityId, kind, body);
      if (res.status && res.data) {
        dirty.current = false;
        version.current = res.data.version;
        setErrors(res.data.errors ?? []);
        setSaveState("saved");
        queryClient.setQueryData(queryKeys.plan(communityId, kind), res.data);
        if (mode === "finalize") toast.success("Plan finalized");
        if (mode === "reopen") toast.success("Plan reopened for editing");
        return;
      }
      // A conflict is not a failed save to retry — the server's rows are the new
      // base. Adopt them, keep the message, and let the user re-apply on top; the
      // alternative is erasing whatever arrived since this editor loaded.
      const conflict = res.error_code === "STALE_PLAN_VERSION";
      if (conflict && res.data) {
        const current = res.data as unknown as Plan;
        version.current = current.version;
        setRows(current.rows ?? []);
        dirty.current = false;
        queryClient.setQueryData(queryKeys.plan(communityId, kind), current);
      }
      const errs = (res.data as unknown as { errors?: GridError[] } | null)?.errors;
      if (errs) setErrors(errs);
      setSaveState("idle");
      toast.error(res.message || "Save failed");
    },
    [rows, header, communityId, kind, queryClient],
  );

  // Autosave draft every 10s while dirty (W-UI-004).
  useEffect(() => {
    if (!canEdit) return;
    const id = setInterval(() => {
      if (dirty.current) void persist("draft");
    }, 10000);
    return () => clearInterval(id);
  }, [canEdit, persist]);

  if (planQuery.isLoading || optionSets.isLoading)
    return (
      <div className="flex justify-center py-12">
        <Spinner className="h-6 w-6" />
      </div>
    );
  const plan = planQuery.data;
  if (!plan) return <ErrorState title="Couldn't load this plan" onRetry={() => planQuery.refetch()} />;

  const columns = columnsFor(kind, optionSets.data ?? {}, advocacyPrefill.data, transitionPrefill.data);
  const fixedRows = kind === "sustainability";

  const onChange = (next: Record<string, unknown>[]) => {
    setRows(next);
    dirty.current = true;
    setSaveState("idle");
  };
  const setH = (patch: Partial<Header>) => {
    setHeader((h) => ({ ...h, ...patch }));
    dirty.current = true;
  };
  const exportPdf = async () => {
    setPdfBusy(true);
    try {
      if (dirty.current && canEdit) await persist("draft"); // flush pending edits so the export is current
      await downloadPlanPdf(communityId, kind);
    } catch {
      toast.error("Export failed");
    } finally {
      setPdfBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Badge variant={plan.status === "final" ? "outline" : "default"}>{plan.status === "final" ? "Final" : "Draft"}</Badge>
          {saveState === "saving" ? <span className="text-caption text-muted-foreground">Saving…</span> : null}
          {saveState === "saved" ? (
            <span className="inline-flex items-center gap-1 text-caption text-muted-foreground">
              <CheckCircle2 className="h-3.5 w-3.5" /> Saved
            </span>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <ExportMenu resource={PLAN_EXPORT_RESOURCE[kind]} filters={{ community: communityId }} />
          <Button variant="secondary" size="sm" onClick={exportPdf} disabled={pdfBusy}>
            <Download className="h-4 w-4" /> {pdfBusy ? "Preparing…" : "PDF"}
          </Button>
          {canEdit && plan.status !== "final" ? (
            <Button
              variant="secondary"
              size="sm"
              onClick={async () => {
                // Flush unsaved edits first: the import appends on top of the saved
                // plan's version, and a buffer left behind would then be stale.
                if (dirty.current) await persist("draft");
                setImporting(true);
              }}
            >
              <FileUp className="h-4 w-4" /> Import from Excel
            </Button>
          ) : null}
          {canEdit ? (
            <>
              <Button variant="secondary" size="sm" onClick={() => persist("draft")}>
                Save draft
              </Button>
              {plan.status === "final" ? (
                <Button variant="secondary" size="sm" onClick={() => persist("reopen")}>
                  Reopen for editing
                </Button>
              ) : (
                <Button size="sm" onClick={() => persist("finalize")}>
                  Finalize
                </Button>
              )}
            </>
          ) : null}
        </div>
      </div>

      <PlanChips plan={plan} kind={kind} />
      <PlanHeaderFields kind={kind} plan={plan} header={header} canEdit={canEdit} setH={setH} />

      <RepeatableGrid
        columns={columns}
        rows={rows}
        onChange={onChange}
        errors={errors}
        readOnly={!canEdit}
        fixedRows={fixedRows}
        emptyHint="No rows yet — add one to start planning."
        rowMenu={activitySource ? (row) => <PlanRowMenu communityId={communityId} source={activitySource} row={row} /> : undefined}
      />

      {importing ? (
        <ImportWizard
          title="Import plan rows from Excel"
          slug={`${kind}-plan`}
          noun={kind === "sustainability" ? "areas" : "rows"}
          hint={
            kind === "sustainability"
              ? "Download the template, fill in the areas you are assessing, then upload it. Each row updates the area it names; nothing is written until every row is valid."
              : "Download the template, add one row per line of the plan, then upload it. Rows are added after the plan's existing rows; nothing is written until every row is valid."
          }
          onDownloadTemplate={() => downloadPlanImportTemplate(communityId, kind)}
          onUpload={(file, commit) => importPlanFile(communityId, kind, file, commit)}
          onClose={() => setImporting(false)}
          onImported={() => queryClient.invalidateQueries({ queryKey: queryKeys.plan(communityId, kind) })}
        />
      ) : null}

      {kind === "transition" ? <TransitionGantt rows={rows} /> : null}
      {kind === "sustainability" ? <ReadinessDonut rows={rows} /> : null}
    </div>
  );
}

function columnsFor(kind: PlanKind, sets: OptionSets, advocacy?: { objectives: string[]; stakeholders: string[] }, transition?: { activities: string[] }): GridColumn[] {
  switch (kind) {
    case "action":
      return actionColumns(sets);
    case "resource-mobilization":
      return resmobColumns(sets);
    case "advocacy":
      return advocacyColumns(sets, advocacy?.objectives ?? [], advocacy?.stakeholders ?? []);
    case "deployment":
      return deploymentColumns(sets);
    case "comms":
      return commsColumns(sets);
    case "transition":
      return transitionColumns(transition?.activities ?? []);
    case "sustainability":
      return sustainabilityColumns(sets);
  }
}

function PlanHeaderFields({ kind, plan, header, canEdit, setH }: { kind: PlanKind; plan: Plan; header: Header; canEdit: boolean; setH: (patch: Partial<Header>) => void }) {
  if (kind === "action") {
    return (
      <HeaderRow>
        <Field label="Completed by" htmlFor="p-completedby">
          <Input id="p-completedby" value={header.completed_by ?? ""} disabled={!canEdit} onChange={(e) => setH({ completed_by: e.target.value })} />
        </Field>
        {plan.organization_name ? <ReadOnly label="Organization" value={plan.organization_name} /> : null}
      </HeaderRow>
    );
  }
  if (kind === "resource-mobilization") {
    return (
      <HeaderRow>
        <Field label="Activity title" htmlFor="p-title">
          <Input id="p-title" value={header.activity_title ?? ""} disabled={!canEdit} onChange={(e) => setH({ activity_title: e.target.value })} />
        </Field>
        <Field label="Location" htmlFor="p-loc">
          <Input id="p-loc" value={header.activity_location ?? ""} disabled={!canEdit} onChange={(e) => setH({ activity_location: e.target.value })} />
        </Field>
        <Field label="Start" htmlFor="p-start">
          <Input id="p-start" type="date" value={header.activity_start ?? ""} disabled={!canEdit} onChange={(e) => setH({ activity_start: e.target.value || null })} />
        </Field>
        <Field label="End" htmlFor="p-end">
          <Input id="p-end" type="date" value={header.activity_end ?? ""} disabled={!canEdit} onChange={(e) => setH({ activity_end: e.target.value || null })} />
        </Field>
      </HeaderRow>
    );
  }
  if (kind === "comms") {
    return (
      <HeaderRow>
        {plan.organization_name ? <ReadOnly label="Organization" value={plan.organization_name} /> : null}
        <Field label="Activity title" htmlFor="p-title">
          <Input id="p-title" value={header.activity_title ?? ""} disabled={!canEdit} onChange={(e) => setH({ activity_title: e.target.value })} />
        </Field>
        <Field label="Start" htmlFor="p-start">
          <Input id="p-start" type="date" value={header.activity_start ?? ""} disabled={!canEdit} onChange={(e) => setH({ activity_start: e.target.value || null })} />
        </Field>
        <Field label="End" htmlFor="p-end">
          <Input id="p-end" type="date" value={header.activity_end ?? ""} disabled={!canEdit} onChange={(e) => setH({ activity_end: e.target.value || null })} />
        </Field>
      </HeaderRow>
    );
  }
  if (kind === "transition") {
    return (
      <HeaderRow>
        {plan.organization_name ? <ReadOnly label="Organization" value={plan.organization_name} /> : null}
        <Field label="Program title" htmlFor="p-program">
          <Input id="p-program" value={header.program_title ?? ""} disabled={!canEdit} onChange={(e) => setH({ program_title: e.target.value })} />
        </Field>
      </HeaderRow>
    );
  }
  if (kind === "sustainability") {
    return (
      <HeaderRow>
        {plan.organization_name ? <ReadOnly label="Organization" value={plan.organization_name} /> : null}
        <Field label="Project title" htmlFor="p-project">
          <Input id="p-project" value={header.project_title ?? ""} disabled={!canEdit} onChange={(e) => setH({ project_title: e.target.value })} />
        </Field>
        <Field label="Project closure date" htmlFor="p-closure">
          <Input id="p-closure" type="date" value={header.project_closure_date ?? ""} disabled={!canEdit} onChange={(e) => setH({ project_closure_date: e.target.value || null })} />
        </Field>
      </HeaderRow>
    );
  }
  return null;
}

function HeaderRow({ children }: { children: React.ReactNode }) {
  return (
    <Card>
      <CardContent className="grid gap-3 pt-6 sm:grid-cols-2 lg:grid-cols-4">{children}</CardContent>
    </Card>
  );
}

function ReadOnly({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="text-eyebrow uppercase text-muted-foreground">{label}</div>
      <div className="mt-1.5 text-body text-foreground">{value}</div>
    </div>
  );
}

/**
 * The status chips a plan carries.
 *
 * Rendered from whatever codes the server counted rather than from three hardcoded
 * badges — the roll-up used to be a fixed triple on both sides of the wire, so a status
 * an admin added was accepted by every write door and then silently missing here
 * (W-SYS-013). Labels come from the option list, retired codes included, because a code
 * a row still holds must still be named.
 */
function PlanChips({ plan, kind }: { plan: Plan; kind: PlanKind }) {
  const labels = useOptionLabels(["plan_activity_status", "progress_status"]).data ?? {};
  const chips = (counts: Record<string, number>, listCode: string) =>
    Object.entries(counts).map(([code, value]) => (
      <Badge key={code} variant="outline">
        {labels[listCode]?.[code] ?? code} {value}
      </Badge>
    ));

  if (kind === "action" && plan.status_rollup) {
    return <div className="flex flex-wrap gap-2">{chips(plan.status_rollup, "plan_activity_status")}</div>;
  }
  if (kind === "advocacy" && plan.progress) {
    return (
      <div className="flex flex-wrap gap-2">
        {chips(plan.progress.by_status, "progress_status")}
        <Badge variant="outline">Contributions total: {plan.progress.contributions_total.toLocaleString()}</Badge>
      </div>
    );
  }
  return null;
}

// --- MOB-18 mini Gantt strip per row (W-MOB18-010) ------------------------- #
// months as "YYYY-MM"; builds a shared month scale across all rows.
function monthIndex(ym: string): number | null {
  const m = /^(\d{4})-(\d{2})$/.exec(ym);
  if (!m) return null;
  return Number(m[1]) * 12 + (Number(m[2]) - 1);
}

function monthLabel(idx: number): string {
  const year = Math.floor(idx / 12);
  const month = idx % 12;
  return new Date(year, month, 1).toLocaleString(undefined, {
    month: "short",
    year: "2-digit",
  });
}

function TransitionGantt({ rows }: { rows: Record<string, unknown>[] }) {
  const spans = rows.map((row) => {
    const s = monthIndex(String(row.timeline_start ?? ""));
    const e = monthIndex(String(row.timeline_end ?? ""));
    if (s === null && e === null) return null;
    const start = s ?? e!;
    const end = Math.max(start, e ?? start);
    return { start, end, label: String(row.activity ?? "Untitled activity") };
  });
  const bounded = spans.filter((x): x is { start: number; end: number; label: string } => x !== null);
  if (bounded.length === 0) return null;

  const min = Math.min(...bounded.map((s) => s.start));
  const max = Math.max(...bounded.map((s) => s.end));
  const total = max - min + 1;
  const months = Array.from({ length: total }, (_, i) => min + i);

  return (
    <Card>
      <CardContent className="space-y-3 pt-6">
        <div className="text-eyebrow uppercase text-muted-foreground">Timeline</div>
        <div className="overflow-x-auto">
          <div className="min-w-[480px] space-y-1.5">
            <div
              className="grid text-caption text-muted-foreground"
              style={{
                gridTemplateColumns: `180px repeat(${total}, minmax(0, 1fr))`,
              }}
            >
              <div />
              {months.map((m) => (
                <div key={m} className="px-0.5 text-center">
                  {monthLabel(m)}
                </div>
              ))}
            </div>
            {spans.map((span, i) => (
              <div
                key={i}
                className="grid items-center gap-y-1"
                style={{
                  gridTemplateColumns: `180px repeat(${total}, minmax(0, 1fr))`,
                }}
              >
                <div className="truncate pr-2 text-small text-foreground" title={String(rows[i].activity ?? "")}>
                  {String(rows[i].activity ?? "Untitled activity") || "—"}
                </div>
                {span ? (
                  <div
                    className="col-span-full grid"
                    style={{
                      gridColumn: `2 / span ${total}`,
                      gridTemplateColumns: `repeat(${total}, minmax(0, 1fr))`,
                    }}
                  >
                    <div
                      className="h-3 rounded bg-primary"
                      style={{
                        gridColumn: `${span.start - min + 1} / span ${span.end - span.start + 1}`,
                      }}
                      title={`${monthLabel(span.start)} – ${monthLabel(span.end)}`}
                    />
                  </div>
                ) : (
                  <div className="col-span-full text-caption text-muted-foreground" style={{ gridColumn: `2 / span ${total}` }}>
                    No timeline set
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

// --- MOB-19 readiness Yes/Partly/No donut (W-MOB19-010) -------------------- #
const READINESS_COLORS: Record<string, string> = {
  yes: "#16a34a",
  partly: "#d97706",
  no: "#dc2626",
};
const READINESS_LABELS: Record<string, string> = {
  yes: "Yes",
  partly: "Partly",
  no: "No",
};

function ReadinessDonut({ rows }: { rows: Record<string, unknown>[] }) {
  const counts = { yes: 0, partly: 0, no: 0 } as Record<string, number>;
  for (const row of rows) {
    const s = String(row.readiness_status ?? "");
    if (s in counts) counts[s] += 1;
  }
  const assessed = counts.yes + counts.partly + counts.no;
  const total = rows.length || 1;

  // Build conic-gradient stops from the three segments (over all ten areas).
  let acc = 0;
  const stops: string[] = [];
  for (const key of ["yes", "partly", "no"] as const) {
    const frac = counts[key] / total;
    if (frac > 0) {
      stops.push(`${READINESS_COLORS[key]} ${(acc * 100).toFixed(2)}% ${((acc + frac) * 100).toFixed(2)}%`);
      acc += frac;
    }
  }
  if (acc < 1) stops.push(`var(--muted, #e5e7eb) ${(acc * 100).toFixed(2)}% 100%`);

  return (
    <Card>
      <CardContent className="flex flex-wrap items-center gap-6 pt-6">
        <div className="relative h-32 w-32 shrink-0">
          <div className="h-full w-full rounded-full" style={{ background: `conic-gradient(${stops.join(", ")})` }} />
          <div className="absolute inset-[22%] flex flex-col items-center justify-center rounded-full bg-card">
            <div className="text-h4 font-semibold text-foreground">
              {assessed}/{rows.length}
            </div>
            <div className="text-eyebrow uppercase text-muted-foreground">Assessed</div>
          </div>
        </div>
        <div className="space-y-2">
          <div className="text-eyebrow uppercase text-muted-foreground">Readiness</div>
          {(["yes", "partly", "no"] as const).map((key) => (
            <div key={key} className="flex items-center gap-2 text-small">
              <span className="h-3 w-3 rounded-sm" style={{ backgroundColor: READINESS_COLORS[key] }} />
              <span className="text-foreground">{READINESS_LABELS[key]}</span>
              <span className="text-muted-foreground">{counts[key]}</span>
            </div>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}

/** A plan row's gallery / MOVs menu (phase 50). The plan row id is enough: the server
 * finds the tracker row that follows it. A row not yet saved has no id, and no
 * evidence either. */
function PlanRowMenu({ communityId, source, row }: { communityId: string; source: ActivitySourceKind; row: Record<string, unknown> }) {
  const navigate = useNavigate();
  const rowId = typeof row.row_id === "string" ? row.row_id : "";
  const name = (row.activity as string) || "this activity";
  return (
    <RowActionMenu
      label={`More actions for ${name}`}
      actions={[
        { label: "View gallery", icon: Images, disabled: !rowId, onSelect: () => navigate(activityPath(communityId, source, rowId, "gallery")) },
        { label: "View MOVs", icon: FileCheck2, disabled: !rowId, onSelect: () => navigate(activityPath(communityId, source, rowId, "movs")) },
      ]}
    />
  );
}
