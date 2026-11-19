import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";

import { GeoScopeSelect, type GeoScope } from "@/components/geo-scope-select";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { DataTable, type Column } from "@/components/ui/data-table";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { RowActionMenu } from "@/components/ui/row-action-menu";
import { Spinner } from "@/components/ui/spinner";
import { Tabs } from "@/components/ui/tabs";
import { SearchFilterBar } from "@/components/ui/search-filter-bar";
import { queryKeys } from "@/lib/query-keys";

import {
  createRegistryEntry,
  deleteRegistryEntry,
  downloadRegistryImportTemplate,
  importRegistryFile,
  listRegistry,
  setRegistryActive,
  updateRegistryEntry,
  type RegistryEntry,
  type RegistryKind,
} from "./api";
import { EditEntryDialog } from "./EditEntryDialog";
import { entryActions } from "./entryActions";
import { ImportWizard } from "./ImportWizard";

const REGISTRIES: { key: RegistryKind; label: string; hasAcronym?: boolean; hasType?: boolean }[] = [
  { key: "regulatory-authorities", label: "Regulatory Authorities", hasAcronym: true },
  { key: "organizations", label: "Organizations", hasAcronym: true },
  { key: "health-facilities", label: "Health Facilities", hasType: true },
];

export function RegistriesTab() {
  const [kind, setKind] = useState<RegistryKind>("regulatory-authorities");
  const meta = REGISTRIES.find((r) => r.key === kind)!;
  return (
    <div className="space-y-4">
      <Tabs tabs={REGISTRIES.map((r) => ({ key: r.key, label: r.label }))} active={kind} onChange={(k) => setKind(k as RegistryKind)} />
      <RegistryTable kind={kind} label={meta.label} hasAcronym={meta.hasAcronym} hasType={meta.hasType} />
    </div>
  );
}

function RegistryTable({ kind, label, hasAcronym, hasType }: { kind: RegistryKind; label: string; hasAcronym?: boolean; hasType?: boolean }) {
  const queryClient = useQueryClient();
  const [showCreate, setShowCreate] = useState(false);
  const [showImport, setShowImport] = useState(false);
  const [editing, setEditing] = useState<RegistryEntry | null>(null);
  const [deleting, setDeleting] = useState<RegistryEntry | null>(null);
  const hasLga = kind === "health-facilities";
  // Local: the tab holds one table per registry, and each keeps its own search.
  const [filters, setFilters] = useState<Record<string, string>>({});
  const query = useQuery({ queryKey: [...queryKeys.registry(kind), filters], queryFn: async () => (await listRegistry(kind, filters)).data ?? [], placeholderData: keepPreviousData });
  const invalidate = () => queryClient.invalidateQueries({ queryKey: queryKeys.registry(kind) });

  const toggle = useMutation({
    mutationFn: (e: RegistryEntry) => setRegistryActive(kind, e.id, !e.active),
    onSuccess: (res, e) => {
      if (!res.status) return void toast.error(res.message);
      toast.success(`${e.name_en} ${e.active ? "deactivated" : "activated"}`);
      invalidate();
    },
  });
  const remove = useMutation({
    mutationFn: (e: RegistryEntry) => deleteRegistryEntry(kind, e.id),
    onSuccess: (res, e) => {
      setDeleting(null);
      if (!res.status) return void toast.error(res.message);
      toast.success(`${e.name_en} deleted`);
      invalidate();
    },
  });

  const columns: Column<RegistryEntry>[] = [
    { key: "name_en", header: "Name", render: (e) => <span className="font-medium text-foreground">{e.name_en}</span> },
    ...(hasAcronym ? [{ key: "acronym", header: "Acronym", render: (e: RegistryEntry) => e.acronym || "—" }] : []),
    ...(hasType ? [{ key: "facility_type", header: "Type", render: (e: RegistryEntry) => e.facility_type || "—" }] : []),
    ...(hasLga ? [{ key: "lga_name", header: "LGA", render: (e: RegistryEntry) => e.lga_name || "—" }] : []),
    { key: "status", header: "Status", render: (e) => <Badge variant={e.active ? "success" : "outline"}>{e.active ? "Active" : "Inactive"}</Badge> },
    {
      key: "actions",
      header: "",
      className: "text-right",
      render: (e) => (
        <RowActionMenu
          label={`Actions for ${e.name_en}`}
          actions={entryActions(e, { onEdit: () => setEditing(e), onToggle: () => toggle.mutate(e), onDelete: () => setDeleting(e) })}
        />
      ),
    },
  ];

  return (
    <div className="space-y-3">
      <div className="flex justify-end gap-2">
        <Button variant="secondary" onClick={() => setShowImport(true)}>
          Import
        </Button>
        <Button onClick={() => setShowCreate(true)}>Add entry</Button>
      </div>
      <SearchFilterBar
        values={filters}
        onChange={(patch) =>
          setFilters((prev) => {
            const next = { ...prev };
            for (const [k, v] of Object.entries(patch)) {
              if (v) next[k] = v;
              else delete next[k];
            }
            return next;
          })
        }
        onClear={() => setFilters({})}
        placeholder={`Search ${label.toLowerCase()}…`}
        filters={[
          {
            key: "status",
            label: "Status",
            allLabel: "Any status",
            options: [
              { value: "active", label: "Active" },
              { value: "inactive", label: "Inactive" },
            ],
          },
        ]}
      />
      <DataTable
        columns={columns}
        rows={query.data ?? []}
        loading={query.isLoading}
        error={query.isError ? "This registry didn't load." : null}
        onRetry={() => query.refetch()}
        empty="No entries yet."
      />

      {showCreate ? (
        <CreateEntryModal
          kind={kind}
          hasAcronym={hasAcronym}
          hasType={hasType}
          hasLga={hasLga}
          onClose={() => setShowCreate(false)}
          onCreated={() => {
            setShowCreate(false);
            invalidate();
          }}
        />
      ) : null}

      <EditEntryDialog
        entry={editing}
        title="Edit entry"
        hasAcronym={hasAcronym}
        hasType={hasType}
        hasLga={hasLga}
        onSave={(body) => updateRegistryEntry(kind, editing!.id, { ...body })}
        onClose={() => setEditing(null)}
        onSaved={() => {
          toast.success("Entry updated");
          setEditing(null);
          invalidate();
        }}
      />

      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(open) => !open && setDeleting(null)}
        title={deleting ? `Delete ${deleting.name_en}?` : ""}
        description={
          <p>
            This permanently removes the entry from the registry and from devices at their next sync. To hide it while keeping it restorable, use{" "}
            <span className="text-foreground">Deactivate</span> instead.
          </p>
        }
        confirmLabel="Delete"
        pending={remove.isPending}
        onConfirm={() => deleting && remove.mutate(deleting)}
      />

      {showImport ? (
        <ImportWizard
          title={`Import ${label}`}
          slug={kind}
          noun="entries"
          hint={
            <>
              Columns: <code className="rounded bg-muted px-1">name_en</code>
              {hasAcronym ? (
                <>
                  , <code className="rounded bg-muted px-1">acronym</code>
                </>
              ) : null}
              {hasType ? (
                <>
                  , <code className="rounded bg-muted px-1">facility_type</code>, and an optional{" "}
                  <code className="rounded bg-muted px-1">lga_code</code> the template's second sheet lists as a dropdown
                </>
              ) : null}
              . Leave <code className="rounded bg-muted px-1">code</code> blank to have one generated from the name.
            </>
          }
          onDownloadTemplate={() => downloadRegistryImportTemplate(kind)}
          onUpload={(file, commit) => importRegistryFile(kind, file, commit)}
          onClose={() => setShowImport(false)}
          onImported={invalidate}
        />
      ) : null}
    </div>
  );
}

