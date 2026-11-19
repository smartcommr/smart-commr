import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Input } from "@/components/ui/input";
import { RowActionMenu, type RowAction } from "@/components/ui/row-action-menu";
import { Spinner } from "@/components/ui/spinner";
import { cn } from "@/lib/utils";

import {
  createSettlement,
  createWard,
  deleteGeoNode,
  downloadGeoImportTemplate,
  importGeoFile,
  listLgas,
  listSettlements,
  listStates,
  listWards,
  setGeoActive,
  updateGeoNode,
  type GeoKind,
  type GeoNode,
  type ImportTarget,
} from "./api";
import { EditEntryDialog } from "./EditEntryDialog";
import { entryActions } from "./entryActions";
import { ImportWizard, errorText } from "./ImportWizard";

const LEVEL_NOUN: Record<GeoKind, string> = { states: "state", lgas: "LGA", wards: "ward", settlements: "settlement" };

/** A node and the level it sits at — what every row action needs. */
type Target = { kind: GeoKind; node: GeoNode };

export function GeographyTab() {
  const [stateId, setStateId] = useState<string | null>(null);
  const [lgaId, setLgaId] = useState<string | null>(null);
  const [wardId, setWardId] = useState<string | null>(null);
  const [importTarget, setImportTarget] = useState<ImportTarget | null>(null);
  const [editing, setEditing] = useState<Target | null>(null);
  const [deleting, setDeleting] = useState<Target | null>(null);
  const queryClient = useQueryClient();

  const states = useQuery({ queryKey: ["refdata", "states"], queryFn: async () => (await listStates()).data ?? [] });
  const lgas = useQuery({ queryKey: ["refdata", "lgas", stateId], queryFn: async () => (await listLgas(stateId!)).data ?? [], enabled: !!stateId });
  const wards = useQuery({ queryKey: ["refdata", "wards", lgaId], queryFn: async () => (await listWards(lgaId!)).data ?? [], enabled: !!lgaId });
  const settlements = useQuery({ queryKey: ["refdata", "settlements", wardId], queryFn: async () => (await listSettlements(wardId!)).data ?? [], enabled: !!wardId });

  // The whole refdata prefix: a geo node also appears in every cascade picker
  // (communities, DIPs, filters), and a child's change moves its parent's count.
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["refdata"] });

  /** Forget a selection the change removed, so no column lists a vanished node's children. */
  const unselect = ({ kind, node }: Target) => {
    if (kind === "states" && stateId === node.id) { setStateId(null); setLgaId(null); setWardId(null); }
    if (kind === "lgas" && lgaId === node.id) { setLgaId(null); setWardId(null); }
    if (kind === "wards" && wardId === node.id) setWardId(null);
  };

  const toggle = useMutation({
    mutationFn: ({ kind, node }: Target) => setGeoActive(kind, node.id, !node.active),
    onSuccess: (res, t) => {
      if (!res.status) return void toast.error(res.message);
      toast.success(`${t.node.name_en} ${t.node.active ? "deactivated" : "activated"}`);
      refresh();
    },
  });
  const remove = useMutation({
    mutationFn: ({ kind, node }: Target) => deleteGeoNode(kind, node.id),
    onSuccess: (res, t) => {
      setDeleting(null);
      if (!res.status) return void toast.error(res.message);
      toast.success(`${t.node.name_en} deleted`);
      unselect(t);
      refresh();
    },
  });

  const actionsFor = (kind: GeoKind) => (node: GeoNode) =>
    entryActions(node, {
      onEdit: () => setEditing({ kind, node }),
      onToggle: () => toggle.mutate({ kind, node }),
      onDelete: () => setDeleting({ kind, node }),
    });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="secondary" onClick={() => setImportTarget("ward")}>
          Import wards
        </Button>
        <Button variant="secondary" onClick={() => setImportTarget("settlement")}>
          Import settlements
        </Button>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Column title="States" query={states} actions={actionsFor("states")} activeId={stateId} onSelect={(id) => { setStateId(id); setLgaId(null); setWardId(null); }} />
        <Column title="LGAs" query={lgas} actions={actionsFor("lgas")} activeId={lgaId} onSelect={(id) => { setLgaId(id); setWardId(null); }} empty={!stateId} />
        <Column
          title="Wards"
          query={wards}
          actions={actionsFor("wards")}
          activeId={wardId}
          onSelect={setWardId}
          empty={!lgaId}
          addLabel={lgaId ? "Ward" : undefined}
          onAdd={lgaId ? (name) => createWard(lgaId, { name_en: name }) : undefined}
        />
        <Column
          title="Settlements"
          query={settlements}
          actions={actionsFor("settlements")}
          activeId={null}
          onSelect={() => undefined}
          empty={!wardId}
          addLabel={wardId ? "Settlement" : undefined}
          onAdd={wardId ? (name) => createSettlement(wardId, { name_en: name }) : undefined}
        />
      </div>

      <EditEntryDialog
        entry={editing?.node ?? null}
        title={editing ? `Edit ${LEVEL_NOUN[editing.kind]}` : ""}
        onSave={(body) => updateGeoNode(editing!.kind, editing!.node.id, body)}
        onClose={() => setEditing(null)}
        onSaved={() => {
          toast.success(`${LEVEL_NOUN[editing!.kind][0].toUpperCase()}${LEVEL_NOUN[editing!.kind].slice(1)} updated`);
          setEditing(null);
          refresh();
        }}
      />

      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(open) => !open && setDeleting(null)}
        title={deleting ? `Delete ${deleting.node.name_en}?` : ""}
        description={
          <p>
            This permanently removes the {deleting ? LEVEL_NOUN[deleting.kind] : "entry"} from the platform and from devices at their next sync. Nothing references it yet. To
            hide it while keeping it restorable, use <span className="text-foreground">Deactivate</span> instead.
          </p>
        }
        confirmLabel="Delete"
        pending={remove.isPending}
        onConfirm={() => deleting && remove.mutate(deleting)}
      />

      {importTarget ? (
        <ImportWizard
          title={`Import ${importTarget}s`}
          slug={importTarget}
          noun={`${importTarget}(s)`}
          hint={
            <>
              Start from the template: its second sheet lists every valid{" "}
              <code className="rounded bg-muted px-1">{importTarget === "ward" ? "lga_code" : "ward_code"}</code> and drives a dropdown on the first. Leave{" "}
              <code className="rounded bg-muted px-1">code</code> blank to have one generated from the name.
            </>
          }
          // Scopes the template's parent-code sheet to what's on screen.
          onDownloadTemplate={() => downloadGeoImportTemplate(importTarget, importTarget === "ward" ? stateId : lgaId)}
          onUpload={(file, commit) => importGeoFile(importTarget, file, commit)}
          onClose={() => setImportTarget(null)}
          onImported={() => (importTarget === "ward" ? wards.refetch() : settlements.refetch())}
        />
      ) : null}
    </div>
  );
}

