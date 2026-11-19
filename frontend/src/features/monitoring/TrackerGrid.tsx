/**
 * MON-01 / MON-03 living-tracker grid.
 *
 * This used to be `MonitoringTab`, a tab bar plus a switch over five panels. The
 * community hub is route-driven now, so the bar lives in `CommunitySections` and
 * the router mounts each panel directly — every monitoring tool is addressable,
 * which is what a mobilizer sharing "the attendance sheet for this community"
 * always meant.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, FileCheck2, History, Images, Plus, RefreshCw, SquarePen } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { RowActionMenu } from "@/components/ui/row-action-menu";
import { activityPath } from "@/features/activities/api";
import { choicesOf, useOptionItems, useOptionLabels } from "@/features/refdata/useOptionItems";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetBody, SheetContent, SheetFooter, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { SummaryChips } from "@/components/ui/summary-chips";
import type { Envelope } from "@/lib/api/client";
import { queryKeys } from "@/lib/query-keys";

import {
  addTrackerRow,
  addTransitionRow,
  createImplementationTracker,
  createTransitionTracker,
  getImplementationTracker,
  getTrackerHistory,
  getTransitionTracker,
  patchTrackerRow,
  patchTransitionRow,
  rollupChips,
  syncImplementationRows,
  syncTransitionRows,
  type ImplementationTracker,
  type RowChange,
  type TrackerRow,
} from "./api";


type FieldType = "text" | "date" | "status";
interface EditField {
  key: string;
  label: string;
  type: FieldType;
}
interface DisplayColumn {
  header: string;
  field: string;
}
interface TrackerConfig {
  queryKey: readonly unknown[];
  get: () => Promise<Envelope<ImplementationTracker>>;
  create: () => Promise<Envelope<ImplementationTracker>>;
  patchRow: (rowId: string, rowVersion: number, changes: Record<string, unknown>) => Promise<Envelope<{ row: TrackerRow }>>;
  addRow: (values: Record<string, unknown>) => Promise<Envelope<{ row: TrackerRow }>>;
  sync?: () => Promise<Envelope<ImplementationTracker>>;
  /** Label for the sync button — each tracker names its own source plan. */
  syncLabel?: string;
  emptyTitle: string;
  emptyDescription: string;
  /** Read-only columns shown between Activity and Status in the compact grid. */
  displayColumns: DisplayColumn[];
  /** The inline-editable note cell (Comments for MON-01, Follow-up for MON-03). */
  noteField: string;
  noteHeader: string;
  /** The full row field set, edited in the row-edit drawer (FR-W-060). */
  editFields: EditField[];
}

/** Living-tracker grid shared by MON-01 (Implementation) and MON-03 (Transition).
 * Compact grid: Activity + key columns (incl. dates) with Status and one note
 * cell inline-editable; the full row (all workbook columns) edits in a per-row
 * drawer (FR-W-060 "other columns via a row edit sheet"). Saves are row-scoped
 * with the row_version; a concurrent edit surfaces the refreshed row (W-MON-001). */
