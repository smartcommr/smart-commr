import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, Database, Loader2, RefreshCw, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { queryKeys } from "@/lib/query-keys";

import { getFactsDiff, showValue, type DigestEntry, type ReportDetail } from "./api";

/**
 * The facts panel that sits beside the editor (W-REP-001). It is the writer's
 * source of truth: every number they may use is here, and nothing else is. The
 * version selector and diff exist because facts can be regenerated mid-edit
 * (FR-W-070 alternate flow) and the writer must see exactly what moved.
 */
/** How an activity report's attendance was matched (W-MON-04-040). */
const ANCHOR_MODE_LABEL: Record<string, string> = {
  row: "The plan row's own attendance",
  title: "Attendance with this activity's title",
  inferred: "Attendance in this community and period",
  none: "—",
};

export function FactsPanel({ report, onRegenerate, regenerating }: { report: ReportDetail; onRegenerate?: () => void; regenerating?: boolean }) {
  const doc = report.facts.document ?? {};
  // REP-05 names its participants block `gesi`; the other templates use `participants`.
  const gesi = doc.gesi ?? doc.participants;
  // A roll-up (W-REP-012) digests activity reports; a synthesis digests field reports.
  const rollup = doc.template === "weekly" || doc.template === "monthly";
  const stale = report.sources_current?.new ?? 0;
  // A stalled build is not an assembling one: no worker is coming, so the author gets
  // the retry rather than a progress bar that will never move.
  const assembling = (report.facts_state === "pending" || report.facts_state === "building") && !report.facts_stalled;
  const [showDiff, setShowDiff] = useState(false);

  return (
    <div className="space-y-4">
      <Card>
        <CardContent className="space-y-3 pt-4">
          <div className="flex items-start justify-between gap-2">
            <div className="flex items-center gap-2">
              <Database className="h-4 w-4 text-muted-foreground" />
              <h2 className="text-h3 text-foreground">Facts</h2>
              {report.facts_state === "ready" ? <Badge variant="outline">v{report.facts.version}</Badge> : null}
            </div>
            {onRegenerate ? (
              <Button size="sm" variant="ghost" onClick={onRegenerate} disabled={regenerating || assembling}>
                <RefreshCw className={`mr-1.5 h-3.5 w-3.5 ${regenerating ? "animate-spin" : ""}`} /> Regenerate
              </Button>
            ) : null}
          </div>

          {assembling ? <FactsProgressBar report={report} /> : null}
          {report.facts_stalled ? (
            <p className="flex items-start gap-2 text-small text-destructive">
              <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />
              Facts assembly never completed — the job was queued but no worker ran it. Regenerate to try again.
            </p>
          ) : null}
          {report.facts_state === "failed" ? (
            <p className="flex items-start gap-2 text-small text-destructive">
              <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />
              Facts assembly failed: {report.facts_error || "unknown error"}. Fix the cause and regenerate.
            </p>
          ) : null}

          <p className="flex items-start gap-2 text-caption text-muted-foreground">
            <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-success" />
            Assembled from approved records for {doc.scope?.period_start} → {doc.scope?.period_end}. Unreviewed capture is excluded by design.
          </p>

          {report.facts.versions.length > 1 ? (
            <Button size="sm" variant="ghost" onClick={() => setShowDiff((v) => !v)}>
              {showDiff ? "Hide" : "Show"} what changed in v{report.facts.version}
            </Button>
          ) : null}
        </CardContent>
      </Card>

      {showDiff ? <FactsDiffCard report={report} /> : null}

      {stale > 0 ? (
        <Card className="border-warning/40">
          <CardContent className="flex items-start gap-2 pt-4 text-small">
            <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
            <div className="space-y-1">
              <p className="text-foreground">
                {stale} activity report{stale > 1 ? "s were" : " was"} approved after these facts were built. Regenerate to roll {stale > 1 ? "them" : "it"} in.
              </p>
              {onRegenerate ? (
                <Button size="sm" variant="outline" onClick={onRegenerate} disabled={regenerating || assembling}>
                  <RefreshCw className={`mr-1.5 h-3.5 w-3.5 ${regenerating ? "animate-spin" : ""}`} /> Regenerate facts
                </Button>
              ) : null}
            </div>
          </CardContent>
        </Card>
      ) : null}

      {/* Each template's facts document has its own shape, so the panel renders the
          blocks the document actually carries rather than the weekly ones. A group
          with no source block is omitted, not shown as a column of dashes. */}
      {doc.sources ? (
        <FactsGroup
          title={rollup ? "Activity reports rolled up" : "Field reports digested"}
          rows={[
            [rollup ? "Rolled up" : "Synthesised", showValue(doc.sources.report_count)],
            [rollup ? "Approved in scope" : "Matched the filter", showValue(doc.sources.reports_matched)],
            ["Omitted (budget)", showValue(doc.sources.reports_omitted)],
            ...(doc.sources.weekly_report_count !== undefined ? [["Weekly reports for the month", showValue(doc.sources.weekly_report_count)] as [string, string]] : []),
            ...Object.entries(doc.sources.by_template ?? {}).map(([key, value]) => [label(key), showValue(value)] as [string, string]),
            ...Object.entries(doc.sources.by_status ?? {}).map(([key, value]) => [`Status: ${label(key)}`, showValue(value)] as [string, string]),
          ]}
        />
      ) : null}
      {doc.meta?.notes?.length ? <NotesCard title="Digest notes" notes={doc.meta.notes.map((text) => ({ label: "", text }))} /> : null}
      {doc.reports ? <SourceReportsCard title={rollup ? "Source activity reports" : "Digested field reports"} entries={doc.reports} /> : null}
      {doc.weekly_reports ? <SourceReportsCard title="Weekly reports for the month" entries={doc.weekly_reports} /> : null}
      {doc.coverage ? (
        <FactsGroup
          title="Coverage"
          rows={[
            ["Communities in scope", showValue(doc.coverage.communities_in_scope)],
            ["Communities reporting", showValue(doc.coverage.communities_reporting)],
            ["Without a report", doc.coverage.without_reports.length ? doc.coverage.without_reports.join(", ") : "—"],
          ]}
        />
      ) : null}
      {doc.budget ? (
        <FactsGroup
          title="Budget (₦)"
          rows={[
            ["Budgeted", showValue(doc.budget.amount_budgeted)],
            ["Spent", showValue(doc.budget.amount_spent)],
            ["Variance", showValue(doc.budget.variance)],
          ]}
        />
      ) : null}
      {doc.locations_covered ? <FactsGroup title="Locations covered" rows={[["Communities", showValue(doc.locations_covered?.names)]]} /> : null}
      {doc.header ? (
        <FactsGroup title="Activity" rows={Object.entries(doc.header).map(([key, value]) => [label(key), showValue(value)])} />
      ) : null}
      {doc.basic_info ? (
        <FactsGroup title="Basic information" rows={Object.entries(doc.basic_info).map(([key, value]) => [label(key), showValue(value)])} />
      ) : null}
      {doc.targets ? <FactsGroup title="Planned target" rows={Object.entries(doc.targets).map(([key, value]) => [label(key), showValue(value)])} /> : null}
      {doc.achieved ? <FactsGroup title="Target achieved" rows={Object.entries(doc.achieved).map(([key, value]) => [label(key), showValue(value)])} /> : null}
      {gesi ? (
        <FactsGroup
          title="Participants (GESI)"
          rows={[
            ["Total", showValue(gesi.total)],
            ["Female", showValue(gesi.by_sex?.female)],
            ["Male", showValue(gesi.by_sex?.male)],
            ["Sex not recorded", showValue(gesi.by_sex?.unspecified)],
            ["With a special need", showValue(gesi.special_need)],
            // A roll-up sums reports, not sessions — the row exists only where a builder counted them.
            ...(gesi.session_count !== undefined ? [["Sessions", showValue(gesi.session_count)] as [string, string]] : []),
            // How those sessions were matched (REP-05 only). An exact anchor and a
            // date-window guess produce the same numbers and are not the same claim,
            // so the reader is told which one they are looking at.
            ...(doc.meta?.anchor && doc.meta.anchor.mode !== "none" ? [["Matched by", ANCHOR_MODE_LABEL[doc.meta.anchor.mode]] as [string, string]] : []),
          ]}
        />
      ) : null}
      {doc.deliverables ? (
        <FactsGroup
          title="Deliverables"
          rows={[
            ["Total", showValue(doc.deliverables.count)],
            ["Completed", showValue(doc.deliverables.completed_count)],
          ]}
        />
      ) : null}

      <ActivitiesCard report={report} />
      <NotesCard title="Community feedback" notes={(doc.feedback?.rows ?? []).map((n) => ({ label: n.community_name ?? "", text: n.observations ?? "" }))} />
      <NotesCard
        title="Challenges"
        notes={(doc.challenges?.rows ?? []).map((n) => ({ label: n.community_name ?? "", text: n.observations || n.comments || n.follow_up_action || "" }))}
      />
      <EvidenceCard report={report} />
    </div>
  );
}

