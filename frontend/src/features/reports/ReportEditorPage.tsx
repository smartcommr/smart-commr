import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ArrowLeft, CheckCircle2, MessageSquare, PenLine, RotateCcw, Save, ShieldCheck, Smartphone, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { toast } from "sonner";

import { AccessDenied, isAccessError, orThrow, retryUnlessDenied } from "@/app/denied";
import { BackToTop } from "@/components/ui/back-to-top";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { ErrorState } from "@/components/ui/error-state";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { FullScreenSpinner } from "@/components/ui/spinner";
import { Tabs } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { queryKeys } from "@/lib/query-keys";

import {
  approveReport,
  draftSection,
  getReport,
  justifyFlag,
  regenerateFacts,
  STATE_VARIANT,
  showValue,
  submitReport,
  updateReport,
  type AiCapabilities,
  type FieldGrid,
  type GridCell,
  type NumericFlag,
  type PrefillGrid as PrefillGridType,
  type PrefillRow,
  type ReportDetail,
  type ReportSection,
} from "./api";
import { CommentsPanel } from "./CommentsPanel";
import { AcceptAllEnhancementsButton, DraftAllButton, EnhanceButton, EnhancedSectionCard, EnhancementBanner, type EnhancementView } from "./Enhancement";
import { EvidencePicker } from "./EvidencePicker";
import { FactsPanel } from "./FactsPanel";
import { ReportExportMenu } from "./ReportExportMenu";
import { isDrafting, useAiCapabilities, useAiDraftCollection, useEnhancementCollection } from "./useAi";

/**
 * The report editor (W-REP-001, FR-W-070 steps 2–5): prose on the left, the facts
 * document beside it, prefilled figures editable-with-justification, and every
 * ungrounded numeral flagged inline.
 *
 * Tier A adds one button per section and changes nothing else — with the tier
 * absent (the default) no AI affordance renders and the flow is complete without
 * it (ADD-REP §1.1). Gating is driven entirely by the capabilities endpoint; the
 * server refuses the same requests independently.
 */
export function ReportEditorPage() {
  const { template = "weekly", reportId = "" } = useParams();
  const queryClient = useQueryClient();
  const ai = useAiCapabilities();

  const query = useQuery({
    queryKey: queryKeys.report(reportId),
    queryFn: () => orThrow(getReport(template, reportId)),
    retry: retryUnlessDenied,
    refetchInterval: (q) => (q.state.data && ["pending", "building"].includes(q.state.data.facts_state) ? 1500 : false),
  });

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.report(reportId) });
    queryClient.invalidateQueries({ queryKey: queryKeys.reportsAll });
    // The Field Reports list keys off its own prefix (comment counts, states).
    queryClient.invalidateQueries({ queryKey: queryKeys.fieldReportsAll });
  };

  if (query.isLoading) return <FullScreenSpinner />;
  if (isAccessError(query.error)) return <AccessDenied error={query.error} />;
  const report = query.data;
  if (!report) return <ErrorState title="Report not found" onRetry={() => query.refetch()} />;

  return <Editor report={report} ai={ai} onChanged={invalidate} />;
}

