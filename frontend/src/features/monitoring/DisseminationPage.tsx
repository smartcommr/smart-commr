import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Megaphone, Plus, SquarePen, Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { choicesOf, useOptionItems, useOptionLabels, useOptionSets } from "@/features/refdata/useOptionItems";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetBody, SheetContent, SheetFooter, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { SummaryChips } from "@/components/ui/summary-chips";
import { queryKeys } from "@/lib/query-keys";

import {
  addDisseminationRow,
  createDisseminationChecklist,
  deleteDisseminationChecklist,
  listDisseminationChecklists,
  patchDisseminationRow,
  rollupChips,
  type DisseminationChecklist,
  type TrackerRow,
} from "./api";


type FieldType = "text" | "date" | "status" | "priority";
const EDIT_FIELDS: { key: string; label: string; type: FieldType }[] = [
  { key: "dissemination_activity", label: "Dissemination activity", type: "text" },
  { key: "priority", label: "Priority", type: "priority" },
  { key: "responsible", label: "Responsible person", type: "text" },
  { key: "timeline", label: "Timeline", type: "date" },
  { key: "target_audience", label: "Target audience", type: "text" },
  { key: "communication_method", label: "Communication method", type: "text" },
  { key: "mov", label: "Means of verification", type: "text" },
  { key: "status", label: "Status", type: "status" },
  { key: "comment", label: "Comment", type: "text" },
];

/** MON-05 Program Dissemination Checklist — web-only living checklist whose
 * display view IS the editor (W-MON-05-010): add activities, edit status and
 * comment inline, and edit every other column via the row-edit drawer. */
export function DisseminationPage() {
  const queryClient = useQueryClient();
  const query = useQuery({ queryKey: queryKeys.disseminationChecklists, queryFn: async () => (await listDisseminationChecklists()).data ?? [] });
  const create = useMutation({
    mutationFn: () => createDisseminationChecklist({ rows: [] }),
    onSuccess: (res) => {
      if (res.status) queryClient.invalidateQueries({ queryKey: queryKeys.disseminationChecklists });
      else toast.error(res.message);
    },
  });

  if (query.isLoading) return <Spinner />;
  const checklists = query.data ?? [];

  return (
    <div className="space-y-6">
      <PageHeader
        title="Program Dissemination"
        description="Living dissemination checklist — add activities, then update status and comments inline as they progress."
        actions={
          <Button size="sm" onClick={() => create.mutate()} disabled={create.isPending}>
            <Plus className="mr-1.5 h-4 w-4" /> New checklist
          </Button>
        }
      />
      {checklists.length === 0 ? (
        <EmptyState icon={Megaphone} title="No dissemination checklist" description="Create a checklist to plan and track dissemination activities." />
      ) : (
        checklists.map((c) => <ChecklistCard key={c.id} checklist={c} />)
      )}
    </div>
  );
}

