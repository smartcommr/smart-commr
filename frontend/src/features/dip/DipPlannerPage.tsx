import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, CheckCircle2, Download, FileUp, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { toast } from "sonner";

import { AccessDenied, isAccessError, orThrow, retryUnlessDenied } from "@/app/denied";
import { ImportWizard } from "@/components/import-wizard";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { RepeatableGrid, type GridColumn } from "@/components/ui/repeatable-grid";
import { useOptionSets, type OptionChoice } from "@/features/refdata/useOptionItems";
import { Skeleton } from "@/components/ui/skeleton";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { FullScreenSpinner } from "@/components/ui/spinner";
import { Tabs } from "@/components/ui/tabs";
import { getCampaignDay } from "@/features/campaign/api";
import { FileDrop } from "@/features/media/FileDrop";
import { useAuth } from "@/features/auth/context";
import { queryKeys } from "@/lib/query-keys";

import { approveDip, downloadDipDayImportTemplate, downloadDipExcel, getDip, importDipDayFile, listDipAssignees, saveDipDays, saveDipPlaces, SIGNOFF_ROLES, submitDip, updateDip, type DIP, type DIPDay, type DIPPlace, recordDayOutcome, assignDipDay, IMPLEMENTATION_STATUS_LABELS, type DayOutcomeStatus, type ImplementationStatus } from "./api";

const TRANSPORT = ["walk", "motorcycle", "car", "keke_napep", "jeep", "boat"];
const statusTone = (s: string) => (s === "approved" ? "success" : s === "submitted" ? "warning" : "outline");

export function DipPlannerPage() {
  const { projectId = "", dipId = "" } = useParams();
  const queryClient = useQueryClient();
  const { hasPermission } = useAuth();
  const canEdit = hasPermission("edit_community_mapping");
  const canApprove = hasPermission("review_submissions");

  const query = useQuery({ queryKey: queryKeys.dip(dipId), queryFn: () => orThrow(getDip(dipId)), retry: retryUnlessDenied });
  const [tab, setTab] = useState("days");

  if (query.isLoading) return <FullScreenSpinner />;
  if (isAccessError(query.error)) return <AccessDenied error={query.error} />;
  const dip = query.data;
  if (!dip) return <ErrorState title="Couldn't load this DIP" onRetry={() => query.refetch()} />;

  const editable = canEdit && dip.status === "draft";
  const refresh = (next: DIP) => queryClient.setQueryData(queryKeys.dip(dipId), next);

  return (
    <div className="space-y-5">
      <div className="space-y-2">
        <Link to={`/projects/${projectId}/monitoring/dip`} className="inline-flex items-center gap-1 text-small text-interactive hover:underline">
          <ArrowLeft className="h-3.5 w-3.5" /> DIPs
        </Link>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <h1 className="text-h2 text-foreground">{dip.round_type.toUpperCase()} {dip.year}</h1>
            <Badge variant={statusTone(dip.status)}>{dip.status}</Badge>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <ExportExcelButton dipId={dip.id} />
            <ApprovalBar dip={dip} canEdit={canEdit} canApprove={canApprove} onChange={refresh} />
          </div>
        </div>
      </div>

      <SignOffStrip dip={dip} />

      <Tabs tabs={[{ key: "days", label: "Day plans" }, { key: "places", label: "Place listing" }, { key: "map", label: "Catchment map" }]} active={tab} onChange={setTab} />

      {tab === "days" ? <DaysEditor dip={dip} editable={editable} onSaved={refresh} /> : null}
      {tab === "places" ? <PlacesEditor dip={dip} editable={editable} onSaved={refresh} /> : null}
      {tab === "map" ? <MapPanel dip={dip} editable={editable} onSaved={refresh} /> : null}
    </div>
  );
}

// --- Excel export (MOB-13) ------------------------------------------------- #
function ExportExcelButton({ dipId }: { dipId: string }) {
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    try {
      await downloadDipExcel(dipId);
    } catch {
      toast.error("Export failed");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Button variant="secondary" size="sm" disabled={busy} onClick={run}>
      <Download className="h-4 w-4" /> {busy ? "Preparing…" : "Export Excel"}
    </Button>
  );
}