function label(key: string): string {
  return key.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
}

function FactsProgressBar({ report }: { report: ReportDetail }) {
  const { step = 0, steps_total: total = 0, step_label: stepLabel = "Queued" } = report.facts_progress ?? {};
  const percent = total ? Math.round((step / total) * 100) : 5;
  return (
    <div className="space-y-1.5">
      <div className="flex items-center gap-2 text-small text-foreground">
        <Loader2 className="h-3.5 w-3.5 animate-spin" />
        {stepLabel}
        {total ? <span className="text-muted-foreground tabular-nums">({step}/{total})</span> : null}
      </div>
      <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
        <div className="h-full rounded-full bg-interactive transition-all" style={{ width: `${percent}%` }} />
      </div>
    </div>
  );
}

function FactsDiffCard({ report }: { report: ReportDetail }) {
  const query = useQuery({
    queryKey: queryKeys.reportFactsDiff(report.id, report.facts.version),
    queryFn: async () => (await getFactsDiff(report.template, report.id)).data,
  });
  const diff = query.data;

  return (
    <Card>
      <CardContent className="space-y-2 pt-4">
        <h3 className="text-h3 text-foreground">
          v{diff?.from_version ?? "—"} → v{diff?.to_version ?? report.facts.version}
        </h3>
        {query.isLoading ? (
          <p className="text-small text-muted-foreground">Computing the diff…</p>
        ) : !diff || diff.changed_paths.length === 0 ? (
          <p className="text-small text-muted-foreground">Nothing changed between these versions.</p>
        ) : (
          <>
            {diff.affected_prefill_paths.length > 0 ? (
              <p className="text-small text-warning">
                {diff.affected_prefill_paths.length} prefilled figure{diff.affected_prefill_paths.length > 1 ? "s" : ""} moved — check them before signing off.
              </p>
            ) : null}
            <ul className="space-y-1 text-small">
              {diff.changed.slice(0, 25).map((row) => (
                <li key={row.path} className="flex flex-wrap items-baseline gap-1.5">
                  <span className="font-medium text-foreground">{row.path}</span>
                  <span className="text-muted-foreground line-through">{showValue(row.from)}</span>
                  <span aria-hidden>→</span>
                  <span className="tabular-nums text-foreground">{showValue(row.to)}</span>
                </li>
              ))}
            </ul>
            {diff.added.length || diff.removed.length ? (
              <p className="text-caption text-muted-foreground">
                {diff.added.length} added · {diff.removed.length} removed
              </p>
            ) : null}
          </>
        )}
      </CardContent>
    </Card>
  );
}