function Editor({ report, ai, onChanged: invalidate }: { report: ReportDetail; ai: AiCapabilities; onChanged: () => void }) {
  // Polling for in-flight drafts is a hook, and hooks cannot live behind the
  // loading guard above — hence a component of its own rather than an early return.
  useAiDraftCollection(report);
  useEnhancementCollection(report);
  const { template, id: reportId } = report;
  // Present only when the editor was opened from a project's Reporting tab.
  const { projectId } = useParams();
  const isField = report.source === "field";
  const [rail, setRail] = useState<"facts" | "comments">("facts");
  // Side by side once an enhanced narrative exists; the officer's text stays the default.
  const [enhancementView, setEnhancementView] = useState<EnhancementView>("author");
  const enhancedSections = report.enhancement?.sections ?? {};
  const sideBySide = enhancementView === "side_by_side" && ["ready", "partial"].includes(report.enhancement?.status ?? "");
  const [focusSection, setFocusSection] = useState<string | null>(null);
  const commentCounts = (report.comments ?? []).reduce<Record<string, number>>((acc, c) => {
    if (c.section_key) acc[c.section_key] = (acc[c.section_key] ?? 0) + 1;
    return acc;
  }, {});
  const openComments = (key: string | null) => {
    setFocusSection(key);
    setRail("comments");
  };

  return (
    <div className="space-y-5">
      <BackToTop />
      <div className="space-y-2">
        <Link to={projectId ? `/projects/${projectId}/reporting/reports${isField ? "?view=field" : ""}` : isField ? "/reports?view=field" : "/reports"} className="inline-flex items-center gap-1 text-small text-interactive hover:underline">
          <ArrowLeft className="h-3.5 w-3.5" /> {isField ? "Field reports" : projectId ? "Project reports" : "Reports"}
        </Link>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1">
            <h1 className="text-h1 text-foreground">{report.title || report.template_label}</h1>
            <p className="text-small text-muted-foreground">
              {report.project_name} · {report.period_start} → {report.period_end} ·{" "}
              {isField ? (
                <>
                  submitted by {report.submitted_by?.name || report.prepared_by || "—"} · {report.community ? `${report.community.name} (${[report.community.lga_name, report.community.state_name].filter(Boolean).join(", ")})` : "project-level"} · submitted{" "}
                  {new Date(report.created_at).toLocaleDateString()}
                </>
              ) : (
                <>
                  prepared by {report.prepared_by || "—"}
                  {report.scope?.label ? ` · ${report.scope.label}` : ""}
                </>
              )}
            </p>
          </div>
          <div className="flex items-center gap-2">
            {isField ? (
              <Badge variant="default" className="gap-1">
                <Smartphone className="h-3 w-3" /> From the field
              </Badge>
            ) : null}
            <Badge variant={STATE_VARIANT[report.state]}>{report.state_label}</Badge>
            {report.open_flags ? (
              <Badge variant="warning" className="gap-1">
                <AlertTriangle className="h-3 w-3" /> {report.open_flags} flagged
              </Badge>
            ) : null}
          </div>
        </div>
      </div>

      <LifecycleBar report={report} ai={ai} onChanged={invalidate} />

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_380px]">
        <div className="space-y-5">
          <EnhancementBanner report={report} view={enhancementView} onView={setEnhancementView} onChanged={invalidate} />
          <HeaderCard report={report} onSaved={invalidate} />
          <PrefillCard report={report} onSaved={invalidate} />
          {report.grids.map((grid) => (
            <GridCard key={grid.path} report={report} grid={grid} onSaved={invalidate} />
          ))}
          {(report.field_grids ?? []).map((grid) => (
            <FieldGridCard key={grid.key} grid={grid} />
          ))}
          {report.sections.map((section) => (
            <SectionCard
              key={section.key}
              report={report}
              section={section}
              ai={ai}
              onSaved={invalidate}
              commentCount={commentCounts[section.key] ?? 0}
              onComments={() => openComments(section.key)}
              enhanced={sideBySide ? enhancedSections[section.key] : undefined}
            />
          ))}
          <EvidencePicker report={report} onSaved={invalidate} />
          {/* At the foot, where a reviewer who has read every section ends up (phase 51). */}
          <AcceptAllEnhancementsButton report={report} onChanged={invalidate} />
        </div>
        <div className="space-y-3 lg:sticky lg:top-4 lg:self-start">
          {/* The facts stay the right rail — "compare with facts" is the review. The
              thread sits beside them rather than under the prose so a reviewer can
              read a comment and the figure it is about at the same time. */}
          <Tabs
            tabs={[
              { key: "facts", label: "Facts" },
              { key: "comments", label: `Comments (${(report.comments ?? []).length})` },
            ]}
            active={rail}
            onChange={(key) => setRail(key as "facts" | "comments")}
          />
          {rail === "comments" ? (
            <CommentsPanel report={report} focusSection={focusSection} onFocusSection={setFocusSection} />
          ) : (
            <FactsPanel
              report={report}
              regenerating={["pending", "building"].includes(report.facts_state) && !report.facts_stalled}
              onRegenerate={
                report.permissions.can_edit
                  ? async () => {
                      const res = await regenerateFacts(template, reportId);
                      if (res.status) {
                        toast.success("Facts assembly queued");
                        invalidate();
                      } else toast.error(res.message);
                    }
                  : undefined
              }
            />
          )}
        </div>
      </div>
    </div>
  );
}