// --- Submit / approve bar (W-MOB13-020) ------------------------------------ #
function ApprovalBar({ dip, canEdit, canApprove, onChange }: { dip: DIP; canEdit: boolean; canApprove: boolean; onChange: (d: DIP) => void }) {
  const [role, setRole] = useState(SIGNOFF_ROLES[0].value);
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    setBusy(true);
    const res = await submitDip(dip.id);
    setBusy(false);
    if (res.status && res.data) { onChange(res.data); toast.success("Submitted for approval"); }
    else toast.error(res.message || "Submit failed");
  };
  const approve = async () => {
    setBusy(true);
    const res = await approveDip(dip.id, role);
    setBusy(false);
    if (res.status && res.data) { onChange(res.data); toast.success("Sign-off recorded"); }
    else toast.error(res.message || "Approval failed");
  };

  if (dip.status === "draft" && canEdit) {
    return <Button size="sm" disabled={busy} onClick={submit}>Submit for approval</Button>;
  }
  if ((dip.status === "submitted" || dip.status === "approved") && canApprove) {
    return (
      <div className="flex items-center gap-2">
        <Select value={role} onValueChange={setRole}>
          <SelectTrigger className="w-48"><SelectValue /></SelectTrigger>
          <SelectContent>{SIGNOFF_ROLES.map((r) => <SelectItem key={r.value} value={r.value}>{r.label}</SelectItem>)}</SelectContent>
        </Select>
        <Button size="sm" disabled={busy} onClick={approve}>Sign off</Button>
      </div>
    );
  }
  return null;
}

function SignOffStrip({ dip }: { dip: DIP }) {
  if (!dip.sign_offs?.length) return null;
  return (
    <div className="flex flex-wrap gap-2">
      {dip.sign_offs.map((s, i) => (
        <Badge key={i} variant="success" className="gap-1">
          <CheckCircle2 className="h-3.5 w-3.5" />
          {SIGNOFF_ROLES.find((r) => r.value === s.role)?.label ?? s.role}
          {s.user_name ? ` · ${s.user_name}` : ""}
        </Badge>
      ))}
    </div>
  );
}

