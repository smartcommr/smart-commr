import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, ClipboardList, Download, PenLine } from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router-dom";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { DataTable, type Column } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetBody, SheetContent, SheetFooter, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { SummaryChips } from "@/components/ui/summary-chips";
import { Tabs } from "@/components/ui/tabs";
import { SearchFilterBar } from "@/components/ui/search-filter-bar";
import { useAuth } from "@/features/auth/context";
import { useOptionLabels } from "@/features/refdata/useOptionItems";
import { downloadBinary } from "@/lib/api/download";
import { queryKeys } from "@/lib/query-keys";
import { cn } from "@/lib/utils";
import { matchesSearch } from "@/lib/use-list-filters";

import {
  editRevisitSummary,
  getTally,
  listNonCompliance,
  listTallies,
  signOffTally,
  SITE_TYPE_LABELS,
  TALLY_SIGNOFF_ROLES,
  tallyReportExportPath,
  type NonComplianceSummary,
  type TallyDetail,
  type TallySummary,
} from "./api";
import { PlanVsActualTable } from "./PlanVsActualTable";
import { TallyReportPanel } from "./TallyReportPanel";

const pct = (rate: number | null) => (rate === null ? "—" : `${Math.round(rate * 1000) / 10}%`);

/**
 * Campaign execution (REP-07 tally + REP-06 non-compliance) review surfaces —
 * W-REP-007. These records are captured on mobile and reach this page only after
 * review approval, so everything shown is official-pool data: the page reviews and
 * signs off, it never creates. The detail drawer carries the cross-check panels
 * (vials arithmetic, immunized ≤ under-5) the reviewer needs to trust the numbers.
 */
export function CampaignPage() {
  const { projectId = "" } = useParams();
  const [tab, setTab] = useState("tallies");
  // The report tab opens the same detail drawer the tally list does; owned here so
  // the two panels share one sheet instead of importing each other.
  const [reportTallyId, setReportTallyId] = useState<string | null>(null);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Campaign execution"
        description="Approved house-to-house tallies and non-compliance revisits for this project, against their DIP day plans."
      />
      <Tabs
        tabs={[
          { key: "tallies", label: "Tally sheets" },
          { key: "report", label: "Tally report" },
          { key: "noncompliance", label: "Revisits" },
          { key: "plan", label: "Plan vs actual" },
        ]}
        active={tab}
        onChange={setTab}
      />
      {tab === "tallies" ? <TalliesPanel projectId={projectId} /> : null}
      {tab === "report" ? <TallyReportPanel projectId={projectId} onOpenTally={setReportTallyId} /> : null}
      {tab === "noncompliance" ? <NonCompliancePanel projectId={projectId} /> : null}
      {tab === "plan" ? <PlanVsActualTable projectId={projectId} /> : null}
      <TallySheetDrawer tallyId={reportTallyId} projectId={projectId} onClose={() => setReportTallyId(null)} />
    </div>
  );
}

function TallySheetDrawer({ tallyId, projectId, onClose }: { tallyId: string | null; projectId: string; onClose: () => void }) {
  return (
    <Sheet open={tallyId !== null} onOpenChange={(open) => !open && onClose()}>
      {/* Wider than the app's other drawers on purpose: a tally carries nine numeric
          columns beside the household head, and at `2xl` the head clipped mid-name. */}
      <SheetContent className="sm:max-w-4xl">
        <SheetHeader>
          <SheetTitle>Tally sheet</SheetTitle>
        </SheetHeader>
        {tallyId ? <TallyDetailPanel tallyId={tallyId} projectId={projectId} /> : null}
      </SheetContent>
    </Sheet>
  );
}