/** The worker's own grid rows, as reported (W-REP-008) — read-only, distinct from the
 * prefilled grids whose rows are the platform's. */
function FieldGridCard({ grid }: { grid: FieldGrid }) {
  if (!grid.rows.length) return null;
  return (
    <Card>
      <CardContent className="space-y-3 pt-4">
        <div className="flex items-start justify-between gap-2">
          <div>
            <h2 className="text-h3 text-foreground">{grid.label}</h2>
            {grid.help_text ? <p className="text-caption text-muted-foreground">{grid.help_text}</p> : null}
          </div>
          <Badge variant="outline" className="gap-1">
            <Smartphone className="h-3 w-3" /> As reported
          </Badge>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[420px] text-small">
            <thead className="text-left text-eyebrow uppercase text-muted-foreground">
              <tr>
                {grid.columns.map((column) => (
                  <th key={column.key} className={`py-1.5 pr-3 ${column.kind !== "text" ? "text-right" : ""}`}>
                    {column.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {grid.rows.map((row, i) => (
                <tr key={i}>
                  {grid.columns.map((column) => (
                    <td key={column.key} className={`py-1.5 pr-3 ${column.kind !== "text" ? "text-right tabular-nums" : ""}`}>
                      {showValue(row[column.key])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </CardContent>
    </Card>
  );
}

/** Submit → approve → export, with the reason approval is blocked stated plainly. */
function LifecycleBar({ report, ai, onChanged }: { report: ReportDetail; ai: AiCapabilities; onChanged: () => void }) {
  const submit = useMutation({
    mutationFn: () => submitReport(report.template, report.id),
    onSuccess: (res) => (res.status ? (toast.success("Sent for review"), onChanged()) : toast.error(res.message)),
  });
  const [signingOff, setSigningOff] = useState(false);
  const approve = useMutation({
    mutationFn: (vars: { gate: string; name: string; role: string }) => approveReport(report.template, report.id, vars.gate, { name: vars.name, role: vars.role }),
    onSuccess: (res) => (res.status ? (toast.success(res.message), setSigningOff(false), onChanged()) : toast.error(res.message)),
  });

  const nextGate = report.gates.find((g) => !g.recorded);

  return (
    <Card>
      <CardContent className="flex flex-wrap items-center justify-between gap-3 pt-4">
        <div className="space-y-1 text-small">
          {report.state === "approved" ? (
            <p className="flex items-center gap-1.5 text-success">
              <CheckCircle2 className="h-4 w-4" /> Approved against facts v{report.approvals[0]?.facts_version} by {report.approvals[0]?.user_name || "—"}. This report is
              part of the official pool and can no longer be edited.
            </p>
          ) : report.approval_blocked_reason ? (
            <p className="flex items-center gap-1.5 text-warning">
              <AlertTriangle className="h-4 w-4" /> {report.approval_blocked_reason} before this can be approved.
            </p>
          ) : (
            <p className="text-muted-foreground">
              {report.state === "drafting" ? "Draft — write the prose, then send it for review." : "In review — approve to publish it to the official pool."}
            </p>
          )}
          {report.gates.length > 1 ? (
            <p className="text-caption text-muted-foreground">
              Sign-off gates: {report.gates.map((g) => `${g.label}${g.recorded ? " ✓" : ""}`).join(" · ")}
            </p>
          ) : null}
        </div>
        <div className="flex items-center gap-2">
          <DraftAllButton report={report} ai={ai} onChanged={onChanged} />
          <EnhanceButton report={report} ai={ai} onChanged={onChanged} />
          {report.state === "drafting" && report.permissions.can_edit ? (
            <Button size="sm" onClick={() => submit.mutate()} disabled={submit.isPending || report.facts_state !== "ready"}>
              Send for review
            </Button>
          ) : null}
          {report.state === "in_review" && report.permissions.can_approve ? (
            <Button size="sm" onClick={() => setSigningOff(true)} disabled={approve.isPending || !report.can_approve}>
              <ShieldCheck className="mr-1.5 h-4 w-4" /> {nextGate ? `Sign off — ${nextGate.label}` : "Approve"}
            </Button>
          ) : null}
          <ReportExportMenu report={report} />
        </div>
      </CardContent>
      {signingOff ? (
        <SignOffDialog
          gateLabel={nextGate?.label ?? "Approval"}
          defaultName={report.prepared_by}
          aiSections={report.ai_drafted_sections}
          pending={approve.isPending}
          onCancel={() => setSigningOff(false)}
          onConfirm={(name, role) => approve.mutate({ gate: nextGate?.key ?? "", name, role })}
        />
      ) : null}
    </Card>
  );
}

/**
 * The sign-off block (REP-02 `sign_off`, REP-04 `acknowledgement`): name, role and
 * date, recorded as an audited action. There is deliberately no signature image —
 * W-REP-004 makes sign-off a recorded action, not a drawing.
 */
function SignOffDialog({
  gateLabel,
  defaultName,
  aiSections,
  pending,
  onCancel,
  onConfirm,
}: {
  gateLabel: string;
  defaultName: string;
  aiSections: ReportDetail["ai_drafted_sections"];
  pending: boolean;
  onCancel: () => void;
  onConfirm: (name: string, role: string) => void;
}) {
  const [name, setName] = useState(defaultName);
  const [role, setRole] = useState("");

  return (
    <Dialog open onOpenChange={(open) => !open && onCancel()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{gateLabel}</DialogTitle>
        </DialogHeader>
        <div className="space-y-4">
          <p className="text-small text-muted-foreground">
            Recording this sign-off stamps your name, role and the facts version you approved against. It is an audited action — no signature image is stored.
          </p>
          {aiSections.length ? (
            <p className="flex items-start gap-2 rounded-md border border-interactive/30 bg-interactive/5 px-3 py-2 text-caption text-muted-foreground">
              <Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-interactive" />
              <span>
                {aiSections.length} section{aiSections.length > 1 ? "s were" : " was"} machine-drafted by {aiSections[0].model_tag}. Your sign-off records that alongside the
                prompt version and the facts version — you are approving the text as it reads now.
              </span>
            </p>
          ) : null}
          <Field label="Name" htmlFor="signoff-name">
            <Input id="signoff-name" value={name} onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field label="Role or designation" htmlFor="signoff-role">
            <Input id="signoff-role" value={role} onChange={(e) => setRole(e.target.value)} placeholder="e.g. State Programme Manager" />
          </Field>
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
          <Button onClick={() => onConfirm(name.trim(), role.trim())} disabled={pending}>
            {pending ? "Recording…" : "Record sign-off"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function HeaderCard({ report, onSaved }: { report: ReportDetail; onSaved: () => void }) {
  const [title, setTitle] = useState(report.title);
  const [preparedBy, setPreparedBy] = useState(report.prepared_by);
  const dirty = title !== report.title || preparedBy !== report.prepared_by;

  const save = useMutation({
    mutationFn: () => updateReport(report.template, report.id, { title, prepared_by: preparedBy }),
    onSuccess: (res) => (res.status ? (toast.success("Saved"), onSaved()) : toast.error(res.message)),
  });

  return (
    <Card>
      <CardContent className="space-y-3 pt-4">
        <h2 className="text-h3 text-foreground">Basic information</h2>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Title" htmlFor="report-title">
            <Input id="report-title" value={title} onChange={(e) => setTitle(e.target.value)} disabled={!report.permissions.can_edit} />
          </Field>
          <Field label="Prepared by" htmlFor="report-prepared-by">
            <Input id="report-prepared-by" value={preparedBy} onChange={(e) => setPreparedBy(e.target.value)} disabled={!report.permissions.can_edit} />
          </Field>
        </div>
        {report.permissions.can_edit && dirty ? (
          <Button size="sm" onClick={() => save.mutate()} disabled={save.isPending}>
            <Save className="mr-1.5 h-3.5 w-3.5" /> Save
          </Button>
        ) : null}
      </CardContent>
    </Card>
  );
}

/**
 * A prefill-grid (REP-02 `activities_table`, `program_performance`). Every cell
 * rides the same override machinery as a scalar figure, so an edited cell shows
 * what the platform computed and why the report departs from it.
 */
function GridCard({ report, grid, onSaved }: { report: ReportDetail; grid: PrefillGridType; onSaved: () => void }) {
  const [editing, setEditing] = useState<PrefillRow | null>(null);

  // A cell is edited through the scalar dialog: same path, same justification rule.
  const asRow = (cell: GridCell, column: PrefillGridType["columns"][number], rowLabel: string): PrefillRow => ({
    path: cell.path,
    label: `${column.label} — ${rowLabel}`,
    kind: (column.kind as PrefillRow["kind"]) ?? "text",
    manual: column.manual,
    minimum: null,
    justification_required: column.justification_required,
    deterministic_value: cell.deterministic_value,
    value: cell.value,
    edited: cell.edited,
    justification: cell.justification,
    actor: cell.actor,
    at: "",
    deterministic_value_at_edit: cell.deterministic_value,
  });

  if (!grid.rows.length) {
    return (
      <Card>
        <CardContent className="space-y-2 pt-4">
          <h2 className="text-h3 text-foreground">{grid.label}</h2>
          <p className="text-small text-muted-foreground">Nothing in this period yet. Approved records for the period fill this table.</p>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardContent className="space-y-3 pt-4">
        <h2 className="text-h3 text-foreground">{grid.label}</h2>
        {grid.help_text ? <p className="text-caption text-muted-foreground">{grid.help_text}</p> : null}
        <div className="overflow-x-auto">
          <table className="w-full min-w-[520px] text-small">
            <thead className="text-left text-eyebrow uppercase text-muted-foreground">
              <tr>
                {grid.columns.map((column) => (
                  <th key={column.key} className={`py-1.5 pr-3 ${column.kind !== "text" ? "text-right" : ""}`}>
                    {column.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {grid.rows.map((row) => (
                <tr key={row.index}>
                  {grid.columns.map((column) => {
                    const cell = row.cells[column.key];
                    if (!cell) return <td key={column.key} className="py-1.5 pr-3" />;
                    const numeric = column.kind !== "text";
                    return (
                      <td key={column.key} className={`py-1.5 pr-3 ${numeric ? "text-right tabular-nums" : ""}`}>
                        <button
                          type="button"
                          className={`text-left ${report.permissions.can_edit ? "hover:underline" : "cursor-default"}`}
                          disabled={!report.permissions.can_edit}
                          onClick={() => setEditing(asRow(cell, column, row.label))}
                        >
                          {showValue(cell.value)}
                        </button>
                        {cell.edited ? <div className="text-caption text-warning">was {showValue(cell.deterministic_value)}</div> : null}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </CardContent>
      {editing ? <PrefillEditDialog report={report} row={editing} onClose={() => setEditing(null)} onSaved={onSaved} /> : null}
    </Card>
  );
}

/** Prefilled figures. An edit keeps the deterministic value visible beside it and
 * requires a justification for targets/achieved/GESI (W-REP-005). */
function PrefillCard({ report, onSaved }: { report: ReportDetail; onSaved: () => void }) {
  const [editing, setEditing] = useState<PrefillRow | null>(null);
  const numeric = report.prefill.filter((row) => row.kind !== "evidence");

  const reset = useMutation({
    mutationFn: (path: string) => updateReport(report.template, report.id, { prefill_overrides: [{ path, reset: true }] }),
    onSuccess: (res) => (res.status ? (toast.success("Restored the deterministic value"), onSaved()) : toast.error(res.message)),
  });

  return (
    <Card>
      <CardContent className="space-y-3 pt-4">
        <h2 className="text-h3 text-foreground">Figures</h2>
        <p className="text-caption text-muted-foreground">
          Prefilled from the facts document. Editing a target, achieved figure or participant count requires a justification, and the original value is kept for provenance.
        </p>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[420px] text-small">
            <thead className="text-left text-eyebrow uppercase text-muted-foreground">
              <tr>
                <th className="py-1.5 pr-3">Element</th>
                <th className="py-1.5 pr-3 text-right">Value</th>
                <th className="py-1.5" />
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {numeric.map((row) => (
                <tr key={row.path}>
                  <td className="py-1.5 pr-3">
                    <div className="text-foreground">{row.label}</div>
                    {row.edited ? (
                      <div className="text-caption text-warning">
                        Edited from {showValue(row.deterministic_value)} — {row.justification} ({row.actor})
                      </div>
                    ) : null}
                  </td>
                  <td className="py-1.5 pr-3 text-right tabular-nums text-foreground">{showValue(row.value)}</td>
                  <td className="py-1.5 text-right">
                    {report.permissions.can_edit && !row.readonly ? (
                      <div className="flex justify-end gap-1">
                        <Button size="sm" variant="ghost" onClick={() => setEditing(row)} aria-label={`Edit ${row.label}`}>
                          <PenLine className="h-3.5 w-3.5" />
                        </Button>
                        {row.edited ? (
                          <Button size="sm" variant="ghost" onClick={() => reset.mutate(row.path)} aria-label={`Restore ${row.label}`}>
                            <RotateCcw className="h-3.5 w-3.5" />
                          </Button>
                        ) : null}
                      </div>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </CardContent>
      {editing ? <PrefillEditDialog report={report} row={editing} onClose={() => setEditing(null)} onSaved={onSaved} /> : null}
    </Card>
  );
}

function PrefillEditDialog({ report, row, onClose, onSaved }: { report: ReportDetail; row: PrefillRow; onClose: () => void; onSaved: () => void }) {
  const [value, setValue] = useState(Array.isArray(row.value) ? row.value.join(", ") : String(row.value ?? ""));
  const [justification, setJustification] = useState(row.justification);

  const save = useMutation({
    mutationFn: () => {
      const parsed = Array.isArray(row.deterministic_value)
        ? value.split(",").map((v) => v.trim()).filter(Boolean)
        : typeof row.deterministic_value === "number" || row.kind === "number" || row.kind === "rate"
          ? Number(value)
          : value;
      return updateReport(report.template, report.id, { prefill_overrides: [{ path: row.path, value: parsed, justification }] });
    },
    onSuccess: (res) => {
      if (!res.status) {
        toast.error(res.message);
        return;
      }
      toast.success("Figure updated");
      onSaved();
      onClose();
    },
  });

  const needsJustification = row.justification_required && !justification.trim();

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Edit {row.label}</DialogTitle>
        </DialogHeader>
        <div className="space-y-4">
          {row.manual ? (
            <p className="text-small text-muted-foreground">No platform record holds this figure, so enter it here. It is stored and audited like every other value in the report.</p>
          ) : (
            <p className="text-small text-muted-foreground">
              The platform computed <span className="font-medium text-foreground tabular-nums">{showValue(row.deterministic_value)}</span> from approved records. That value is
              kept alongside your edit.
            </p>
          )}
          <Field label="Your value" htmlFor="prefill-value">
            <Input id="prefill-value" value={value} onChange={(e) => setValue(e.target.value)} />
          </Field>
          <Field
            label={row.justification_required ? "Justification (required)" : "Justification (optional)"}
            htmlFor="prefill-justification"
            hint={row.manual ? "Optional note on where this figure came from. Recorded in the audit trail." : "Why the computed figure is wrong for this report. Recorded in the audit trail."}
          >
            <Textarea id="prefill-justification" rows={3} value={justification} onChange={(e) => setJustification(e.target.value)} />
          </Field>
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={() => save.mutate()} disabled={needsJustification || save.isPending}>
            {save.isPending ? "Saving…" : "Save edit"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** One prose section: plain rich text (empty by default), its numeric flags, and —
 * where the tier exists — the AI draft affordance and its provenance banner. */
function SectionCard({
  report,
  section,
  ai,
  onSaved,
  commentCount = 0,
  onComments,
  enhanced,
}: {
  report: ReportDetail;
  section: ReportSection;
  ai: AiCapabilities;
  onSaved: () => void;
  commentCount?: number;
  onComments?: () => void;
  /** The AI-enhanced text for this section, when the editor is in side-by-side view. */
  enhanced?: import("./api").EnhancedSection;
}) {
  const [text, setText] = useState(section.text);
  useEffect(() => setText(section.text), [section.text]);
  const dirty = text !== section.text;
  // Tolerate a body the server could not fill (an older row) rather than crash the page.
  const flags = section.flags ?? [];
  const drafting = isDrafting(section);

  const save = useMutation({
    mutationFn: () => updateReport(report.template, report.id, { sections: { [section.key]: { text } } }),
    onSuccess: (res) => (res.status ? (toast.success(`${section.label} saved`), onSaved()) : toast.error(res.message)),
  });

  return (
    <Card>
      <CardContent className="space-y-3 pt-4">
        <div className="flex items-start justify-between gap-2">
          <div>
            <h2 className="text-h3 text-foreground">{section.label}</h2>
            {section.help_text ? <p className="text-caption text-muted-foreground">{section.help_text}</p> : null}
          </div>
          <div className="flex shrink-0 items-center gap-2">
            {section.field_authored && section.edited_after_submission ? <Badge variant="outline">Edited since submission</Badge> : null}
            {flags.length ? (
              <Badge variant={flags.some((f) => f.status === "open") ? "warning" : "outline"}>
                {flags.length} number{flags.length > 1 ? "s" : ""} to check
              </Badge>
            ) : null}
            {onComments ? (
              <Button size="sm" variant="ghost" onClick={onComments} aria-label={`Comments on ${section.label}`}>
                <MessageSquare className="mr-1 h-3.5 w-3.5" /> {commentCount}
              </Button>
            ) : null}
            <DraftButton report={report} section={section} ai={ai} drafting={drafting} onDrafted={onSaved} />
          </div>
        </div>
        {section.field_authored ? (
          <p className="flex items-start gap-2 rounded-md border border-border bg-muted/40 px-3 py-2 text-caption text-muted-foreground">
            <Smartphone className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <span>
              Written by the field officer on the handset{section.edited_after_submission ? " and edited on review — the original is kept for comparison" : ""}. Every number is checked against the facts document.
            </span>
          </p>
        ) : null}
        <AiDraftBanner report={report} section={section} drafting={drafting} />
        <div className={enhanced ? "grid gap-3 lg:grid-cols-2" : undefined}>
          <div className="space-y-2">
            {enhanced ? <p className="text-caption font-medium text-muted-foreground">Officer's text</p> : null}
            <Textarea
              rows={6}
              value={text}
              onChange={(e) => setText(e.target.value)}
              disabled={!report.permissions.can_edit || drafting}
              placeholder={drafting ? "Drafting from the facts document…" : "Write this section using the figures in the facts panel."}
            />
            {report.permissions.can_edit && dirty ? (
              <Button size="sm" onClick={() => save.mutate()} disabled={save.isPending}>
                <Save className="mr-1.5 h-3.5 w-3.5" /> {save.isPending ? "Saving…" : "Save section"}
              </Button>
            ) : null}
          </div>
          {enhanced ? <EnhancedSectionCard report={report} section={section} enhanced={enhanced} onSaved={onSaved} /> : null}
        </div>
        {flags.map((flag) => (
          <FlagRow key={flag.canonical} report={report} sectionKey={section.key} flag={flag} onSaved={onSaved} />
        ))}
      </CardContent>
    </Card>
  );
}

/**
 * "Draft with AI" — rendered only where the instance has the tier, the template
 * marks the section draftable, and the session may edit. An instance at
 * `AI_TIER=none` renders nothing here at all (FR-W-070, alternate flow).
 */
function DraftButton({
  report,
  section,
  ai,
  drafting,
  onDrafted,
}: {
  report: ReportDetail;
  section: ReportSection;
  ai: AiCapabilities;
  drafting: boolean;
  onDrafted: () => void;
}) {
  const draft = useMutation({
    mutationFn: () => draftSection(report.template, report.id, section.key),
    onSuccess: (res) => (res.status ? (toast.success(`Drafting ${section.label.toLowerCase()}`), onDrafted()) : toast.error(res.message)),
  });

  if (!ai.drafting || !section.ai_draftable || !report.permissions.can_edit) return null;

  const factsReady = report.facts_state === "ready";
  // Overwriting prose somebody wrote deserves a confirmation; a first draft does not.
  const confirmNeeded = Boolean(section.text.trim());
  const blocked = !ai.reachable ? ai.message : !factsReady ? "A draft is written from the facts — wait for the assembly to finish." : "";

  return (
    <Button
      size="sm"
      variant="secondary"
      title={blocked || `Draft from the facts document using ${ai.model_tag}`}
      disabled={drafting || draft.isPending || Boolean(blocked)}
      onClick={() => {
        if (confirmNeeded && !window.confirm(`Replace the text in “${section.label}” with a fresh draft?`)) return;
        draft.mutate();
      }}
    >
      <Sparkles className="mr-1.5 h-3.5 w-3.5" />
      {drafting ? "Drafting…" : section.ai_drafted || section.text ? "Re-draft" : "Draft with AI"}
    </Button>
  );
}

/**
 * The machine-drafted watermark (SAD §7.3) — stated beside the prose, and beside
 * the facts panel it was written from. It names the model, the prompt-template
 * version and the facts version, which is exactly what the approval will attest to
 * (P-QA-7). It also says the thing a reader most needs to know: the numbers in
 * this paragraph were checked against the facts, mechanically.
 */
function AiDraftBanner({ report, section, drafting }: { report: ReportDetail; section: ReportSection; drafting: boolean }) {
  const job = section.ai_job ?? {};

  if (drafting) {
    return (
      <p className="flex items-center gap-2 rounded-md border border-interactive/30 bg-interactive/5 px-3 py-2 text-caption text-muted-foreground">
        <Sparkles className="h-3.5 w-3.5 animate-pulse text-interactive" />
        Drafting from facts v{report.facts_version}. This runs in the background — the section fills in when it finishes.
      </p>
    );
  }

  if (job.status === "failed") {
    return (
      <p className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/5 px-3 py-2 text-caption text-foreground">
        <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" />
        <span>
          Drafting failed — the section is untouched. {job.error}
        </span>
      </p>
    );
  }

  if (!section.ai_drafted) return null;

  // The facts moved after the draft was written, so its sentences describe an older
  // document. The post-check has already re-flagged any numeral that stopped being
  // grounded; this says why, and what to do about the prose around them.
  const stale = section.facts_version > 0 && section.facts_version < report.facts_version;

  return (
    <div className="space-y-1 rounded-md border border-interactive/30 bg-interactive/5 px-3 py-2 text-caption text-muted-foreground">
      <p className="flex items-start gap-2">
        <Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-interactive" />
        <span>
          <span className="font-medium text-foreground">Machine-drafted</span> by {section.model_tag} against facts v{section.facts_version}
          {section.edited_after_draft ? ", edited since" : ""}. Every number in it is checked against the facts document; edit freely before approving.
        </span>
      </p>
      {stale ? (
        <p className="flex items-start gap-2 text-warning">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          The facts have moved to v{report.facts_version} since this draft. Re-draft, or check the figures it quotes.
        </p>
      ) : null}
    </div>
  );
}

/** An inline flag with its two resolutions: correct the prose, or justify it. */
function FlagRow({ report, sectionKey, flag, onSaved }: { report: ReportDetail; sectionKey: string; flag: NumericFlag; onSaved: () => void }) {
  const [open, setOpen] = useState(false);
  const [justification, setJustification] = useState("");

  const justify = useMutation({
    mutationFn: () => justifyFlag(report.template, report.id, { section: sectionKey, numeral: flag.numeral, justification }),
    onSuccess: (res) => {
      if (!res.status) {
        toast.error(res.message);
        return;
      }
      toast.success("Override justified");
      setOpen(false);
      onSaved();
    },
  });

  if (flag.status === "justified") {
    return (
      <p className="rounded-md border border-border bg-muted/40 px-3 py-2 text-caption text-muted-foreground">
        <span className="font-medium text-foreground">{flag.numeral}</span> is not in the facts — justified by {flag.actor || "a manager"}: {flag.justification}
      </p>
    );
  }

  return (
    <div className="rounded-md border border-warning/40 bg-warning/5 px-3 py-2">
      <p className="flex items-start gap-2 text-small text-foreground">
        <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" />
        <span>
          <span className="font-medium tabular-nums">{flag.numeral}</span> does not appear in the facts document. Correct the sentence, or justify keeping it.
          {flag.snippet ? <span className="mt-0.5 block text-caption italic text-muted-foreground">“{flag.snippet}”</span> : null}
        </span>
      </p>
      {report.permissions.can_edit ? (
        open ? (
          <div className="mt-2 space-y-2">
            <Textarea rows={2} value={justification} onChange={(e) => setJustification(e.target.value)} placeholder="Why this number belongs in the report" />
            <div className="flex gap-2">
              <Button size="sm" onClick={() => justify.mutate()} disabled={!justification.trim() || justify.isPending}>
                {justify.isPending ? "Saving…" : "Justify and keep"}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
                Cancel
              </Button>
            </div>
          </div>
        ) : (
          <Button size="sm" variant="ghost" className="mt-1" onClick={() => setOpen(true)}>
            Justify this number
          </Button>
        )
      ) : null}
    </div>
  );
}
