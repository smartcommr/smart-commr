import { zodResolver } from "@hookform/resolvers/zod";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { DataTable, type Column } from "@/components/ui/data-table";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { Spinner } from "@/components/ui/spinner";
import { SearchFilterBar } from "@/components/ui/search-filter-bar";
import { queryKeys } from "@/lib/query-keys";
import { useListFilters } from "@/lib/use-list-filters";

import { createRole, deleteRole, listPermissions, listRoles, updateRole, type PermissionEntry, type RoleRow } from "./api";

export function RolesPage() {
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState<RoleRow | "new" | null>(null);

  const { filters, set: setFilters, clear: clearFilters, active: filtering } = useListFilters(["search"]);
  const rolesQuery = useQuery({ queryKey: [...queryKeys.roles, filters], queryFn: async () => (await listRoles(filters)).data ?? [], placeholderData: keepPreviousData });
  const permsQuery = useQuery({ queryKey: queryKeys.permissions, queryFn: async () => (await listPermissions()).data ?? [] });

  const invalidate = () => queryClient.invalidateQueries({ queryKey: queryKeys.roles });

  const remove = useMutation({
    mutationFn: (id: string) => deleteRole(id),
    onSuccess: (res) => (res.status ? (toast.success("Role deleted"), invalidate()) : toast.error(res.message)),
  });

  const columns: Column<RoleRow>[] = [
    {
      key: "name",
      header: "Name",
      render: (r) => (
        <span className="flex items-center gap-2">
          <span className="font-medium text-foreground">{r.name}</span>
          {r.is_system ? <Badge variant="outline">system</Badge> : null}
        </span>
      ),
    },
    { key: "permissions", header: "Permissions", render: (r) => <span className="tabular-nums">{r.permissions.length}</span> },
    { key: "user_count", header: "Users", render: (r) => <span className="tabular-nums">{r.user_count}</span> },
    {
      key: "actions",
      header: "",
      className: "text-right",
      render: (r) => (
        <div className="flex justify-end gap-2">
          <Button variant="secondary" size="sm" onClick={() => setEditing(r)}>
            Edit
          </Button>
          {!r.is_system ? (
            <Button variant="ghost" size="sm" className="text-destructive hover:bg-destructive/10 hover:text-destructive" onClick={() => remove.mutate(r.id)}>
              Delete
            </Button>
          ) : null}
        </div>
      ),
    },
  ];

  return (
    <div className="space-y-6">
      <PageHeader title="Roles" description="Permission bundles assigned to users." actions={<Button onClick={() => setEditing("new")}>Create role</Button>} />

      <SearchFilterBar values={filters} onChange={setFilters} onClear={clearFilters} placeholder="Search roles…" />

      <DataTable
        columns={columns}
        rows={rolesQuery.data ?? []}
        loading={rolesQuery.isLoading}
        error={rolesQuery.isError ? "We couldn't load roles." : null}
        onRetry={() => rolesQuery.refetch()}
        empty={filtering ? "No roles match this search." : "No roles yet."}
      />

      {editing ? (
        <RoleEditorDialog
          role={editing === "new" ? null : editing}
          permissions={permsQuery.data ?? []}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            invalidate();
          }}
        />
      ) : null}
    </div>
  );
}

const schema = z.object({
  name: z.string().min(1, "Give the role a name."),
  description: z.string().optional(),
  permissions: z.array(z.string()).default([]),
});
type FormValues = z.infer<typeof schema>;

function RoleEditorDialog({ role, permissions, onClose, onSaved }: { role: RoleRow | null; permissions: PermissionEntry[]; onClose: () => void; onSaved: () => void }) {
  const [error, setError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    control,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: { name: role?.name ?? "", description: role?.description ?? "", permissions: role?.permissions ?? [] },
  });

  const save = useMutation({
    mutationFn: (values: FormValues) => (role ? updateRole(role.id, values) : createRole(values)),
    onSuccess: (res) => {
      if (res.status) {
        toast.success(role ? "Role updated" : "Role created");
        onSaved();
      } else {
        setError(res.message);
      }
    },
  });

  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{role ? `Edit ${role.name}` : "Create role"}</DialogTitle>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={handleSubmit((values) => {
            setError(null);
            return save.mutateAsync(values);
          })}
          noValidate
        >
          <Field label="Name" htmlFor="r-name" error={errors.name?.message}>
            <Input id="r-name" disabled={role?.is_system} {...register("name")} />
          </Field>
          <Field label="Description" htmlFor="r-desc">
            <Input id="r-desc" {...register("description")} />
          </Field>
          <div className="space-y-1.5">
            <span className="text-small font-medium text-foreground">Permissions</span>
            <Controller
              control={control}
              name="permissions"
              render={({ field }) => (
                <div className="grid max-h-56 grid-cols-1 gap-2 overflow-y-auto rounded-md border border-border p-3 sm:grid-cols-2">
                  {permissions.map((perm) => {
                    const checked = field.value?.includes(perm.code) ?? false;
                    return (
                      <label key={perm.code} className="flex items-center gap-2 text-body text-foreground">
                        <Checkbox
                          checked={checked}
                          onCheckedChange={(v) => field.onChange(v ? [...(field.value ?? []), perm.code] : (field.value ?? []).filter((c) => c !== perm.code))}
                        />
                        {perm.label}
                      </label>
                    );
                  })}
                </div>
              )}
            />
          </div>

          {error ? <p role="alert" className="rounded-md border border-destructive/20 bg-destructive/10 px-3 py-2 text-small text-destructive">{error}</p> : null}

          <DialogFooter>
            <Button type="button" variant="secondary" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={isSubmitting}>
              {isSubmitting ? <Spinner /> : "Save changes"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