// --- Day plans: left rail + day form (W-MOB13-010) ------------------------- #
function DaysEditor({ dip, editable, onSaved }: { dip: DIP; editable: boolean; onSaved: (d: DIP) => void }) {
  const [days, setDays] = useState<DIPDay[]>(dip.days ?? []);
  const [selected, setSelected] = useState(0);
  const [saving, setSaving] = useState(false);
  const [assigning, setAssigning] = useState(false);
  const { hasPermission } = useAuth();
  useEffect(() => { setDays(dip.days ?? []); }, [dip.days]);
  // Who a day can be given to (W-MOB13-070): the plan's project members, from the
  // same list the server validates against. Loaded while the plan is editable, and
  // also once it is signed off, because assignment stays correctable there.
  const assignees = useQuery({
    queryKey: [...queryKeys.dip(dip.id), "assignees"],
    queryFn: async () => (await listDipAssignees(dip.id)).data ?? [],
    enabled: editable || hasPermission("edit_community_mapping"),
  });

  const patch = (patch: Partial<DIPDay>) => setDays((ds) => ds.map((d, i) => (i === selected ? { ...d, ...patch } : d)));
  const addDay = () => { setDays((ds) => [...ds, { day_date: "" }]); setSelected(days.length); };
  const removeDay = (i: number) => { setDays((ds) => ds.filter((_, idx) => idx !== i)); setSelected(0); };
  const [importing, setImporting] = useState(false);

  const save = async () => {
    setSaving(true);
    const res = await saveDipDays(dip.id, days);
    setSaving(false);
    if (res.status && res.data) { onSaved(res.data); toast.success("Day plans saved"); }
    else {
      const errs = (res.data as unknown as { errors?: { row: number; field: string; message: string }[] } | null)?.errors;
      toast.error(errs?.length ? `${errs[0].message} (day ${errs[0].row + 1})` : res.message || "Save failed");
    }
  };

  const day = days[selected];
  // A day the team captured on the handset (W-MOB13-050) was approved in the review
  // queue; it is shown here but not edited here, and the server ignores it in a
  // day-list save either way — this only makes the screen say what the server does.
  const fromField = day?.source === "field";
  const canEdit = editable && !fromField;
  // Assignment outlives the draft. The day *list* of a signed-off plan is not the
  // planner's to rewrite — `save_days` refuses it — but who walks a day is the
  // roster, not the plan, and it has to stay fixable: migration `0018` left every
  // pre-rule web day unassigned, and a day belonging to nobody is a day no handset
  // shows. Written one day at a time through its own endpoint, like the outcome.
  const canReassign = !canEdit && !fromField && !!day?.id && hasPermission("edit_community_mapping");
  const reassign = async (userId: string) => {
    if (!day?.id) return;
    setAssigning(true);
    const res = await assignDipDay(dip.id, day.id, userId);
    setAssigning(false);
    if (!res.status) return toast.error(res.message || "Could not assign this day");
    toast.success("Day assigned — the handset picks it up on the next sync");
    const fresh = await getDip(dip.id);
    if (fresh.status && fresh.data) onSaved(fresh.data);
  };
  return (
    <div className="grid gap-4 lg:grid-cols-[220px_1fr]">
      <div className="space-y-1">
        {days.map((d, i) => (
          <button key={i} type="button" onClick={() => setSelected(i)} className={`flex w-full items-center justify-between rounded-md border px-3 py-2 text-left text-small ${i === selected ? "border-primary bg-accent" : "border-border hover:bg-accent/50"}`}>
            <span className="flex flex-wrap items-center gap-2">
              Day {i + 1}{d.day_date ? ` · ${d.day_date}` : ""}
              {/* Whose day: every day names its field user; a field day says so too. */}
              {d.assigned_to?.name ? <Badge variant="outline">{d.assigned_to.name}{d.source === "field" ? " · from the field" : ""}</Badge> : d.source === "field" ? <Badge variant="outline">From the field</Badge> : <Badge variant="warning">Unassigned</Badge>}
              {dip.status === "approved" && d.implementation_status ? <StatusChip status={d.implementation_status} /> : null}
            </span>
            {editable && d.source !== "field" ? <Trash2 className="h-3.5 w-3.5 text-destructive" onClick={(e) => { e.stopPropagation(); removeDay(i); }} /> : null}
          </button>
        ))}
        {editable ? <Button variant="secondary" size="sm" className="w-full" onClick={addDay}><Plus className="h-4 w-4" /> Add day</Button> : null}
        {editable ? (
          <Button variant="ghost" size="sm" className="w-full" onClick={() => setImporting(true)}>
            <FileUp className="h-4 w-4" /> Import days from Excel
          </Button>
        ) : null}
        {importing ? (
          <ImportWizard
            title="Import day plans from Excel"
            slug="dip-days"
            noun="days"
            hint="Save any days you are editing first. Download the template, add one row per day (date and field user's email are required), then upload it. The days are added to the ones already on this plan; nothing is written until every row is valid."
            onDownloadTemplate={() => downloadDipDayImportTemplate(dip.id)}
            onUpload={(file, commit) => importDipDayFile(dip.id, file, commit)}
            onClose={() => setImporting(false)}
            onImported={async () => {
              const res = await getDip(dip.id);
              if (res.status && res.data) onSaved(res.data);
            }}
          />
        ) : null}
      </div>

      <div className="space-y-4">
        {day ? (
          <Card>
            {fromField ? (
              <p className="mx-6 mt-6 rounded-md border border-border bg-muted/40 px-3 py-2 text-caption text-muted-foreground">
                {day.assigned_to?.name ? `${day.assigned_to.name}'s day plan, ` : "A team member's day plan, "}captured on a handset and approved in the review queue. Every field user files their own days under this plan, so one date can carry several. It is part of this plan as filed; a change is a new capture from the field.
              </p>
            ) : null}
            <CardContent className="grid gap-3 pt-6 sm:grid-cols-2">
              <Field label="Date" htmlFor="d-date"><Input id="d-date" type="date" value={day.day_date ?? ""} disabled={!canEdit} onChange={(e) => patch({ day_date: e.target.value })} /></Field>
              {/* Every day is one person's (W-MOB13-070): their handset is the only one
                  that shows it, so a day with nobody on it is a day nobody sees. */}
              <Field
                label="Assigned to"
                htmlFor="d-owner"
                hint={!day.assigned_to && (canEdit || canReassign) ? "Required — only this person sees the day on their handset." : undefined}
              >
                {canEdit || canReassign ? (
                  <Select
                    value={day.assigned_to?.id || undefined}
                    disabled={assigning}
                    onValueChange={(v) => (canEdit ? patch({ assigned_to: assignees.data?.find((m) => m.id === v) ?? { id: v, name: "" } }) : reassign(v))}
                  >
                    <SelectTrigger id="d-owner"><SelectValue placeholder={assignees.isLoading ? "Loading…" : "Choose a field user…"} /></SelectTrigger>
                    <SelectContent>
                      {(assignees.data ?? []).map((m) => <SelectItem key={m.id} value={m.id}>{m.name}</SelectItem>)}
                      {assignees.data && assignees.data.length === 0 ? <p className="px-2 py-1.5 text-caption text-muted-foreground">Nobody is assigned to this project yet.</p> : null}
                    </SelectContent>
                  </Select>
                ) : (
                  <Input id="d-owner" value={day.assigned_to?.name ?? ""} disabled />
                )}
              </Field>
              <Field label="Settlement/area" htmlFor="d-settl"><Input id="d-settl" value={day.settlement_name ?? ""} disabled={!canEdit} onChange={(e) => patch({ settlement_name: e.target.value })} /></Field>
              <Field label="Distance from team meeting point" htmlFor="d-dist"><Input id="d-dist" placeholder="e.g. 3 km" value={day.distance_from_meeting_point ?? ""} disabled={!canEdit} onChange={(e) => patch({ distance_from_meeting_point: e.target.value })} /></Field>
              <Field label="Estimated travel time" htmlFor="d-travel"><Input id="d-travel" placeholder="e.g. 45 minutes" value={day.estimated_travel_time ?? ""} disabled={!canEdit} onChange={(e) => patch({ estimated_travel_time: e.target.value })} /></Field>
              <Field label="Transport" htmlFor="d-transport">
                <Select value={day.transport || undefined} disabled={!canEdit} onValueChange={(v) => patch({ transport: v })}>
                  <SelectTrigger id="d-transport"><SelectValue placeholder="Select…" /></SelectTrigger>
                  <SelectContent>{TRANSPORT.map((t) => <SelectItem key={t} value={t}>{t.replace("_", " ")}</SelectItem>)}</SelectContent>
                </Select>
              </Field>
              <Field label="Start point (landmark)" htmlFor="d-start"><Input id="d-start" value={day.start_point ?? ""} disabled={!canEdit} onChange={(e) => patch({ start_point: e.target.value })} /></Field>
              <Field label="Via / midpoint" htmlFor="d-via"><Input id="d-via" value={day.via_midpoint ?? ""} disabled={!canEdit} onChange={(e) => patch({ via_midpoint: e.target.value })} /></Field>
              <Field label="End point (landmark)" htmlFor="d-end"><Input id="d-end" value={day.end_point ?? ""} disabled={!canEdit} onChange={(e) => patch({ end_point: e.target.value })} /></Field>
              <Field label="Team meeting point" htmlFor="d-meet"><Input id="d-meet" value={day.team_meeting_point ?? ""} disabled={!canEdit} onChange={(e) => patch({ team_meeting_point: e.target.value })} /></Field>
              <NumField label="Households planned" value={day.households_planned} disabled={!canEdit} onChange={(v) => patch({ households_planned: v })} />
              <NumField label="Vaccine doses required" value={day.vaccine_doses_required} disabled={!canEdit} onChange={(v) => patch({ vaccine_doses_required: v })} />
              <NumField label="Vials given" value={day.vials_given} disabled={!canEdit} onChange={(v) => patch({ vials_given: v })} />
              <NumField label="Safety boxes" value={day.safety_boxes} disabled={!canEdit} onChange={(v) => patch({ safety_boxes: v })} />
            </CardContent>
          </Card>
        ) : (
          <p className="rounded-lg border border-dashed border-border p-6 text-center text-small text-muted-foreground">No days yet.{editable ? " Add one to start planning." : ""}</p>
        )}
        {editable ? <Button size="sm" disabled={saving} onClick={save}>Save day plans</Button> : null}
        {dip.status === "approved" && day?.id ? <DayOutcomeCard dip={dip} day={day} onSaved={onSaved} /> : null}
        {dip.status === "approved" && day?.id ? <DayExecutionPanel dayId={day.id} projectId={dip.project} /> : null}
      </div>
    </div>
  );
}