// --- REP-07 tallies -------------------------------------------------------- //
function TalliesPanel({ projectId }: { projectId: string }) {
  const [openId, setOpenId] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const query = useQuery({
    queryKey: queryKeys.tallies(projectId),
    queryFn: async () => (await listTallies({ project: projectId })).data ?? [],
  });
  // Filtered here: the list is the project's whole set, already loaded (phase 52).
  const rows = (query.data ?? []).filter((r) =>
    matchesSearch(search, r.implementation_date, r.identifiers?.settlement, r.team_code, r.identifiers?.team_code, r.field_user?.name),
  );

  const columns: Column<TallySummary>[] = [
    { key: "implementation_date", header: "Date", render: (r) => r.implementation_date ?? "—" },
    { key: "settlement", header: "Settlement", render: (r) => r.identifiers?.settlement || "—" },
    { key: "team", header: "Team", render: (r) => r.team_code || r.identifiers?.team_code || "—" },
    { key: "worker", header: "Field user", render: (r) => r.field_user?.name || "—" },
    { key: "households", header: "Households", className: "text-right", render: (r) => <span className="tabular-nums">{r.totals.households_visited}</span> },
    { key: "immunized", header: "Immunized", className: "text-right", render: (r) => <span className="tabular-nums">{r.totals.children_immunized}</span> },
    { key: "coverage", header: "Coverage", className: "text-right", render: (r) => <span className="tabular-nums">{pct(r.totals.coverage_rate)}</span> },
    {
      key: "revisits",
      header: "Revisits pending",
      className: "text-right",
      render: (r) => (
        <span className="tabular-nums">
          {r.revisit_summary?.pending ?? 0}
          {r.revisit_summary?.edited ? <Badge variant="outline" className="ml-2 text-[10px]">edited</Badge> : null}
        </span>
      ),
    },
    {
      key: "sign_offs",
      header: "Sign-offs",
      render: (r) => (r.sign_offs?.length ? <Badge variant="success">{r.sign_offs.length}</Badge> : <span className="text-muted-foreground">—</span>),
    },
  ];

  return (
    <>
      <SearchFilterBar
        className="mb-3"
        values={search ? { search } : {}}
        onChange={(patch) => setSearch(patch.search ?? "")}
        onClear={() => setSearch("")}
        placeholder="Search settlement, team, field user or date…"
      />
      <DataTable
        columns={columns}
        rows={rows}
        loading={query.isLoading}
        error={query.isError ? "Couldn't load tally sheets." : null}
        onRetry={() => query.refetch()}
        onRowClick={(row) => setOpenId(row.id)}
        emptyState={
          <EmptyState
            icon={ClipboardList}
            title="No approved tallies yet"
            description="House-to-house tallies are captured on mobile against an approved DIP day. They appear here once a reviewer approves them."
          />
        }
      />
      <TallySheetDrawer tallyId={openId} projectId={projectId} onClose={() => setOpenId(null)} />
    </>
  );
}

