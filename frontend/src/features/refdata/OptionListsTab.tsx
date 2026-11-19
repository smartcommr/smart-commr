import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { GripVertical, Pencil, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { RowActionMenu, type RowAction } from "@/components/ui/row-action-menu";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { queryKeys } from "@/lib/query-keys";

import {
  addOptionItem,
  createOptionList,
  deleteOptionList,
  listOptionLists,
  reorderOptionItems,
  setOptionItemActive,
  updateOptionItem,
  updateOptionList,
  type OptionItem,
  type OptionList,
} from "./api";

export function OptionListsTab() {
  const queryClient = useQueryClient();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [showCreate, setShowCreate] = useState(false);
  const [editing, setEditing] = useState<OptionList | null>(null);
  const [deleting, setDeleting] = useState<OptionList | null>(null);

  const listsQuery = useQuery({ queryKey: queryKeys.optionLists, queryFn: async () => (await listOptionLists()).data ?? [] });
  const lists = listsQuery.data ?? [];
  const selected = lists.find((l) => l.id === selectedId) ?? lists[0] ?? null;

  const invalidate = () => queryClient.invalidateQueries({ queryKey: queryKeys.optionLists });

  const remove = useMutation({
    mutationFn: (l: OptionList) => deleteOptionList(l.id),
    onSuccess: (res, l) => {
      setDeleting(null);
      if (!res.status) return void toast.error(res.message);
      toast.success(`${l.name} deleted`);
      if (selectedId === l.id) setSelectedId(null);
      invalidate();
    },
  });

  // Vocabulary-level actions. A system list is part of the platform (scoring,
  // quadrants, GESI counts read its codes), so it can be renamed but never deleted;
  // the server also refuses a list a published form binds, and says so.
  const listActions = (l: OptionList): RowAction[] => [
    { label: "Edit vocabulary", icon: Pencil, onSelect: () => setEditing(l) },
    ...(l.is_system ? [] : [{ label: "Delete vocabulary", icon: Trash2, onSelect: () => setDeleting(l) }]),
  ];

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-[260px_1fr]">
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <h3 className="text-eyebrow uppercase text-muted-foreground">Vocabularies</h3>
          <Button variant="ghost" size="sm" onClick={() => setShowCreate(true)}>
            + New
          </Button>
        </div>
        <div className="max-h-[70vh] overflow-y-auto rounded-lg border border-border bg-card">
          {listsQuery.isLoading ? (
            <div className="p-4 text-center text-muted-foreground">
              <Spinner />
            </div>
          ) : (
            lists.map((l) => (
              <button
                key={l.id}
                type="button"
                onClick={() => setSelectedId(l.id)}
                className={cn(
                  "flex w-full items-center justify-between px-3 py-2 text-left text-body transition-colors",
                  selected?.id === l.id ? "bg-accent text-accent-foreground" : "text-foreground hover:bg-accent/50",
                )}
              >
                <span className="truncate">{l.name}</span>
                <span className="ml-2 shrink-0 text-caption tabular-nums text-muted-foreground">{l.item_count}</span>
              </button>
            ))
          )}
        </div>
      </div>

      {/* Keyed on the vocabulary: picking another one is a different table, not the
          same table with new props, so its per-row local state starts clean. */}
      {selected ? <ItemTable key={selected.id} list={selected} onChanged={invalidate} actions={listActions(selected)} /> : <p className="text-body text-muted-foreground">Select a vocabulary.</p>}

      <EditListDialog
        list={editing}
        onClose={() => setEditing(null)}
        onSaved={() => {
          toast.success("Vocabulary updated");
          setEditing(null);
          invalidate();
        }}
      />

      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(open) => !open && setDeleting(null)}
        title={deleting ? `Delete ${deleting.name}?` : ""}
        description={
          <p>
            This permanently removes the vocabulary and its {deleting?.item_count ?? 0} item{deleting?.item_count === 1 ? "" : "s"}. It is refused while a published form
            uses the list or a record holds one of its codes — retire the items instead.
          </p>
        }
        confirmLabel="Delete vocabulary"
        pending={remove.isPending}
        onConfirm={() => deleting && remove.mutate(deleting)}
      />

      {showCreate ? (
        <CreateListModal
          onClose={() => setShowCreate(false)}
          onCreated={(id) => {
            setShowCreate(false);
            setSelectedId(id);
            invalidate();
          }}
        />
      ) : null}
    </div>
  );
}

