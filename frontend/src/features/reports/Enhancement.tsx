import { useMutation } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Copy, Save, Sparkles, Trash2, WandSparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Tabs } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";

import { discardEnhancement, draftAllSections, queueEnhancement, updateEnhancement, updateReport, type AiCapabilities, type EnhancedSection, type NumericFlag, type ReportDetail, type ReportSection } from "./api";
import { isEnhancementInFlight } from "./useAi";

export type EnhancementView = "author" | "side_by_side";

/**
 * "Enhance with AI" (W-REP-011): expands the field officer's own sections into prose
 * grounded in the facts. Rendered only where the server says the report qualifies
 * (`permissions.can_enhance` — a field report on a Tier-A instance, for a session
 * that may edit) and the tier is reachable; the result never overwrites the
 * author's words.
 */
export function EnhanceButton({ report, ai, onChanged }: { report: ReportDetail; ai: AiCapabilities; onChanged: () => void }) {
  const running = isEnhancementInFlight(report.enhancement);
  const enhance = useMutation({
    mutationFn: () => queueEnhancement(report.template, report.id),
    onSuccess: (res) => (res.status ? (toast.success("Enhancing the narrative from the facts"), onChanged()) : toast.error(res.message)),
  });

  if (!ai.drafting || !report.permissions.can_enhance) return null;

  const factsReady = report.facts_state === "ready";
  const blocked = !ai.reachable ? ai.message : !factsReady ? "The enhancement is grounded in the facts — wait for the assembly to finish." : "";
  const again = Boolean(report.enhancement?.status);

  return (
    <Button
      size="sm"
      variant="secondary"
      title={blocked || `Expand the officer's text into grounded prose using ${ai.model_tag}`}
      disabled={running || enhance.isPending || Boolean(blocked)}
      onClick={() => {
        if (again && !window.confirm("Replace the current enhanced narrative with a fresh one? The officer's own text is never touched.")) return;
        enhance.mutate();
      }}
    >
      <WandSparkles className="mr-1.5 h-3.5 w-3.5" />
      {running ? "Enhancing…" : again ? "Enhance again" : "Enhance with AI"}
    </Button>
  );
}

/** "Draft all sections" — the synthesis report's one-click first draft (W-REP-011). */
export function DraftAllButton({ report, ai, onChanged }: { report: ReportDetail; ai: AiCapabilities; onChanged: () => void }) {
  const draftAll = useMutation({
    mutationFn: () => draftAllSections(report.template, report.id),
    onSuccess: (res) => {
      if (!res.status) {
        toast.error(res.message);
        return;
      }
      toast.success(res.data.queued.length ? `Drafting ${res.data.queued.length} sections from the digest` : "Every section is already being drafted");
      onChanged();
    },
  });

  if (report.template !== "project_synthesis" || !ai.drafting || !report.permissions.can_edit) return null;
  const factsReady = report.facts_state === "ready";
  const blocked = !ai.reachable ? ai.message : !factsReady ? "Drafts are written from the digest — wait for it to assemble." : "";
  const running = report.sections.some((s) => ["pending", "running"].includes(s.ai_job?.status ?? ""));
  const hasText = report.sections.some((s) => s.text.trim());

  return (
    <Button
      size="sm"
      title={blocked || "Draft every section from the field-report digest"}
      disabled={running || draftAll.isPending || Boolean(blocked)}
      onClick={() => {
        if (hasText && !window.confirm("Replace the text of every section with fresh drafts?")) return;
        draftAll.mutate();
      }}
    >
      <Sparkles className="mr-1.5 h-3.5 w-3.5" /> {running ? "Drafting…" : "Draft all sections"}
    </Button>
  );
}

/**
 * The enhancement's state, above the sections: pulsing while it runs, honest about
 * a failed section, and — when ready — the provenance (model, prompt, facts version)
 * with the view toggle and Discard. Stale when the facts moved on since.
 */