function TallyDetailPanel({ tallyId, projectId }: { tallyId: string; projectId: string }) {
  const queryClient = useQueryClient();
  const { hasPermission } = useAuth();
  const query = useQuery({ queryKey: queryKeys.tally(tallyId), queryFn: async () => (await getTally(tallyId)).data });
  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.tally(tallyId) });
    queryClient.invalidateQueries({ queryKey: queryKeys.tallies(projectId) });
    queryClient.invalidateQueries({ queryKey: queryKeys.dashboardCampaign(projectId) });
  };

  if (query.isLoading) return <SheetBody><Spinner /></SheetBody>;
  const tally = query.data;
  if (!tally) return <SheetBody><p className="text-body text-muted-foreground">Couldn't load this tally.</p></SheetBody>;

  const exportExcel = () => downloadBinary(tallyReportExportPath({ tally: tally.id }), "tally-sheet.xlsx").catch((e: unknown) => toast.error(e instanceof Error ? e.message : "Export failed"));

  return (
    <>
      <SheetBody className="space-y-5">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="space-y-1">
            <div className="text-h3 text-foreground">{tally.identifiers?.settlement || "Settlement"} · {tally.implementation_date ?? "—"}</div>
            <p className="text-small text-muted-foreground">
              Team {tally.team_code || tally.identifiers?.team_code || "—"} · Field user {tally.field_user?.name || "—"} · Recorder {tally.identifiers?.recorder_name || "—"} · Vaccinator{" "}
              {tally.identifiers?.vaccinator_names || "—"}
            </p>
          </div>
          {/* The paper facsimile of this one tally: same endpoint as the report, narrowed to it. */}
          <Button size="sm" variant="secondary" onClick={() => void exportExcel()}>
            <Download className="mr-1.5 h-3.5 w-3.5" /> Export Excel
          </Button>
        </div>

        <SummaryChips
          chips={[
            { label: "Households", value: tally.totals.households_visited },
            { label: "Under 5", value: tally.totals.children_u5 },
            { label: "Immunized", value: tally.totals.children_immunized },
            { label: "Coverage", value: pct(tally.totals.coverage_rate) },
            { label: "Marks (out of house)", value: tally.totals.out_of_house_total },
            { label: "ZDI 0–11 / 12–59", value: `${tally.totals.zero_dose_0_11 ?? 0} / ${tally.totals.zero_dose_12_59 ?? 0}` },
            { label: "Absent", value: tally.totals.children_absent ?? 0, variant: tally.totals.children_absent ? "warning" : "outline" },
            { label: "Non-compliant", value: tally.totals.children_noncompliant ?? 0, variant: tally.totals.children_noncompliant ? "warning" : "outline" },
          ]}
        />

        <CrossCheckPanel tally={tally} />
        <HouseholdsCard tally={tally} />
        <SitesCard tally={tally} />
        <RevisitsCard tally={tally} />
        <PlanVsActualCard row={tally.plan_vs_actual} />
        <RevisitSummaryCard tally={tally} canEdit={hasPermission("manage_monitoring")} onSaved={invalidate} />
        <SurveillanceCard tally={tally} />
        <SignOffCard tally={tally} canSign={hasPermission("review_submissions")} onSaved={invalidate} />
      </SheetBody>
      <SheetFooter />
    </>
  );
}

/** The reviewer's trust panel (W-REP-007): vials arithmetic + immunized ≤ under-5.
 * Violations should always be empty — the cross-checks refuse a violating record at
 * ingest — so a non-empty list here means data that predates a rule and needs a look. */