function ItemTable({ list, onChanged, actions }: { list: OptionList; onChanged: () => void; actions: RowAction[] }) {
  const [dragId, setDragId] = useState<string | null>(null);
  /**
   * The drop preview: the reordered rows, plus the server array they were derived
   * from. Holding the base is what lets the override expire on its own — the moment
   * a refetch (or a switch to another vocabulary) hands us a different array, the
   * server is the truth again.
   *
   * Without that expiry the snapshot outlived the drop and froze the table for good:
   * one reorder and every later add 201'd and never appeared — the Add button read
   * as dead — while selecting another vocabulary kept listing this one's items.
   */
  const [preview, setPreview] = useState<{ base: OptionItem[]; rows: OptionItem[] } | null>(null);
  const rows = preview?.base === list.items ? preview.rows : list.items;

  const add = useMutation({
    mutationFn: (body: { label_en: string; label_ha?: string }) => addOptionItem(list.id, body),
    onSuccess: (res) => (res.status ? onChanged() : toast.error(res.message)),
  });
  const rename = useMutation({
    mutationFn: (v: { id: string } & ({ label_en: string } | { label_ha: string })) => updateOptionItem(v.id, v),
    onSuccess: (res) => (res.status ? onChanged() : toast.error(res.message)),
  });
  const toggle = useMutation({
    mutationFn: (v: { id: string; active: boolean }) => setOptionItemActive(v.id, v.active),
    onSuccess: (res) => (res.status ? onChanged() : toast.error(res.message)),
  });
  const persistOrder = useMutation({
    mutationFn: (ids: string[]) => reorderOptionItems(list.id, ids),
    onSuccess: (res) => (res.status ? onChanged() : toast.error(res.message)),
  });

  const onDrop = (targetId: string) => {
    if (!dragId || dragId === targetId) return;
    const current = [...rows];
    const from = current.findIndex((r) => r.id === dragId);
    const to = current.findIndex((r) => r.id === targetId);
    // A refetch mid-drag can retire either row; splicing at -1 would move the wrong one.
    if (from < 0 || to < 0) {
      setDragId(null);
      return;
    }
    const [moved] = current.splice(from, 1);
    current.splice(to, 0, moved);
    setPreview({ base: list.items, rows: current });
    setDragId(null);
    persistOrder.mutate(current.map((r) => r.id));
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex items-center gap-1">
            <h3 className="text-h3 text-foreground">{list.name}</h3>
            <RowActionMenu label={`Actions for ${list.name}`} actions={actions} />
          </div>
          {list.description ? <p className="max-w-prose text-caption text-muted-foreground">{list.description}</p> : null}
          <p className="flex items-center gap-2 text-caption text-muted-foreground">
            code: <code className="rounded bg-muted px-1">{list.code}</code>
            {list.is_system ? <Badge variant="outline">system</Badge> : null}
            {list.closed ? <Badge variant="outline">fixed vocabulary</Badge> : null}
            {list.allows_other_text ? <span>allows “Other”</span> : null}
          </p>
          {list.closed ? (
            /* Say why, rather than leaving a disabled control to be puzzled over.
               Server logic compares against these exact codes — a quadrant is derived
               from influence×interest, a sanitation status carries a deficit weight,
               GESI counts bucket on male/female — so an eleventh option would not
               raise, it would be silently misfiled. Relabelling is safe and allowed. */
            <p className="max-w-prose text-caption text-muted-foreground">
              Labels and order are editable. Items cannot be added or retired: this list’s codes are
              built into how scores, quadrants and counts are calculated.
            </p>
          ) : null}
        </div>
        {/* `label_ha` only when it was typed: the payload should say what the admin
            entered, and a blank one would read as "clear the Hausa label". */}
        {!list.closed ? <AddItemInline onAdd={(label, labelHa) => add.mutate(labelHa ? { label_en: label, label_ha: labelHa } : { label_en: label })} /> : null}
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card shadow-xs">
        <table className="w-full text-body">
          <thead className="border-b border-border bg-muted/40 text-left">
            <tr>
              <th className="w-8 px-2 py-2" />
              <th className="px-3 py-2 text-eyebrow uppercase text-muted-foreground">Label (EN)</th>
              <th className="px-3 py-2 text-eyebrow uppercase text-muted-foreground">Label (HA)</th>
              <th className="px-3 py-2 text-eyebrow uppercase text-muted-foreground">Code</th>
              <th className="px-3 py-2 text-eyebrow uppercase text-muted-foreground">Refs</th>
              <th className="px-3 py-2 text-eyebrow uppercase text-muted-foreground">Status</th>
              <th className="px-3 py-2" />
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {rows.map((item) => (
              <tr
                key={item.id}
                draggable
                onDragStart={() => setDragId(item.id)}
                onDragOver={(e) => e.preventDefault()}
                onDrop={() => onDrop(item.id)}
                className={cn("group", dragId === item.id && "opacity-50")}
              >
                <td className="cursor-grab px-2 py-2 text-center text-muted-foreground/40 group-hover:text-muted-foreground">
                  <GripVertical className="mx-auto h-4 w-4" />
                </td>
                <td className="px-3 py-2">
                  <InlineEdit value={item.label_en} onSave={(v) => rename.mutate({ id: item.id, label_en: v })} />
                </td>
                <td className="px-3 py-2 text-muted-foreground">
                  <InlineEdit value={item.label_ha} placeholder="Add Hausa…" onSave={(v) => rename.mutate({ id: item.id, label_ha: v })} />
                </td>
                <td className="px-3 py-2 text-muted-foreground">
                  <code>{item.code}</code>
                </td>
                <td className="px-3 py-2 tabular-nums text-muted-foreground">{item.referenced_count}</td>
                <td className="px-3 py-2">
                  <Badge variant={item.active ? "success" : "outline"}>{item.active ? "Active" : "Inactive"}</Badge>
                </td>
                <td className="px-3 py-2 text-right">
                  <div className="flex justify-end gap-2 opacity-0 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100">
                    {/* "Retire", not "Delete": the server deactivates rather than
                        removing the row, because a removed one is invisible to every
                        handset — the reference stream reports a device current when
                        its high-water mark goes backwards. A label saying Delete
                        would be describing something that no longer happens.

                        Nothing is offered on a fixed vocabulary: server logic
                        compares against its exact codes (QuadrantService, the scoring
                        weights, the GESI buckets), so adding or retiring one is
                        refused — but relabelling is not, and that is the useful edit. */}
                    {!item.is_system && !list.closed ? (
                      <Button variant="ghost" size="sm" onClick={() => toggle.mutate({ id: item.id, active: !item.active })}>
                        {item.active ? "Retire" : "Restore"}
                      </Button>
                    ) : null}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/**
 * Both languages, because the handset is bilingual and only this screen can translate.
 *
 * The API and the model have carried `label_ha` from the start and this form never
 * offered it, so every option anyone added was English-only on a Hausa handset — and
 * an option list is now the validation truth for a coded field (W-SYS-013), which means
 * admin-added options reach field workers rather than staying an admin convenience.
 * Optional: an untranslated option is better than a blocked one, and the renderers
 * already fall back to the English label.
 */
function AddItemInline({ onAdd }: { onAdd: (label: string, labelHa: string) => void }) {
  const [label, setLabel] = useState("");
  const [labelHa, setLabelHa] = useState("");
  return (
    <form
      className="flex flex-wrap gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        if (label.trim()) {
          onAdd(label.trim(), labelHa.trim());
          setLabel("");
          setLabelHa("");
        }
      }}
    >
      <Input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="New option label…" className="w-56" />
      <Input value={labelHa} onChange={(e) => setLabelHa(e.target.value)} placeholder="Hausa label (optional)" className="w-56" />
      <Button type="submit">Add</Button>
    </form>
  );
}

function InlineEdit({ value, onSave, placeholder }: { value: string; onSave: (v: string) => void; placeholder?: string }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value);
  if (!editing) {
    return (
      // An empty value still needs a target to click, or a missing translation is
      // unaddable — the placeholder is that target.
      <button type="button" className="text-left text-foreground hover:underline" onClick={() => { setDraft(value); setEditing(true); }}>
        {value || <span className="italic text-muted-foreground/70">{placeholder ?? "—"}</span>}
      </button>
    );
  }
  return (
    <form
      className="flex gap-1"
      onSubmit={(e) => {
        e.preventDefault();
        setEditing(false);
        if (draft.trim() && draft !== value) onSave(draft.trim());
      }}
    >
      <Input value={draft} onChange={(e) => setDraft(e.target.value)} autoFocus onBlur={() => setEditing(false)} className="h-8" />
    </form>
  );
}

function CreateListModal({ onClose, onCreated }: { onClose: () => void; onCreated: (id: string) => void }) {
  const [form, setForm] = useState({ code: "", name: "", allows_other_text: false });
  const [error, setError] = useState<string | null>(null);
  const create = useMutation({
    mutationFn: () => createOptionList(form),
    onSuccess: (res) => (res.status && res.data ? onCreated(res.data.id) : setError(res.message)),
  });
  return (
    <Modal title="New vocabulary" onClose={onClose}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          setError(null);
          create.mutate();
        }}
      >
        <Field label="Code (immutable)" htmlFor="ol-code">
          <Input id="ol-code" required value={form.code} onChange={(e) => setForm((f) => ({ ...f, code: e.target.value }))} placeholder="e.g. water_sources" />
        </Field>
        <Field label="Name" htmlFor="ol-name">
          <Input id="ol-name" required value={form.name} onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))} />
        </Field>
        <label className="flex items-center gap-2 text-body text-foreground">
          <Checkbox checked={form.allows_other_text} onCheckedChange={(v) => setForm((f) => ({ ...f, allows_other_text: v === true }))} />
          Allow a free-text “Other” companion
        </label>
        {error ? <p role="alert" className="rounded-md border border-destructive/20 bg-destructive/10 px-3 py-2 text-small text-destructive">{error}</p> : null}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={create.isPending}>
            {create.isPending ? <Spinner /> : "Create vocabulary"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

/** Rename / describe a vocabulary. Its code is the key forms bind to, so it stays. */
function EditListDialog({ list, onClose, onSaved }: { list: OptionList | null; onClose: () => void; onSaved: () => void }) {
  const [form, setForm] = useState({ name: "", description: "", allows_other_text: false });
  const [error, setError] = useState<string | null>(null);
  const listId = list?.id ?? null;
  useEffect(() => {
    if (!list) return;
    setError(null);
    setForm({ name: list.name, description: list.description ?? "", allows_other_text: list.allows_other_text });
    // Keyed on the id: a refetch must not reset what the admin has typed.
  }, [listId]); // eslint-disable-line react-hooks/exhaustive-deps
  const save = useMutation({
    mutationFn: () => updateOptionList(listId as string, { ...form, name: form.name.trim() }),
    onSuccess: (res) => (res.status ? onSaved() : setError(res.message)),
  });
  return (
    <Dialog open={!!list} onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Edit vocabulary</DialogTitle>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            setError(null);
            if (!form.name.trim()) return setError("Enter a name.");
            save.mutate();
          }}
        >
          <Field label="Code" htmlFor="el-code" hint="Forms bind to the code, so it cannot change.">
            <Input id="el-code" value={list?.code ?? ""} readOnly disabled />
          </Field>
          <Field label="Name" htmlFor="el-name">
            <Input id="el-name" value={form.name} onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))} />
          </Field>
          <Field label="Description" htmlFor="el-description">
            <Textarea id="el-description" rows={3} value={form.description} onChange={(e) => setForm((f) => ({ ...f, description: e.target.value }))} />
          </Field>
          <label className="flex items-center gap-2 text-body text-foreground">
            <Checkbox checked={form.allows_other_text} onCheckedChange={(v) => setForm((f) => ({ ...f, allows_other_text: v === true }))} />
            Allow a free-text “Other” companion
          </label>
          {error ? <p role="alert" className="rounded-md border border-destructive/20 bg-destructive/10 px-3 py-2 text-small text-destructive">{error}</p> : null}
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={save.isPending}>
              {save.isPending ? <Spinner /> : "Save changes"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