function CreateEntryModal({
  kind,
  hasAcronym,
  hasType,
  hasLga,
  onClose,
  onCreated,
}: {
  kind: RegistryKind;
  hasAcronym?: boolean;
  hasType?: boolean;
  hasLga?: boolean;
  onClose: () => void;
  onCreated: () => void;
}) {
  const [form, setForm] = useState<Record<string, string>>({ name_en: "", code: "", acronym: "", facility_type: "" });
  const [geo, setGeo] = useState<GeoScope>({});
  const [error, setError] = useState<string | null>(null);
  const create = useMutation({
    mutationFn: () => createRegistryEntry(kind, hasLga && geo.lga ? { ...form, lga_id: geo.lga } : form),
    onSuccess: (res) => (res.status ? onCreated() : setError(res.message)),
  });
  return (
    <Modal title="Add entry" onClose={onClose}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          setError(null);
          create.mutate();
        }}
      >
        <Field label="Name" htmlFor="re-name">
          <Input id="re-name" required value={form.name_en} onChange={(e) => setForm((f) => ({ ...f, name_en: e.target.value }))} />
        </Field>
        <Field label="Code" htmlFor="re-code">
          <Input id="re-code" value={form.code} onChange={(e) => setForm((f) => ({ ...f, code: e.target.value }))} />
        </Field>
        {hasAcronym ? (
          <Field label="Acronym" htmlFor="re-acronym">
            <Input id="re-acronym" value={form.acronym} onChange={(e) => setForm((f) => ({ ...f, acronym: e.target.value }))} />
          </Field>
        ) : null}
        {hasType ? (
          <Field label="Facility type" htmlFor="re-type">
            <Input id="re-type" value={form.facility_type} onChange={(e) => setForm((f) => ({ ...f, facility_type: e.target.value }))} />
          </Field>
        ) : null}
        {hasLga ? (
          <div className="grid gap-4 sm:grid-cols-2">
            <GeoScopeSelect value={geo} onChange={setGeo} includeWard={false} idPrefix="re-geo" allLabels={{ state: "No state", lga: "No LGA" }} />
          </div>
        ) : null}
        {error ? <p role="alert" className="rounded-md border border-destructive/20 bg-destructive/10 px-3 py-2 text-small text-destructive">{error}</p> : null}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={create.isPending}>
            {create.isPending ? <Spinner /> : "Add entry"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