function CrossCheckPanel({ tally }: { tally: TallyDetail }) {
  const { violations, vaccine_balance, households_flagged } = tally.cross_checks;
  const clean = violations.length === 0 && households_flagged.length === 0 && vaccine_balance.every((v) => v.ok);

  return (
    <Card>
      <CardContent className="space-y-3 pt-4">
        <div className="flex items-center gap-2">
          {clean ? <CheckCircle2 className="h-4 w-4 text-success" /> : <AlertTriangle className="h-4 w-4 text-warning" />}
          <h3 className="text-h3 text-foreground">Cross-checks</h3>
          {clean ? <Badge variant="success">All rules pass</Badge> : <Badge variant="warning">{violations.length || households_flagged.length} to review</Badge>}
        </div>

        <div className="overflow-x-auto">
          <table className="w-full min-w-[420px] text-small">
            <thead className="text-left text-eyebrow uppercase text-muted-foreground">
              <tr>
                <th className="py-1.5 pr-3">Vaccine</th>
                <th className="py-1.5 pr-3 text-right">Received</th>
                <th className="py-1.5 pr-3 text-right">Used</th>
                <th className="py-1.5 pr-3 text-right">Returned</th>
                <th className="py-1.5 pr-3 text-right">Balance</th>
                <th className="py-1.5" />
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {vaccine_balance.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-2 text-muted-foreground">No vaccine accountability recorded.</td>
                </tr>
              ) : (
                vaccine_balance.map((v) => (
                  <tr key={v.vaccine}>
                    <td className="py-1.5 pr-3 font-medium text-foreground">{v.label}</td>
                    <td className="py-1.5 pr-3 text-right tabular-nums">{v.vials_received}</td>
                    <td className="py-1.5 pr-3 text-right tabular-nums">{v.vials_used}</td>
                    <td className="py-1.5 pr-3 text-right tabular-nums">{v.vials_returned}</td>
                    <td className="py-1.5 pr-3 text-right tabular-nums">{v.balance}</td>
                    <td className="py-1.5">{v.ok ? <CheckCircle2 className="h-3.5 w-3.5 text-success" /> : <AlertTriangle className="h-3.5 w-3.5 text-critical" />}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {households_flagged.length > 0 ? (
          <ul className="space-y-1 text-small text-critical">
            {households_flagged.map((h) => (
              <li key={String(h.n)}>Household {h.n}: {h.children_immunized} immunized against {h.children_u5} children under 5.</li>
            ))}
          </ul>
        ) : null}
        {violations.length > 0 ? (
          <ul className="space-y-1 text-small text-critical">
            {violations.map((v) => (
              <li key={`${v.code}-${v.path}`}>{v.message}</li>
            ))}
          </ul>
        ) : null}
      </CardContent>
    </Card>
  );
}

/** The three admin-editable vocabularies the campaign surfaces name, resolved
 * together so a card gates on one query instead of three.
 *
 * `useOptionLabels` rather than `useOptionItems` on purpose: it covers **retired**
 * items. `noncompliance_reason_codes` carried a placeholder until eHA's own codes
 * landed, and a tally captured against the old one must still read as a sentence
 * rather than as `placeholder_pending_eha`. */
function useCampaignCodeLabels() {
  const query = useOptionLabels(["child_absent_reason_codes", "noncompliance_reason_codes", "revisit_intervener_codes"]);
  return (list: string, code?: string) => (code ? (query.data?.[list]?.[code] ?? code) : "");
}

/** A count that is zero is noise on a grid of a hundred houses — it stays readable
 * but stops competing with the figures a reviewer is actually scanning for. */
function Count({ value }: { value?: number }) {
  const n = value ?? 0;
  return <span className={cn("tabular-nums", n === 0 && "text-muted-foreground/50")}>{n}</span>;
}

/** The household grid as captured, with the derived mark (√ R N Rx —) the paper asks
 * for beside each number. */
function HouseholdsCard({ tally }: { tally: TallyDetail }) {
  const labelOf = useCampaignCodeLabels();
  if (tally.households.length === 0) return null;
  const v2 = (tally.form_version ?? 1) >= 2;
  // Headers never wrap — squeezed into a narrow drawer they used to break mid-word
  // ("NON- COMPL.", "UNDER / 5"), so the table keeps its natural width and the
  // drawer scrolls instead.
  const head = "whitespace-nowrap py-1.5 pr-3";
  return (
    <Card>
      <CardContent className="space-y-2 pt-4">
        <h3 className="text-h3 text-foreground">Households</h3>
        <div className="-mx-1 overflow-x-auto px-1">
          <table className="w-full text-small">
            <thead className="text-left text-eyebrow uppercase text-muted-foreground">
              <tr>
                <th className={head}>#</th>
                <th className={head}>Mark</th>
                <th className={cn(head, "text-right")}>Under 5</th>
                <th className={cn(head, "text-right")}>Immunized</th>
                {v2 ? (
                  <>
                    <th className={cn(head, "text-right")}>ZDI 0–11</th>
                    <th className={cn(head, "text-right")}>ZDI 12–59</th>
                    <th className={cn(head, "text-right")}>Absent</th>
                    <th className={cn(head, "text-right")}>Non-compliant</th>
                    <th className="min-w-[11rem] whitespace-nowrap py-1.5">Household head · reason</th>
                  </>
                ) : null}
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {tally.households.map((h, i) => (
                <tr key={String(h.n ?? i)}>
                  <td className="py-1.5 pr-3 tabular-nums text-foreground">{h.n ?? i + 1}</td>
                  <td className="py-1.5 pr-3"><MarkBadge mark={h.mark} /></td>
                  <td className="py-1.5 pr-3 text-right"><Count value={h.children_u5} /></td>
                  <td className="py-1.5 pr-3 text-right"><Count value={h.children_immunized} /></td>
                  {v2 ? (
                    <>
                      <td className="py-1.5 pr-3 text-right"><Count value={h.zero_dose_0_11} /></td>
                      <td className="py-1.5 pr-3 text-right"><Count value={h.zero_dose_12_59} /></td>
                      <td className="py-1.5 pr-3 text-right"><Count value={h.children_absent} /></td>
                      <td className="py-1.5 pr-3 text-right"><Count value={h.children_noncompliant} /></td>
                      <td className="py-1.5 text-muted-foreground">
                        {[
                          h.head_name,
                          labelOf("child_absent_reason_codes", h.absent_reason_code),
                          labelOf("noncompliance_reason_codes", h.noncompliance_reason_code),
                          h.reason_other,
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </td>
                    </>
                  ) : null}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </CardContent>
    </Card>
  );
}

/** The paper's sign beside a household number, read the same way everywhere: amber
 * while somebody still has to go back, green once they did. */
function MarkBadge({ mark }: { mark?: string[] }) {
  if (!mark || mark.length === 0) return <span className="text-muted-foreground/50">·</span>;
  const resolved = mark.includes("Rx");
  const outstanding = mark.includes("R") || mark.includes("N");
  return <Badge variant={resolved ? "success" : outstanding ? "warning" : "outline"}>{mark.join(" ")}</Badge>;
}

/** Out-of-house sites (v2: one card per site) or the v1 counters, as the paper's marks row. */
function SitesCard({ tally }: { tally: TallyDetail }) {
  const sites = tally.out_of_house_sites ?? [];
  const bySite = Object.entries(tally.marks_by_site ?? {});
  if (sites.length === 0 && bySite.length === 0) return null;
  return (
    <Card>
      <CardContent className="space-y-2 pt-4">
        <h3 className="text-h3 text-foreground">Immunized outside the home (marks)</h3>
        <SummaryChips chips={bySite.map(([code, n]) => ({ label: SITE_TYPE_LABELS[code] ?? code, value: n }))} />
        {sites.length > 0 ? (
          <ul className="space-y-1 text-small text-muted-foreground">
            {sites.map((s, i) => (
              <li key={String(s.n ?? i)}>
                Site {s.n ?? i + 1} · {SITE_TYPE_LABELS[s.site_type ?? ""] ?? s.site_type ?? "—"} · {s.children_immunized ?? 0} immunized
              </li>
            ))}
          </ul>
        ) : null}
      </CardContent>
    </Card>
  );
}

/** Same-day revisits recorded on the tally, and the paper's revisit-strategy split by kind. */
function RevisitsCard({ tally }: { tally: TallyDetail }) {
  const labelOf = useCampaignCodeLabels();
  const kinds = tally.revisit_by_kind;
  const revisits = tally.revisits ?? [];
  if (!kinds || (kinds.child_absent.households === 0 && kinds.noncompliance.households === 0 && revisits.length === 0)) return null;
  return (
    <Card>
      <CardContent className="space-y-2 pt-4">
        <h3 className="text-h3 text-foreground">Revisit strategy</h3>
        <SummaryChips
          chips={[
            { label: "Child absent · households", value: kinds.child_absent.households },
            { label: "absent resolved", value: kinds.child_absent.resolved_households, variant: "success" },
            { label: "absent pending", value: kinds.child_absent.pending_households, variant: kinds.child_absent.pending_households ? "warning" : "outline" },
            { label: "Non-compliance · households", value: kinds.noncompliance.households },
            { label: "NC resolved", value: kinds.noncompliance.resolved_households, variant: "success" },
            { label: "NC pending", value: kinds.noncompliance.pending_households, variant: kinds.noncompliance.pending_households ? "warning" : "outline" },
          ]}
        />
        {revisits.length > 0 ? (
          <ul className="space-y-1 text-small text-muted-foreground">
            {revisits.map((r, i) => (
              <li key={`${r.household_number}-${i}`}>
                Household {r.household_number || "—"} · {r.revisited === "yes" ? `revisited ${r.revisit_date || ""} · ${r.children_immunized_on_revisit ?? 0} immunized` : "not yet revisited"}
                {r.who_intervened_code ? ` · ${labelOf("revisit_intervener_codes", r.who_intervened_code)}` : ""}
              </li>
            ))}
          </ul>
        ) : null}
      </CardContent>
    </Card>
  );
}

function PlanVsActualCard({ row }: { row: TallyDetail["plan_vs_actual"] }) {
  const rows = [
    { label: "Households", planned: row.households_planned, actual: row.households_visited },
    { label: "Vials", planned: row.vials_given, actual: row.vials_used },
    { label: "Doses / immunized", planned: row.vaccine_doses_required, actual: row.children_immunized },
  ];
  return (
    <Card>
      <CardContent className="space-y-2 pt-4">
        <h3 className="text-h3 text-foreground">Plan vs actual</h3>
        <table className="w-full text-small">
          <thead className="text-left text-eyebrow uppercase text-muted-foreground">
            <tr>
              <th className="py-1.5 pr-3" />
              <th className="py-1.5 pr-3 text-right">Planned</th>
              <th className="py-1.5 pr-3 text-right">Actual</th>
              <th className="py-1.5 text-right">Variance</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {rows.map((r) => (
              <tr key={r.label}>
                <td className="py-1.5 pr-3 text-foreground">{r.label}</td>
                <td className="py-1.5 pr-3 text-right tabular-nums">{r.planned}</td>
                <td className="py-1.5 pr-3 text-right tabular-nums">{r.actual}</td>
                <td className="py-1.5 text-right tabular-nums text-muted-foreground">{r.actual - r.planned}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </CardContent>
    </Card>
  );
}

/** Computed-and-editable (ADD-REP REP-07): the deterministic value stays visible
 * next to any override, so a reviewer can always see what the data said. */
function RevisitSummaryCard({ tally, canEdit, onSaved }: { tally: TallyDetail; canEdit: boolean; onSaved: () => void }) {
  const summary = tally.revisit_summary ?? { identified: 0, revisited_resolved: 0, pending: 0 };
  const computed = summary.computed;
  const [editing, setEditing] = useState(false);
  const [values, setValues] = useState({
    identified: String(summary.identified ?? 0),
    revisited_resolved: String(summary.revisited_resolved ?? 0),
    pending: String(summary.pending ?? 0),
  });

  const save = useMutation({
    mutationFn: () =>
      editRevisitSummary(tally.id, {
        identified: Number(values.identified) || 0,
        revisited_resolved: Number(values.revisited_resolved) || 0,
        pending: Number(values.pending) || 0,
      }),
    onSuccess: (res) => {
      if (res.status) {
        toast.success("Revisit summary updated");
        setEditing(false);
        onSaved();
      } else toast.error(res.message);
    },
  });

  return (
    <Card>
      <CardContent className="space-y-3 pt-4">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-h3 text-foreground">Revisit summary</h3>
          {canEdit ? (
            <Button size="sm" variant="ghost" onClick={() => setEditing((v) => !v)}>
              <PenLine className="mr-1.5 h-3.5 w-3.5" /> {editing ? "Cancel" : "Override"}
            </Button>
          ) : null}
        </div>
        {editing ? (
          <div className="grid gap-3 sm:grid-cols-3">
            {(["identified", "revisited_resolved", "pending"] as const).map((key) => (
              <Field key={key} label={key.replace(/_/g, " ")} htmlFor={`revisit-${key}`}>
                <Input id={`revisit-${key}`} type="number" min={0} value={values[key]} onChange={(e) => setValues((v) => ({ ...v, [key]: e.target.value }))} />
              </Field>
            ))}
          </div>
        ) : (
          <SummaryChips
            chips={[
              { label: "Identified", value: summary.identified ?? 0 },
              { label: "Revisited & resolved", value: summary.revisited_resolved ?? 0 },
              { label: "Pending", value: summary.pending ?? 0 },
            ]}
          />
        )}
        {summary.edited && computed ? (
          <p className="text-caption text-muted-foreground">
            Overridden by a reviewer. Computed from the day's non-compliance records: {computed.identified} identified · {computed.revisited_resolved} resolved · {computed.pending} pending.
          </p>
        ) : (
          <p className="text-caption text-muted-foreground">Auto-filled from this DIP day's approved non-compliance records.</p>
        )}
        {editing ? (
          <Button size="sm" onClick={() => save.mutate()} disabled={save.isPending}>
            {save.isPending ? "Saving…" : "Save override"}
          </Button>
        ) : null}
      </CardContent>
    </Card>
  );
}

function SurveillanceCard({ tally }: { tally: TallyDetail }) {
  const guineaWorm = tally.surveillance?.guinea_worm_seen;
  return (
    <Card>
      <CardContent className="space-y-2 pt-4">
        <h3 className="text-h3 text-foreground">Surveillance</h3>
        <div className="flex flex-wrap items-center gap-2 text-small">
          <span className="text-muted-foreground">AFP cases seen</span>
          <Badge variant={tally.surveillance?.afp_cases_seen ? "warning" : "outline"}>{tally.surveillance?.afp_cases_seen ?? 0}</Badge>
          <span className="ml-3 text-muted-foreground">Guinea worm (12 months)</span>
          <Badge variant={guineaWorm ? "warning" : "outline"}>{guineaWorm ? "Yes" : "No"}</Badge>
        </div>
        {tally.supervisor_visits.length > 0 ? (
          <ul className="space-y-1 text-small text-muted-foreground">
            {tally.supervisor_visits.map((v, i) => (
              <li key={i}>
                {v.supervisor_name || "Supervisor"} · households {v.household_at_meet ?? "—"}–{v.household_at_leave ?? "—"} · {v.time || "—"}
              </li>
            ))}
          </ul>
        ) : null}
      </CardContent>
    </Card>
  );
}

/** Sign-offs are recorded as review actions on the approved tally (never images),
 * mirroring the DIP sign-off pattern. */
function SignOffCard({ tally, canSign, onSaved }: { tally: TallyDetail; canSign: boolean; onSaved: () => void }) {
  const [role, setRole] = useState(TALLY_SIGNOFF_ROLES[0].value);
  const sign = useMutation({
    mutationFn: () => signOffTally(tally.id, role),
    onSuccess: (res) => {
      if (res.status) {
        toast.success("Sign-off recorded");
        onSaved();
      } else toast.error(res.message);
    },
  });

  return (
    <Card>
      <CardContent className="space-y-3 pt-4">
        <h3 className="text-h3 text-foreground">Sign-offs</h3>
        {tally.sign_offs.length === 0 ? (
          <p className="text-small text-muted-foreground">No sign-offs recorded yet.</p>
        ) : (
          <ul className="space-y-1 text-small">
            {tally.sign_offs.map((s, i) => (
              <li key={i} className="flex items-center gap-2">
                <CheckCircle2 className="h-3.5 w-3.5 text-success" />
                <span className="font-medium text-foreground">{TALLY_SIGNOFF_ROLES.find((r) => r.value === s.role)?.label ?? s.role}</span>
                <span className="text-muted-foreground">{s.user_name || "—"} · {new Date(s.at).toLocaleString()}</span>
              </li>
            ))}
          </ul>
        )}
        {canSign ? (
          <div className="flex items-end gap-2">
            <div className="w-56">
              <Field label="Role" htmlFor="tally-signoff-role">
                <Select value={role} onValueChange={setRole}>
                  <SelectTrigger id="tally-signoff-role">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {TALLY_SIGNOFF_ROLES.map((r) => (
                      <SelectItem key={r.value} value={r.value}>
                        {r.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </Field>
            </div>
            <Button size="sm" onClick={() => sign.mutate()} disabled={sign.isPending}>
              {sign.isPending ? "Recording…" : "Record sign-off"}
            </Button>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

// --- REP-06 non-compliance ------------------------------------------------- //
function NonCompliancePanel({ projectId }: { projectId: string }) {
  const labelOf = useCampaignCodeLabels();
  const [search, setSearch] = useState("");
  const query = useQuery({
    queryKey: queryKeys.nonCompliance(projectId),
    queryFn: async () => (await listNonCompliance({ project: projectId })).data ?? [],
  });
  const reasonsOf = (r: NonComplianceSummary) =>
    r.aggregates.by_reason.map((b) => labelOf("noncompliance_reason_codes", b.reason_code) || labelOf("child_absent_reason_codes", b.reason_code));
  const rows = (query.data ?? []).filter((r) => matchesSearch(search, r.implementation_date, r.derived_from_tally ? "From tally" : "Revisit form", ...reasonsOf(r)));

  const columns: Column<NonComplianceSummary>[] = [
    { key: "implementation_date", header: "Date", render: (r) => r.implementation_date ?? "—" },
    { key: "source", header: "Source", render: (r) => (r.derived_from_tally ? <Badge variant="outline">From tally</Badge> : <Badge variant="default">Revisit form</Badge>) },
    { key: "households", header: "Households", className: "text-right", render: (r) => <span className="tabular-nums">{r.aggregates.households}</span> },
    { key: "absent", header: "Children absent", className: "text-right", render: (r) => <span className="tabular-nums">{r.aggregates.children_absent}</span> },
    { key: "noncompliant", header: "Non-compliant", className: "text-right", render: (r) => <span className="tabular-nums">{r.aggregates.children_noncompliant}</span> },
    { key: "resolved", header: "Resolved", className: "text-right", render: (r) => <Badge variant="success">{r.aggregates.revisited_resolved}</Badge> },
    { key: "pending", header: "Pending", className: "text-right", render: (r) => (r.aggregates.pending ? <Badge variant="warning">{r.aggregates.pending}</Badge> : <span>0</span>) },
    {
      key: "reasons",
      header: "Reasons",
      render: (r) => (
        <span className="text-muted-foreground">
          {r.aggregates.by_reason
            .map((b) => labelOf("noncompliance_reason_codes", b.reason_code) || labelOf("child_absent_reason_codes", b.reason_code))
            .filter(Boolean)
            .join(", ") || "—"}
        </span>
      ),
    },
  ];

  return (
    <div className="space-y-3">
    <SearchFilterBar values={search ? { search } : {}} onChange={(patch) => setSearch(patch.search ?? "")} onClear={() => setSearch("")} placeholder="Search date, source or reason…" />
    <DataTable
      columns={columns}
      rows={rows}
      loading={query.isLoading}
      error={query.isError ? "Couldn't load non-compliance records." : null}
      onRetry={() => query.refetch()}
      emptyState={
        <EmptyState
          icon={ClipboardList}
          title="No approved revisit records"
          description="Households with a child absent or non-compliant are flagged on the tally at the door and revisited through the Revisits tool. Both appear here once approved."
        />
      }
    />
    </div>
  );
}