export function EnhancementBanner({
  report,
  view,
  onView,
  onChanged,
}: {
  report: ReportDetail;
  view: EnhancementView;
  onView: (v: EnhancementView) => void;
  onChanged: () => void;
}) {
  const enhancement = report.enhancement ?? {};
  const discard = useMutation({
    mutationFn: () => discardEnhancement(report.template, report.id),
    onSuccess: (res) => (res.status ? (toast.success("Enhanced narrative discarded"), onView("author"), onChanged()) : toast.error(res.message)),
  });
  if (!enhancement.status) return null;

  const sections = enhancement.sections ?? {};
  const failed = Object.entries(sections).filter(([, s]) => s.status === "failed");
  const openFlags = Object.values(sections).reduce((n, s) => n + (s.flags ?? []).filter((f) => f.status === "open").length, 0);
  const stale = (enhancement.facts_version ?? 0) > 0 && (enhancement.facts_version ?? 0) < report.facts_version;

  if (isEnhancementInFlight(enhancement)) {
    return (
      <Card>
        <CardContent className="flex items-center gap-2 pt-4 text-small text-muted-foreground">
          <WandSparkles className="h-4 w-4 animate-pulse text-interactive" />
          Enhancing the officer's narrative against facts v{enhancement.facts_version}. This runs in the background — sections appear as they finish.
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardContent className="space-y-3 pt-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1 text-small">
            {enhancement.status === "failed" ? (
              <p className="flex items-start gap-2 text-warning">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /> The enhancement failed — the officer's text is untouched. {failed[0]?.[1].error}
              </p>
            ) : (
              <p className="flex items-start gap-2 text-foreground">
                <WandSparkles className="mt-0.5 h-4 w-4 shrink-0 text-interactive" />
                <span>
                  <span className="font-medium">Enhanced narrative</span> by {enhancement.model_tag || "the AI tier"} against facts v{enhancement.facts_version}
                  {enhancement.generated_at ? ` on ${new Date(enhancement.generated_at).toLocaleString()}` : ""}. Kept beside the officer's words, never over them; every
                  number is checked against the facts.
                </span>
              </p>
            )}
            {enhancement.status === "partial" ? (
              <p className="flex items-start gap-2 text-caption text-warning">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                {failed.length} section{failed.length > 1 ? "s" : ""} could not be enhanced: {failed.map(([key, s]) => `${key}${s.error ? ` (${s.error})` : ""}`).join(", ")}.
              </p>
            ) : null}
            {openFlags ? (
              <p className="flex items-start gap-2 text-caption text-warning">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                {openFlags} number{openFlags > 1 ? "s" : ""} in the enhanced text {openFlags > 1 ? "are" : "is"} not in the facts — fix them before exporting the enhanced variant.
              </p>
            ) : enhancement.status !== "failed" ? (
              <p className="flex items-start gap-2 text-caption text-muted-foreground">
                <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-success" /> Every number in the enhanced text is grounded.
                {report.state === "approved" ? " The Export menu offers it as a Word or PDF variant." : " Approve the report to export it."}
              </p>
            ) : null}
            {stale ? (
              <p className="flex items-start gap-2 text-caption text-warning">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" /> The facts have moved to v{report.facts_version} since this was written. Enhance again, or check the figures it quotes.
              </p>
            ) : null}
          </div>
          <div className="flex shrink-0 items-center gap-2">
            {enhancement.status !== "failed" ? (
              <Tabs
                tabs={[
                  { key: "author", label: "Officer's text" },
                  { key: "side_by_side", label: "Side by side" },
                ]}
                active={view}
                onChange={(key) => onView(key as EnhancementView)}
              />
            ) : null}
            {report.permissions.can_enhance ? (
              <Button
                size="sm"
                variant="ghost"
                disabled={discard.isPending}
                onClick={() => {
                  if (window.confirm("Discard the enhanced narrative? The officer's text stays as it is.")) discard.mutate();
                }}
              >
                <Trash2 className="mr-1 h-3.5 w-3.5" /> Discard
              </Button>
            ) : null}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

/** Read-only flags on enhanced text — there is no justify path here; the fix is an edit. */
export function EnhancedFlagList({ flags }: { flags: NumericFlag[] }) {
  const open = flags.filter((f) => f.status === "open");
  if (!open.length) return null;
  return (
    <ul className="space-y-1">
      {open.map((flag) => (
        <li key={flag.canonical} className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/5 px-3 py-2 text-caption">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" />
          <span>
            <span className="font-medium text-foreground">{flag.numeral}</span> is not in the facts document{flag.snippet ? <> — “{flag.snippet}”</> : null}. Edit the enhanced text to remove or correct it.
          </span>
        </li>
      ))}
    </ul>
  );
}

/**
 * The enhanced text of one section, beside the author's (W-REP-011). Editable only
 * where a number needs fixing (the PATCH route); "Use this text" copies it into the
 * author's section through the ordinary save — an edit recorded as one.
 */
export function EnhancedSectionCard({
  report,
  section,
  enhanced,
  onSaved,
}: {
  report: ReportDetail;
  section: ReportSection;
  enhanced: EnhancedSection;
  onSaved: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(enhanced.text);
  useEffect(() => setText(enhanced.text), [enhanced.text]);
  const openFlags = (enhanced.flags ?? []).filter((f) => f.status === "open");

  const save = useMutation({
    mutationFn: () => updateEnhancement(report.template, report.id, { [section.key]: { text } }),
    onSuccess: (res) => (res.status ? (toast.success("Enhanced text saved"), setEditing(false), onSaved()) : toast.error(res.message)),
  });
  const adopt = useMutation({
    mutationFn: () => updateReport(report.template, report.id, { sections: { [section.key]: { text: enhanced.text } } }),
    onSuccess: (res) => (res.status ? (toast.success(`${section.label} replaced with the enhanced text`), onSaved()) : toast.error(res.message)),
  });

  if (enhanced.status === "failed") {
    return (
      <div className="rounded-md border border-warning/40 bg-warning/5 px-3 py-2 text-caption text-foreground">
        <AlertTriangle className="mr-1 inline h-3.5 w-3.5 text-warning" /> This section could not be enhanced. {enhanced.error}
      </div>
    );
  }

  return (
    <div className="space-y-2 rounded-md border border-interactive/30 bg-interactive/5 p-3">
      <div className="flex items-center justify-between gap-2">
        <p className="flex items-center gap-1.5 text-caption font-medium text-foreground">
          <WandSparkles className="h-3.5 w-3.5 text-interactive" /> Enhanced narrative{enhanced.edited ? <Badge variant="outline">edited</Badge> : null}
        </p>
        <div className="flex items-center gap-1">
          {report.permissions.can_enhance ? (
            <Button size="sm" variant="ghost" onClick={() => setEditing((v) => !v)}>
              {editing ? "Cancel" : "Edit"}
            </Button>
          ) : null}
          {report.permissions.can_edit && enhanced.text && !openFlags.length ? (
            <Button
              size="sm"
              variant="ghost"
              disabled={adopt.isPending}
              title="Replace the officer's text for this section with the enhanced version (recorded as an edit)"
              onClick={() => {
                if (window.confirm(`Replace “${section.label}” with the enhanced text? The submitted original is kept for comparison.`)) adopt.mutate();
              }}
            >
              <Copy className="mr-1 h-3.5 w-3.5" /> Use this text
            </Button>
          ) : null}
        </div>
      </div>
      {editing ? (
        <>
          <Textarea rows={6} value={text} onChange={(e) => setText(e.target.value)} />
          <Button size="sm" onClick={() => save.mutate()} disabled={save.isPending || text === enhanced.text}>
            <Save className="mr-1.5 h-3.5 w-3.5" /> {save.isPending ? "Saving…" : "Save enhanced text"}
          </Button>
        </>
      ) : enhanced.text ? (
        <div className="prose-sm whitespace-pre-wrap text-small text-foreground" dangerouslySetInnerHTML={{ __html: enhanced.text }} />
      ) : (
        <p className="text-caption italic text-muted-foreground">The facts supported nothing more for this section.</p>
      )}
      <EnhancedFlagList flags={enhanced.flags ?? []} />
    </div>
  );
}

export interface AcceptAllPlan {
  /** `{section_key: {text}}` — exactly the PATCH body's `sections`. */
  accept: Record<string, { text: string }>;
  /** Sections left as they are, each with the reason, so the confirmation can say so. */
  skipped: { key: string; label: string; reason: string }[];
}

/**
 * Which enhanced sections "Accept all" may adopt — the same rule the per-section
 * "Use this text" button applies (no failure, some text, no open number flag), plus
 * one more: a section whose text is already the enhanced text is not re-saved.
 */
export function planAcceptAll(report: ReportDetail): AcceptAllPlan {
  const enhanced = report.enhancement?.sections ?? {};
  const plan: AcceptAllPlan = { accept: {}, skipped: [] };
  for (const section of report.sections) {
    const body = enhanced[section.key];
    if (!body) continue;
    if (body.status === "failed") plan.skipped.push({ key: section.key, label: section.label, reason: "could not be enhanced" });
    else if (!body.text?.trim()) plan.skipped.push({ key: section.key, label: section.label, reason: "has no enhanced text" });
    else if ((body.flags ?? []).some((f) => f.status === "open")) plan.skipped.push({ key: section.key, label: section.label, reason: "has an unresolved number" });
    else if (body.text === section.text) continue;
    else plan.accept[section.key] = { text: body.text };
  }
  return plan;
}

/**
 * "Accept all AI enhancements" — every clean enhanced section adopted in **one**
 * save, at the foot of the editor. One PATCH, so the server's numeric check runs
 * once over the whole body and the edit history records one change, not twelve.
 */
export function AcceptAllEnhancementsButton({ report, onChanged }: { report: ReportDetail; onChanged: () => void }) {
  const plan = planAcceptAll(report);
  const count = Object.keys(plan.accept).length;
  const accept = useMutation({
    mutationFn: () => updateReport(report.template, report.id, { sections: plan.accept }),
    onSuccess: (res) => (res.status ? (toast.success(`${count} section${count === 1 ? "" : "s"} replaced with the enhanced text`), onChanged()) : toast.error(res.message)),
  });

  if (!report.permissions.can_edit || isEnhancementInFlight(report.enhancement) || !report.enhancement?.status) return null;

  const skippedNote = plan.skipped.length ? `\n\nLeft as they are:\n${plan.skipped.map((s) => `• ${s.label} — ${s.reason}`).join("\n")}` : "";
  return (
    <Card>
      <CardContent className="flex flex-wrap items-center gap-3 pt-4">
        <WandSparkles className="h-4 w-4 text-interactive" />
        <p className="flex-1 text-small text-muted-foreground">
          {count
            ? `${count} section${count === 1 ? " has" : "s have"} an enhanced narrative ready to use.`
            : "Every usable enhancement is already in the report."}
          {plan.skipped.length ? ` ${plan.skipped.length} cannot be accepted yet.` : ""}
        </p>
        <Button
          disabled={!count || accept.isPending}
          onClick={() => {
            if (window.confirm(`Replace ${count} section${count === 1 ? "" : "s"} with the enhanced text? The submitted original is kept for comparison.${skippedNote}`)) accept.mutate();
          }}
        >
          <CheckCircle2 className="mr-1.5 h-4 w-4" /> {accept.isPending ? "Accepting…" : "Accept all AI enhancements"}
        </Button>
      </CardContent>
    </Card>
  );
}