export function TrackerGrid({ communityId, kind }: { communityId: string; kind: "implementation" | "transition" }) {
  const queryClient = useQueryClient();
  const [historyRow, setHistoryRow] = useState<TrackerRow | null>(null);
  const [editRow, setEditRow] = useState<TrackerRow | null>(null);
  const [addOpen, setAddOpen] = useState(false);

  const cfg: TrackerConfig =
    kind === "implementation"
      ? {
          queryKey: queryKeys.implementationTracker(communityId),
          get: () => getImplementationTracker(communityId),
          create: () => createImplementationTracker(communityId),
          patchRow: (rowId, rv, changes) => patchTrackerRow(communityId, rowId, rv, changes),
          addRow: (values) => addTrackerRow(communityId, values),
          sync: () => syncImplementationRows(communityId),
          syncLabel: "Sync from action plan",
          emptyTitle: "No implementation tracker yet",
          emptyDescription: "Create the tracker to seed activities from this community's approved Action Plan. Rows stay live and updatable through implementation.",
          displayColumns: [
            { header: "Start", field: "start_date" },
            { header: "End", field: "end_date" },
            { header: "Responsible", field: "responsible" },
          ],
          noteField: "comments",
          noteHeader: "Comments",
          editFields: [
            { key: "activity", label: "Activity", type: "text" },
            { key: "activity_description", label: "Activity description", type: "text" },
            { key: "objective", label: "Objective", type: "text" },
            { key: "start_date", label: "Start date", type: "date" },
            { key: "end_date", label: "End date", type: "date" },
            { key: "status", label: "Status", type: "status" },
            { key: "frequency_of_reporting", label: "Frequency of reporting", type: "text" },
            { key: "mov", label: "Means of verification", type: "text" },
            { key: "responsible", label: "Responsible person/team", type: "text" },
            { key: "comments", label: "Comments", type: "text" },
          ],
        }
      : {
          queryKey: ["communities", communityId, "trackers", "transition"],
          get: () => getTransitionTracker(communityId),
          create: () => createTransitionTracker(communityId),
          patchRow: (rowId, rv, changes) => patchTransitionRow(communityId, rowId, rv, changes),
          addRow: (values) => addTransitionRow(communityId, values),
          sync: () => syncTransitionRows(communityId),
          syncLabel: "Sync from roadmap",
          emptyTitle: "No transition tracker yet",
          emptyDescription: "Create the tracker to seed activities from this community's approved Transition Road Map. Sync rows as the roadmap gains activities.",
          displayColumns: [
            { header: "Activity date", field: "activity_date" },
            { header: "Responsible", field: "responsible" },
            { header: "Timeline", field: "timeline" },
          ],
          noteField: "follow_up_action",
          noteHeader: "Follow-up action",
          editFields: [
            { key: "activity", label: "Activity", type: "text" },
            { key: "activity_date", label: "Activity date", type: "date" },
            { key: "status", label: "Status", type: "status" },
            { key: "follow_up_action", label: "Follow-up action", type: "text" },
            { key: "responsible", label: "Responsible person(s)", type: "text" },
            { key: "timeline", label: "Timeline", type: "text" },
          ],
        };

  const query = useQuery({ queryKey: cfg.queryKey, queryFn: cfg.get });
  // Chip labels, including retired codes: a status no longer offered can still be held
  // by a row, and it must be named rather than shown as a slug.
  const statusLabels = useOptionLabels(["plan_activity_status"]).data?.plan_activity_status ?? {};
  const create = useMutation({
    mutationFn: cfg.create,
    onSuccess: (res) => {
      if (res.status) {
        toast.success("Tracker created");
        queryClient.invalidateQueries({ queryKey: cfg.queryKey });
      } else toast.error(res.message);
    },
  });
  const sync = useMutation({
    mutationFn: () => cfg.sync!(),
    onSuccess: (res) => {
      if (res.status) {
        toast.success(res.message);
        queryClient.invalidateQueries({ queryKey: cfg.queryKey });
      } else toast.error(res.message);
    },
  });

  if (query.isLoading) return <Spinner />;
  if (query.isError) return <ErrorState onRetry={() => query.refetch()} />;

  const env = query.data;
  if (env && !env.status && env.error_code === "NOT_FOUND") {
    return (
      <EmptyState
        icon={Activity}
        title={cfg.emptyTitle}
        description={cfg.emptyDescription}
        action={
          <Button onClick={() => create.mutate()} disabled={create.isPending}>
            {create.isPending ? "Creating…" : "Create tracker"}
          </Button>
        }
      />
    );
  }
  const tracker = env?.data;
  if (!tracker) return <ErrorState onRetry={() => query.refetch()} />;
  const rollup = tracker.status_rollup;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <SummaryChips chips={rollupChips(rollup, statusLabels)} />
        <div className="flex gap-2">
          {cfg.sync && (
            <Button size="sm" variant="outline" onClick={() => sync.mutate()} disabled={sync.isPending}>
              <RefreshCw className="mr-1.5 h-3.5 w-3.5" /> {cfg.syncLabel ?? "Sync rows"}
            </Button>
          )}
          <Button size="sm" onClick={() => setAddOpen(true)}>
            <Plus className="mr-1.5 h-4 w-4" /> Add row
          </Button>
        </div>
      </div>
      {tracker.rows.length === 0 ? (
        <EmptyState icon={Activity} title="No rows" description="No finalized source activities to seed yet." />
      ) : (
        <div className="overflow-x-auto rounded-lg border">
          <table className="w-full min-w-[880px] text-sm">
            <thead className="bg-muted/50 text-left text-xs uppercase text-muted-foreground">
              <tr>
                <th className="px-3 py-2">Activity</th>
                {cfg.displayColumns.map((c) => (
                  <th key={c.field} className="px-3 py-2 whitespace-nowrap">
                    {c.header}
                  </th>
                ))}
                <th className="px-3 py-2 w-36">Status</th>
                <th className="px-3 py-2 w-56">{cfg.noteHeader}</th>
                <th className="px-3 py-2 w-28" />
              </tr>
            </thead>
            <tbody>
              {tracker.rows.map((row) => (
                <RowEditor key={row.row_id} cfg={cfg} communityId={communityId} kind={kind} row={row} onHistory={() => setHistoryRow(row)} onEdit={() => setEditRow(row)} />
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Sheet open={addOpen} onOpenChange={setAddOpen}>
        <SheetContent className="sm:max-w-xl">
          <SheetHeader>
            <SheetTitle>Add row</SheetTitle>
          </SheetHeader>
          {addOpen && (
            <RowEditDrawer
              cfg={cfg}
              mode="create"
              onDone={() => {
                setAddOpen(false);
                queryClient.invalidateQueries({ queryKey: cfg.queryKey });
              }}
              onInvalidate={() => queryClient.invalidateQueries({ queryKey: cfg.queryKey })}
            />
          )}
        </SheetContent>
      </Sheet>

      <Sheet open={editRow !== null} onOpenChange={(open) => !open && setEditRow(null)}>
        <SheetContent className="sm:max-w-xl">
          <SheetHeader>
            <SheetTitle>Edit row</SheetTitle>
          </SheetHeader>
          {editRow && (
            <RowEditDrawer
              cfg={cfg}
              mode="edit"
              row={editRow}
              onDone={() => {
                setEditRow(null);
                queryClient.invalidateQueries({ queryKey: cfg.queryKey });
              }}
              onInvalidate={() => queryClient.invalidateQueries({ queryKey: cfg.queryKey })}
            />
          )}
        </SheetContent>
      </Sheet>

      <Sheet open={historyRow !== null} onOpenChange={(open) => !open && setHistoryRow(null)}>
        <SheetContent>
          <SheetHeader>
            <SheetTitle>Row history</SheetTitle>
          </SheetHeader>
          <SheetBody>{historyRow && <RowHistory communityId={communityId} kind={kind} row={historyRow} fields={cfg.editFields} />}</SheetBody>
        </SheetContent>
      </Sheet>
    </div>
  );
}

function RowEditor({
  cfg,
  communityId,
  kind,
  row,
  onHistory,
  onEdit,
}: {
  cfg: TrackerConfig;
  communityId: string;
  kind: "implementation" | "transition";
  row: TrackerRow;
  onHistory: () => void;
  onEdit: () => void;
}) {
  const navigate = useNavigate();
  // Evidence is anchored to the tracker row, so its own id opens the activity (phase 50).
  const source = kind === "implementation" ? "action_plan" : "transition_roadmap";
  const activityName = (row.activity as string) || "this activity";
  // `plan_activity_status` from reference data, shared with the plan grids, so a
  // status an admin adds is offered in both places (W-SYS-013).
  const statusOptions = choicesOf(useOptionItems("plan_activity_status").data);
  const queryClient = useQueryClient();
  const [status, setStatus] = useState((row.status as string) ?? "planned");
  const [note, setNote] = useState((row[cfg.noteField] as string) ?? "");
  const dirty = status !== ((row.status as string) ?? "planned") || note !== ((row[cfg.noteField] as string) ?? "");

  const save = useMutation({
    mutationFn: () => cfg.patchRow(row.row_id, row.row_version, { status, [cfg.noteField]: note }),
    onSuccess: (res) => {
      if (res.status) toast.success("Row updated");
      else toast.error(res.message); // includes the STALE_ROW_VERSION "updated by someone else" message
      queryClient.invalidateQueries({ queryKey: cfg.queryKey });
    },
  });

  return (
    <tr className="border-t">
      <td className="px-3 py-2 font-medium text-foreground">
        {(row.activity as string) || "—"}
        {(row.source_link?.tool === "mob08_action" || row.source_link?.tool === "mob18_transition") && (
          <Badge variant="outline" className="ml-2 align-middle text-[10px]">
            {row.source_link?.tool === "mob08_action" ? "Action Plan" : "Transition Road Map"}
          </Badge>
        )}
      </td>
      {cfg.displayColumns.map((c) => (
        <td key={c.field} className="px-3 py-2 whitespace-nowrap text-muted-foreground">
          {(row[c.field] as string) || "—"}
        </td>
      ))}
      <td className="px-3 py-2">
        <Select value={status} onValueChange={setStatus}>
          {/* Named per row, not just "Status": there is one of these on every line,
              and a screen-reader user moving down the tracker otherwise hears
              "combobox" with no way to tell which activity it belongs to
              (W-NFR-004 — the axe pass flagged this as a critical button-name
              violation). */}
          <SelectTrigger aria-label={`Status for ${(row.activity as string) || "this activity"}`}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {statusOptions.map((o) => (
              <SelectItem key={o.value} value={o.value}>
                {o.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </td>
      <td className="px-3 py-2">
        <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Add a note" />
      </td>
      <td className="px-3 py-2">
        <div className="flex items-center gap-1">
          <Button size="sm" variant="outline" onClick={() => save.mutate()} disabled={!dirty || save.isPending}>
            Save
          </Button>
          <Button size="sm" variant="ghost" onClick={onEdit} aria-label="Edit row">
            <SquarePen className="h-4 w-4" />
          </Button>
          <Button size="sm" variant="ghost" onClick={onHistory} aria-label="Row history">
            <History className="h-4 w-4" />
          </Button>
          <RowActionMenu
            label={`More actions for ${activityName}`}
            actions={[
              { label: "View gallery", icon: Images, onSelect: () => navigate(activityPath(communityId, source, row.row_id, "gallery")) },
              { label: "View MOVs", icon: FileCheck2, onSelect: () => navigate(activityPath(communityId, source, row.row_id, "movs")) },
            ]}
          />
        </div>
      </td>
    </tr>
  );
}

/** Full-row editor (all workbook columns) — the "row edit sheet" of FR-W-060,
 * also used to add a new row. Edit saves row-scoped with the current
 * row_version (a stale version surfaces the conflict and refreshes); create
 * appends a new row. */
function RowEditDrawer({ cfg, row, mode, onDone, onInvalidate }: { cfg: TrackerConfig; row?: TrackerRow | null; mode: "create" | "edit"; onDone: () => void; onInvalidate: () => void }) {
  // `plan_activity_status` from reference data, shared with the plan grids, so a
  // status an admin adds is offered in both places (W-SYS-013).
  const statusOptions = choicesOf(useOptionItems("plan_activity_status").data);
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(cfg.editFields.map((f) => [f.key, mode === "edit" && row ? ((row[f.key] as string) ?? "") : f.type === "status" ? "planned" : ""])),
  );

  const save = useMutation({
    mutationFn: () => (mode === "create" ? cfg.addRow(values) : cfg.patchRow(row!.row_id, row!.row_version, values)),
    onSuccess: (res) => {
      if (res.status) {
        toast.success(mode === "create" ? "Row added" : "Row updated");
        onDone();
      } else {
        toast.error(res.message); // STALE_ROW_VERSION → refresh and let the user re-open
        onInvalidate();
      }
    },
  });

  const set = (key: string, val: string) => setValues((v) => ({ ...v, [key]: val }));

  return (
    <>
      <SheetBody className="space-y-3">
        {cfg.editFields.map((f) => (
          <Field key={f.key} label={f.label} htmlFor={`edit-${f.key}`}>
            {f.type === "status" ? (
              <Select value={values[f.key] || "planned"} onValueChange={(val) => set(f.key, val)}>
                <SelectTrigger id={`edit-${f.key}`}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {statusOptions.map((o) => (
                    <SelectItem key={o.value} value={o.value}>
                      {o.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            ) : (
              <Input id={`edit-${f.key}`} type={f.type === "date" ? "date" : "text"} value={values[f.key]} onChange={(e) => set(f.key, e.target.value)} />
            )}
          </Field>
        ))}
      </SheetBody>
      <SheetFooter>
        <Button onClick={() => save.mutate()} disabled={save.isPending}>
          {save.isPending ? "Saving…" : mode === "create" ? "Add row" : "Save row"}
        </Button>
      </SheetFooter>
    </>
  );
}

function RowHistory({ communityId, kind, row, fields }: { communityId: string; kind: string; row: TrackerRow; fields: EditField[] }) {
  const query = useQuery({
    queryKey: ["monitoring", "history", kind, communityId, row.row_id],
    queryFn: async () => (await getTrackerHistory(communityId, row.row_id)).data ?? [],
  });
  // A diff over `status` stores codes, so the trail read "status: planned → ongoing".
  // Retired codes included: the whole point of a history is old values.
  const statusLabels = useOptionLabels(["plan_activity_status"]).data?.plan_activity_status ?? {};
  if (query.isLoading) return <Spinner />;
  const changes = (query.data ?? []) as RowChange[];
  if (changes.length === 0) return <p className="text-sm text-muted-foreground">No changes recorded yet.</p>;
  // The column names the row-edit sheet already uses, rather than the raw keys.
  const labelOf = (field: string) => fields.find((f) => f.key === field)?.label ?? field;
  const shown = (field: string, value: unknown) => {
    if (value === null || value === undefined || value === "") return "—";
    return field === "status" ? statusLabels[String(value)] ?? String(value) : String(value);
  };
  return (
    <ol className="space-y-3">
      {changes.map((c, i) => (
        <li key={i} className="rounded-md border p-3 text-sm">
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>
              {c.actor ?? "System"} · {c.source}
            </span>
            <span>{new Date(c.at).toLocaleString()}</span>
          </div>
          <ul className="mt-2 space-y-1">
            {Object.entries(c.diff).map(([field, change]) => (
              <li key={field}>
                <span className="font-medium text-foreground">{labelOf(field)}</span>: {shown(field, change.from)} → {shown(field, change.to)}
              </li>
            ))}
          </ul>
        </li>
      ))}
    </ol>
  );
}