interface ColQuery {
  isLoading: boolean;
  data?: GeoNode[];
  refetch: () => void;
}

function Column({
  title,
  query,
  actions,
  activeId,
  onSelect,
  empty,
  addLabel,
  onAdd,
}: {
  title: string;
  query: ColQuery;
  actions: (node: GeoNode) => RowAction[];
  activeId: string | null;
  onSelect: (id: string) => void;
  empty?: boolean;
  addLabel?: string;
  onAdd?: (name: string) => Promise<{ status: boolean; message: string; data?: unknown }>;
}) {
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);

  const submitAdd = async () => {
    if (!onAdd || !name.trim() || busy) return;
    setBusy(true);
    const res = await onAdd(name.trim());
    setBusy(false);
    if (res.status) {
      setName("");
      setAdding(false);
      query.refetch();
    } else {
      toast.error(errorText(res));
    }
  };

  return (
    <div className="rounded-lg border border-border bg-card">
      <div className="flex items-center justify-between border-b border-border px-3 py-2">
        <span className="text-eyebrow uppercase text-muted-foreground">{title}</span>
        {addLabel ? (
          <button type="button" className="text-caption font-medium text-interactive hover:underline" onClick={() => setAdding((v) => !v)}>
            + {addLabel}
          </button>
        ) : null}
      </div>
      {adding ? (
        <form
          className="flex gap-1 border-b border-border p-2"
          onSubmit={(e) => {
            e.preventDefault();
            void submitAdd();
          }}
        >
          <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Name…" className="h-8" autoFocus />
          <Button type="submit" size="sm" disabled={busy}>
            {busy ? <Spinner /> : "Add"}
          </Button>
        </form>
      ) : null}
      <div className="max-h-[60vh] overflow-y-auto">
        {empty ? (
          <p className="p-3 text-caption text-muted-foreground">Select from the previous column.</p>
        ) : query.isLoading ? (
          <div className="p-4 text-center text-muted-foreground">
            <Spinner />
          </div>
        ) : (query.data ?? []).length === 0 ? (
          <p className="p-3 text-caption text-muted-foreground">Nothing here yet.</p>
        ) : (
          (query.data ?? []).map((n) => (
            // A row, not one button: the ⋮ menu cannot nest inside the select button.
            <div
              key={n.id}
              className={cn(
                "flex items-center pr-1 transition-colors",
                activeId === n.id ? "bg-accent text-accent-foreground" : "text-foreground hover:bg-accent/50",
                !n.active && "text-muted-foreground",
              )}
            >
              <button type="button" onClick={() => onSelect(n.id)} className="flex min-w-0 flex-1 items-center gap-2 px-3 py-1.5 text-left text-body">
                <span className="truncate">{n.name_en}</span>
                {!n.active ? <Badge variant="outline">Inactive</Badge> : null}
              </button>
              <RowActionMenu label={`Actions for ${n.name_en}`} actions={actions(n)} />
            </div>
          ))
        )}
      </div>
    </div>
  );
}