/** What became of a planned day (W-MOB13-060). Neutral tones on purpose: the four
 * sync colours mean one thing each everywhere, and "not achieved" is not a sync state. */
function StatusChip({ status }: { status: ImplementationStatus }) {
  const variant = status === "achieved" ? "success" : status === "not_achieved" ? "destructive" : status === "partially_achieved" ? "warning" : "outline";
  return <Badge variant={variant}>{IMPLEMENTATION_STATUS_LABELS[status] ?? status}</Badge>;
}

/** Record or correct a day's outcome from the planner (W-MOB13-060). The team records
 * it on the handset after the day; this is the supervisor's correction path and runs
 * the same rules server-side — including the version check, so a stale write is
 * refused with the current record and the page refetches, as the tracker grid does. */
function DayOutcomeCard({ dip, day, onSaved }: { dip: DIP; day: DIPDay; onSaved: (d: DIP) => void }) {
  const { hasPermission } = useAuth();
  const canRecord = hasPermission("edit_community_mapping");
  const reasons = useOptionSets(["day_outcome_reasons"]).data?.day_outcome_reasons ?? [];
  const current = day.outcome;
  const [status, setStatus] = useState<DayOutcomeStatus | "">(current?.status ?? "");
  const [reason, setReason] = useState(current?.reason_code ?? "");
  const [comment, setComment] = useState(current?.comment ?? "");
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    setStatus(current?.status ?? "");
    setReason(current?.reason_code ?? "");
    setComment(current?.comment ?? "");
  }, [current?.status, current?.reason_code, current?.comment, current?.outcome_version]);

  const dayReached = !day.day_date || day.day_date <= new Date().toISOString().slice(0, 10);
  const needsReason = status !== "" && status !== "achieved";

  const save = async () => {
    if (!status || !day.id) return;
    setSaving(true);
    const res = await recordDayOutcome(dip.id, day.id, { outcome_version: current?.outcome_version ?? 1, status, reason_code: needsReason ? reason : "", comment });
    setSaving(false);
    if (res.status) {
      toast.success("Day outcome recorded");
      const fresh = await getDip(dip.id);
      if (fresh.status && fresh.data) onSaved(fresh.data);
    } else {
      toast.error(res.message); // STALE_ROW_VERSION → "changed by someone else"; refetch shows the current record
      if (res.error_code === "STALE_ROW_VERSION") {
        const fresh = await getDip(dip.id);
        if (fresh.status && fresh.data) onSaved(fresh.data);
      }
    }
  };

  return (
    <Card>
      <CardContent className="space-y-3 pt-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-h3 text-foreground">Day outcome</h3>
          {day.implementation_status ? <StatusChip status={day.implementation_status} /> : null}
        </div>
        {current?.status ? (
          <p className="text-caption text-muted-foreground">
            Recorded{current.by?.name ? ` by ${current.by.name}` : ""}{current.at ? ` on ${current.at.slice(0, 16).replace("T", " ")}` : ""}.
          </p>
        ) : (
          <p className="text-caption text-muted-foreground">
            {dayReached ? "The team records this on the handset after the day. Nothing recorded yet." : "This day has not arrived yet."}
          </p>
        )}
        {canRecord && dayReached ? (
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Status" htmlFor="o-status">
              <Select value={status || undefined} onValueChange={(v) => setStatus(v as DayOutcomeStatus)}>
                <SelectTrigger id="o-status"><SelectValue placeholder="Select…" /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="achieved">Achieved</SelectItem>
                  <SelectItem value="partially_achieved">Partially achieved</SelectItem>
                  <SelectItem value="not_achieved">Not achieved</SelectItem>
                </SelectContent>
              </Select>
            </Field>
            <Field label={needsReason ? "Reason (required)" : "Reason"} htmlFor="o-reason">
              <Select value={reason || undefined} disabled={!needsReason} onValueChange={setReason}>
                <SelectTrigger id="o-reason"><SelectValue placeholder="Select…" /></SelectTrigger>
                <SelectContent>{reasons.map((r) => <SelectItem key={r.value} value={r.value}>{r.label}</SelectItem>)}</SelectContent>
              </Select>
            </Field>
            <div className="sm:col-span-2">
              <Field label="Comment" htmlFor="o-comment"><Input id="o-comment" value={comment} onChange={(e) => setComment(e.target.value)} /></Field>
            </div>
            <div className="sm:col-span-2">
              <Button size="sm" disabled={saving || !status || (needsReason && !reason)} onClick={save}>
                {current?.status ? "Correct outcome" : "Record outcome"}
              </Button>
            </div>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

/** Execution against this day's plan (W-REP-007, closing the W-MOB13-040 seam):
 * approved REP-07 tallies and REP-06 revisits captured on mobile, summed against
 * the plan targets above. Only rendered for an approved DIP — an unapproved plan
 * never reaches a device, so it can have no execution. */
function DayExecutionPanel({ dayId, projectId }: { dayId: string; projectId: string }) {
  const query = useQuery({ queryKey: queryKeys.campaignDay(dayId), queryFn: async () => (await getCampaignDay(dayId)).data });
  if (query.isLoading) return <Skeleton className="h-24 w-full" />;
  const detail = query.data;
  if (!detail) return null;
  const pva = detail.plan_vs_actual;

  return (
    <Card>
      <CardContent className="space-y-3 pt-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-h3 text-foreground">Execution (plan vs actual)</h3>
          {detail.tallies.length === 0 ? (
            <Badge variant="outline">No approved tally yet</Badge>
          ) : (
            <Link to={`/projects/${projectId}/reporting/campaign`} className="text-small text-interactive hover:underline">
              Review tallies
            </Link>
          )}
        </div>
        <div className="grid gap-3 sm:grid-cols-4">
          {[
            { label: "Households", planned: pva.households_planned, actual: pva.households_visited },
            { label: "Vials", planned: pva.vials_given, actual: pva.vials_used },
            { label: "Doses / immunized", planned: pva.vaccine_doses_required, actual: pva.children_immunized },
            { label: "Revisits pending", planned: detail.revisit_summary_computed.identified, actual: detail.revisit_summary_computed.pending },
          ].map((m) => (
            <div key={m.label} className="rounded-md border border-border p-3">
              <div className="text-eyebrow uppercase text-muted-foreground">{m.label}</div>
              <div className="mt-1 tabular-nums text-foreground">
                <span className="text-h3">{m.actual}</span>
                <span className="text-small text-muted-foreground"> / {m.planned}</span>
              </div>
            </div>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}

function NumField({ label, value, disabled, onChange }: { label: string; value?: number; disabled?: boolean; onChange: (v: number) => void }) {
  return (
    <Field label={label} htmlFor={`n-${label}`}>
      <Input id={`n-${label}`} type="number" min={0} value={value ?? 0} disabled={disabled} onChange={(e) => onChange(Math.max(0, Number(e.target.value) || 0))} />
    </Field>
  );
}

// --- Place listing grid (W-MOB13-010) -------------------------------------- #
// The market column reads its options from `market_frequency`; the yes/no school
// columns keep their two inline choices, because `yes_no` is a `closed` list whose
// codes cannot change and an async read for "Yes"/"No" would only add a loading
// dependency to a grid.
const placeColumns = (sets: Record<string, OptionChoice[]>): GridColumn[] => [
  { key: "settlement", header: "Settlement", width: 180 },
  { key: "school_islamic", header: "Islamic", type: "select", width: 90, options: [{ value: "yes", label: "Yes" }, { value: "no", label: "No" }] },
  { key: "school_quranic", header: "Quranic", type: "select", width: 90, options: [{ value: "yes", label: "Yes" }, { value: "no", label: "No" }] },
  { key: "school_nursery", header: "Nursery", type: "select", width: 90, options: [{ value: "yes", label: "Yes" }, { value: "no", label: "No" }] },
  { key: "school_primary", header: "Primary", type: "select", width: 90, options: [{ value: "yes", label: "Yes" }, { value: "no", label: "No" }] },
  { key: "market_type", header: "Market", type: "select", width: 120, options: sets.market_frequency ?? [] },
  { key: "planned_visit_timing", header: "Visit timing", width: 150 },
  { key: "number_target", header: "Target", type: "number", width: 100 },
];
const BOOL_KEYS = ["school_islamic", "school_quranic", "school_nursery", "school_primary"] as const;

function PlacesEditor({ dip, editable, onSaved }: { dip: DIP; editable: boolean; onSaved: (d: DIP) => void }) {
  const marketSets = useOptionSets(["market_frequency"]).data ?? {};
  // Grid works in string rows; translate the boolean school flags to yes/no for display.
  const toRow = (p: DIPPlace): Record<string, unknown> => ({ ...p, ...Object.fromEntries(BOOL_KEYS.map((k) => [k, p[k] ? "yes" : "no"])) });
  const fromRow = (r: Record<string, unknown>): DIPPlace => ({
    settlement: String(r.settlement ?? ""),
    market_type: String(r.market_type ?? ""),
    planned_visit_timing: String(r.planned_visit_timing ?? ""),
    number_target: Number(r.number_target) || 0,
    ...Object.fromEntries(BOOL_KEYS.map((k) => [k, r[k] === "yes"])),
  });

  const [rows, setRows] = useState<Record<string, unknown>[]>((dip.places ?? []).map(toRow));
  const [saving, setSaving] = useState(false);
  useEffect(() => { setRows((dip.places ?? []).map(toRow)); }, [dip.places]);

  const save = async () => {
    setSaving(true);
    const res = await saveDipPlaces(dip.id, rows.map(fromRow));
    setSaving(false);
    if (res.status && res.data) { onSaved(res.data); toast.success("Place listing saved"); }
    else toast.error(res.message || "Save failed");
  };

  return (
    <div className="space-y-3">
      <RepeatableGrid columns={placeColumns(marketSets)} rows={rows} onChange={setRows} readOnly={!editable} emptyHint="No places listed yet." />
      {editable ? <Button size="sm" disabled={saving} onClick={save}>Save place listing</Button> : null}
    </div>
  );
}

// --- Catchment map upload -------------------------------------------------- #
function MapPanel({ dip, editable, onSaved }: { dip: DIP; editable: boolean; onSaved: (d: DIP) => void }) {
  const attach = async (mediaId: string) => {
    const res = await updateDip(dip.id, { catchment_map_media_id: mediaId });
    if (res.status && res.data) { onSaved(res.data); toast.success("Map attached"); }
    else toast.error(res.message || "Could not attach map");
  };
  return (
    <Card>
      <CardContent className="space-y-4 pt-6">
        {dip.catchment_map_url ? (
          <img src={dip.catchment_map_url} alt="Catchment area map" className="max-h-96 w-auto rounded-lg border border-border" />
        ) : (
          <p className="text-small text-muted-foreground">No catchment-area map attached.</p>
        )}
        {editable ? <FileDrop kind="image" accept="image/*" label={dip.catchment_map_url ? "Replace map" : "Upload map"} onUploaded={(m) => void attach(m.id)} /> : null}
      </CardContent>
    </Card>
  );
}