function ChecklistCard({ checklist }: { checklist: DisseminationChecklist }) {
  const queryClient = useQueryClient();
  const [addOpen, setAddOpen] = useState(false);
  const [editRow, setEditRow] = useState<TrackerRow | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const rollup = checklist.status_rollup;
  const statusLabels = useOptionLabels(["plan_activity_status"]).data?.plan_activity_status ?? {};
  const invalidate = () => queryClient.invalidateQueries({ queryKey: queryKeys.disseminationChecklists });

  const remove = useMutation({
    mutationFn: () => deleteDisseminationChecklist(checklist.id),
    onSuccess: (res) => {
      if (!res.status) return toast.error(res.message);
      toast.success("Checklist deleted");
      setConfirmDelete(false);
      invalidate();
    },
  });

  return (
    <div className="space-y-3 rounded-lg border p-4">
      <div className="flex items-center justify-between">
        <SummaryChips chips={rollupChips(rollup, statusLabels)} />
        <div className="flex items-center gap-2">
          <Button size="sm" onClick={() => setAddOpen(true)}>
            <Plus className="mr-1.5 h-4 w-4" /> Add activity
          </Button>
          {/* Confirmed, unlike the single-row deletes elsewhere in the product: this
              removes the whole checklist and every activity on it at once, and there
              is no undo. */}
          <Button
            size="sm"
            variant="ghost"
            className="text-destructive hover:bg-destructive/10 hover:text-destructive"
            onClick={() => setConfirmDelete(true)}
            aria-label="Delete checklist"
          >
            <Trash2 className="h-4 w-4" />
          </Button>
        </div>
      </div>

      <Dialog open={confirmDelete} onOpenChange={setConfirmDelete}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete this checklist?</DialogTitle>
          </DialogHeader>
          <p className="text-small text-muted-foreground">
            {checklist.rows.length
              ? `Its ${checklist.rows.length} ${checklist.rows.length === 1 ? "activity goes" : "activities go"} with it. `
              : ""}
            The record of who changed what is kept on the audit trail, but the checklist itself cannot be restored.
          </p>
          <DialogFooter>
            <Button variant="secondary" onClick={() => setConfirmDelete(false)}>
              Cancel
            </Button>
            <Button variant="destructive" onClick={() => remove.mutate()} disabled={remove.isPending}>
              {remove.isPending ? <Spinner /> : "Delete checklist"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      {checklist.rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">No dissemination activities yet — add one to get started.</p>
      ) : (
        <div className="overflow-x-auto rounded-lg border">
          <table className="w-full min-w-[820px] text-sm">
            <thead className="bg-muted/50 text-left text-xs uppercase text-muted-foreground">
              <tr>
                <th className="px-3 py-2">Activity</th>
                <th className="px-3 py-2">Priority</th>
                <th className="px-3 py-2">Responsible</th>
                <th className="px-3 py-2 w-36">Status</th>
                <th className="px-3 py-2 w-56">Comment</th>
                <th className="px-3 py-2 w-20" />
              </tr>
            </thead>
            <tbody>
              {checklist.rows.map((row) => (
                <DisseminationRow key={row.row_id} checklistId={checklist.id} row={row} onEdit={() => setEditRow(row)} />
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Sheet open={addOpen} onOpenChange={setAddOpen}>
        <SheetContent className="sm:max-w-xl">
          <SheetHeader>
            <SheetTitle>Add dissemination activity</SheetTitle>
          </SheetHeader>
          {addOpen && (
            <RowForm
              checklistId={checklist.id}
              mode="create"
              onDone={() => {
                setAddOpen(false);
                invalidate();
              }}
              onInvalidate={invalidate}
            />
          )}
        </SheetContent>
      </Sheet>

      <Sheet open={editRow !== null} onOpenChange={(o) => !o && setEditRow(null)}>
        <SheetContent className="sm:max-w-xl">
          <SheetHeader>
            <SheetTitle>Edit activity</SheetTitle>
          </SheetHeader>
          {editRow && (
            <RowForm
              checklistId={checklist.id}
              mode="edit"
              row={editRow}
              onDone={() => {
                setEditRow(null);
                invalidate();
              }}
              onInvalidate={invalidate}
            />
          )}
        </SheetContent>
      </Sheet>
    </div>
  );
}

function DisseminationRow({ checklistId, row, onEdit }: { checklistId: string; row: TrackerRow; onEdit: () => void }) {
  const priorityLabels = useOptionLabels(["priority_level"]).data?.priority_level ?? {};
  // `plan_activity_status` from reference data, shared with the plan grids, so a
  // status an admin adds is offered in both places (W-SYS-013).
  const statusOptions = choicesOf(useOptionItems("plan_activity_status").data);
  const queryClient = useQueryClient();
  const [status, setStatus] = useState((row.status as string) ?? "planned");
  const [comment, setComment] = useState((row.comment as string) ?? "");
  const dirty = status !== ((row.status as string) ?? "planned") || comment !== ((row.comment as string) ?? "");

  const save = useMutation({
    mutationFn: () => patchDisseminationRow(checklistId, row.row_id, row.row_version, { status, comment }),
    onSuccess: (res) => {
      if (res.status) toast.success("Row updated");
      else toast.error(res.message);
      queryClient.invalidateQueries({ queryKey: queryKeys.disseminationChecklists });
    },
  });

  return (
    <tr className="border-t">
      <td className="px-3 py-2 font-medium text-foreground">{(row.dissemination_activity as string) || "—"}</td>
      <td className="px-3 py-2 text-muted-foreground">{row.priority ? priorityLabels[String(row.priority)] ?? String(row.priority) : "—"}</td>
      <td className="px-3 py-2 text-muted-foreground">{(row.responsible as string) || "—"}</td>
      <td className="px-3 py-2">
        <Select value={status} onValueChange={setStatus}>
          <SelectTrigger>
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
        <Input value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Add a comment" />
      </td>
      <td className="px-3 py-2">
        <div className="flex items-center gap-1">
          <Button size="sm" variant="outline" onClick={() => save.mutate()} disabled={!dirty || save.isPending}>
            Save
          </Button>
          <Button size="sm" variant="ghost" onClick={onEdit} aria-label="Edit activity">
            <SquarePen className="h-4 w-4" />
          </Button>
        </div>
      </td>
    </tr>
  );
}

function RowForm({ checklistId, row, mode, onDone, onInvalidate }: { checklistId: string; row?: TrackerRow | null; mode: "create" | "edit"; onDone: () => void; onInvalidate: () => void }) {
  const sets = useOptionSets(["plan_activity_status", "priority_level"]).data ?? {};
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(EDIT_FIELDS.map((f) => [f.key, mode === "edit" && row ? ((row[f.key] as string) ?? "") : f.type === "status" ? "planned" : ""])),
  );
  const set = (key: string, val: string) => setValues((v) => ({ ...v, [key]: val }));

  const save = useMutation({
    mutationFn: () => (mode === "create" ? addDisseminationRow(checklistId, values) : patchDisseminationRow(checklistId, row!.row_id, row!.row_version, values)),
    onSuccess: (res) => {
      if (res.status) {
        toast.success(mode === "create" ? "Activity added" : "Activity updated");
        onDone();
      } else {
        toast.error(res.message);
        onInvalidate();
      }
    },
  });

  const options = (t: FieldType) => (t === "priority" ? sets.priority_level ?? [] : sets.plan_activity_status ?? []);

  return (
    <>
      <SheetBody className="space-y-3">
        {EDIT_FIELDS.map((f) => (
          <Field key={f.key} label={f.label} htmlFor={`d-${f.key}`}>
            {f.type === "status" || f.type === "priority" ? (
              <Select value={values[f.key] || (f.type === "status" ? "planned" : "")} onValueChange={(val) => set(f.key, val)}>
                <SelectTrigger id={`d-${f.key}`}>
                  <SelectValue placeholder="Select" />
                </SelectTrigger>
                <SelectContent>
                  {options(f.type).map((o) => (
                    <SelectItem key={o.value} value={o.value}>
                      {o.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            ) : (
              <Input id={`d-${f.key}`} type={f.type === "date" ? "date" : "text"} value={values[f.key]} onChange={(e) => set(f.key, e.target.value)} />
            )}
          </Field>
        ))}
      </SheetBody>
      <SheetFooter>
        <Button onClick={() => save.mutate()} disabled={!values.dissemination_activity || save.isPending}>
          {save.isPending ? "Saving…" : mode === "create" ? "Add activity" : "Save activity"}
        </Button>
      </SheetFooter>
    </>
  );
}