function FactsGroup({ title, rows }: { title: string; rows: [string, string][] }) {
  if (!rows.length) return null;
  return (
    <Card>
      <CardContent className="space-y-2 pt-4">
        <h3 className="text-h3 text-foreground">{title}</h3>
        <dl className="space-y-1 text-small">
          {rows.map(([key, value]) => (
            <div key={key} className="flex items-baseline justify-between gap-3">
              <dt className="text-muted-foreground">{key}</dt>
              <dd className="tabular-nums text-foreground">{value}</dd>
            </div>
          ))}
        </dl>
      </CardContent>
    </Card>
  );
}

function ActivitiesCard({ report }: { report: ReportDetail }) {
  const rows = report.facts.document?.activities?.rows ?? [];
  // A roll-up's activities *are* its source reports, listed with links above; a
  // synthesis still carries the period's tracker rows beside its digest.
  if (report.facts.document?.template === "weekly" || report.facts.document?.template === "monthly") return null;
  return (
    <Card>
      <CardContent className="space-y-2 pt-4">
        <h3 className="text-h3 text-foreground">Activities in this period</h3>
        {rows.length === 0 ? (
          <p className="text-small text-muted-foreground">No tracker activity fell in this period.</p>
        ) : (
          <ul className="space-y-2 text-small">
            {rows.map((row) => (
              <li key={row.row_id ?? row.report_id} className="space-y-0.5">
                <div className="flex items-start justify-between gap-2">
                  <span className="font-medium text-foreground">{row.activity || "Untitled activity"}</span>
                  <Badge variant="outline">{row.status || "—"}</Badge>
                </div>
                <p className="text-caption text-muted-foreground">
                  {row.community_name || "—"}
                  {row.start_date ? ` · ${row.start_date}` : ""}
                  {row.responsible ? ` · ${row.responsible}` : ""}
                </p>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

/** The reports a roll-up or synthesis digested (W-REP-011/012), each a link to its
 * own editor — every figure in the facts traces to one of these. */
function SourceReportsCard({ title, entries }: { title: string; entries: DigestEntry[] }) {
  const { projectId } = useParams();
  const href = (entry: DigestEntry) => (projectId ? `/projects/${projectId}/reporting/reports/${entry.template}/${entry.id}` : `/reports/${entry.template}/${entry.id}`);
  return (
    <Card>
      <CardContent className="space-y-2 pt-4">
        <h3 className="text-h3 text-foreground">{title}</h3>
        {entries.length === 0 ? (
          <p className="text-small text-muted-foreground">No approved report in this scope and period yet.</p>
        ) : (
          <ul className="space-y-2 text-small">
            {entries.map((entry) => {
              const participants = entry.figures?.["gesi.total"];
              return (
                <li key={entry.id} className="space-y-0.5">
                  <div className="flex items-start justify-between gap-2">
                    <Link to={href(entry)} className="font-medium text-interactive hover:underline">
                      {entry.activity || entry.title || label(entry.template)}
                    </Link>
                    {entry.status ? <Badge variant="outline">{entry.status}</Badge> : entry.scope_label ? <Badge variant="outline">{entry.scope_label}</Badge> : null}
                  </div>
                  <p className="text-caption text-muted-foreground">
                    {[entry.community, entry.period_start === entry.period_end ? entry.period_start : `${entry.period_start} → ${entry.period_end}`, entry.submitted_by, participants !== undefined ? `${showValue(participants)} participants` : ""]
                      .filter(Boolean)
                      .join(" · ")}
                  </p>
                </li>
              );
            })}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

function NotesCard({ title, notes }: { title: string; notes: { label: string; text: string }[] }) {
  const real = notes.filter((n) => n.text.trim());
  return (
    <Card>
      <CardContent className="space-y-2 pt-4">
        <h3 className="text-h3 text-foreground">{title}</h3>
        {real.length === 0 ? (
          <p className="text-small text-muted-foreground">Nothing recorded for this period.</p>
        ) : (
          <ul className="space-y-2 text-small">
            {real.map((note, i) => (
              <li key={i}>
                <span className="text-foreground">{note.text}</span>
                {note.label ? <span className="text-caption text-muted-foreground"> — {note.label}</span> : null}
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

function EvidenceCard({ report }: { report: ReportDetail }) {
  const items = report.facts.document?.evidence ?? [];
  return (
    <Card>
      <CardContent className="space-y-2 pt-4">
        <h3 className="text-h3 text-foreground">Means of verification</h3>
        {items.length === 0 ? (
          <p className="text-small text-muted-foreground">No sessions or supervision visits in this period to cite.</p>
        ) : (
          <ul className="space-y-1 text-small">
            {items.map((item) => (
              <li key={`${item.kind}-${item.id}`} className="flex items-baseline justify-between gap-2">
                <span className="text-foreground">{item.label}</span>
                <span className="text-caption text-muted-foreground">{item.date ?? "—"}</span>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
