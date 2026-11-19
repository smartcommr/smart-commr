import { zodResolver } from "@hookform/resolvers/zod";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { CheckboxList } from "@/components/ui/checkbox-list";
import { DataTable, type Column } from "@/components/ui/data-table";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { SearchFilterBar } from "@/components/ui/search-filter-bar";
import { Spinner } from "@/components/ui/spinner";
import { queryKeys } from "@/lib/query-keys";
import { useListFilters } from "@/lib/use-list-filters";

import { listProjects } from "@/features/projects/api";

import {
  archiveUser,
  createUser,
  deactivateUser,
  listRoles,
  listUsers,
  reactivateUser,
  setUserProjects,
  unlockUser,
  updateUser,
  type CreateUserInput,
  type UserRow,
} from "./api";

export function UsersPage() {
  const queryClient = useQueryClient();
  const [showCreate, setShowCreate] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState<UserRow | null>(null);
  const [editRoles, setEditRoles] = useState<UserRow | null>(null);
  const [editProjects, setEditProjects] = useState<UserRow | null>(null);

  const { filters, set: setFilters, clear: clearFilters, active: filtering } = useListFilters(["search", "role", "status", "project"]);
  const usersQuery = useQuery({ queryKey: [...queryKeys.users, filters], queryFn: async () => (await listUsers(filters)).data ?? [], placeholderData: keepPreviousData });
  const rolesQuery = useQuery({ queryKey: queryKeys.roles, queryFn: async () => (await listRoles()).data ?? [] });
  const projectsQuery = useQuery({ queryKey: queryKeys.projects, queryFn: async () => (await listProjects()).data ?? [] });

  const invalidate = () => queryClient.invalidateQueries({ queryKey: queryKeys.users });

  const deactivate = useMutation({
    mutationFn: deactivateUser,
    onSuccess: (res) => (res.status ? (toast.success("User deactivated"), invalidate()) : toast.error(res.message)),
  });
  const unlock = useMutation({
    mutationFn: unlockUser,
    onSuccess: (res) => (res.status ? (toast.success("User unlocked"), invalidate()) : toast.error(res.message)),
  });
  // The backend has accepted `is_active: true` all along (UserService.update_user) and
  // the client helper was already written — the row simply offered no action once the
  // account went inactive, so deactivating anyone was a one-way door in the UI.
  const reactivate = useMutation({
    mutationFn: reactivateUser,
    onSuccess: (res) => (res.status ? (toast.success("User reactivated"), invalidate()) : toast.error(res.message)),
  });
  const remove = useMutation({
    mutationFn: archiveUser,
    onSuccess: (res) => {
      if (!res.status) {
        toast.error(res.message);
        return;
      }
      toast.success("User deleted");
      setConfirmDelete(null);
      invalidate();
    },
  });

  const statusOf = (u: UserRow): { label: string; tone: BadgeProps["variant"] } =>
    !u.is_active ? { label: "Inactive", tone: "outline" } : u.is_locked ? { label: "Locked", tone: "warning" } : { label: "Active", tone: "success" };

  const columns: Column<UserRow>[] = [
    { key: "email", header: "Email", render: (u) => <span className="font-medium text-foreground">{u.email}</span> },
    { key: "full_name", header: "Name", render: (u) => u.full_name || "—" },
    { key: "roles", header: "Roles", render: (u) => u.roles.map((r) => r.name).join(", ") || "—" },
    {
      key: "projects",
      header: "Projects",
      // Said on the row, not buried in a dialog: an account with no project
      // cannot sign in on a handset at all (W-SYS-025), and the person who has
      // to fix that is the one looking at this table.
      render: (u) =>
        u.projects.length > 0 ? (
          u.projects.map((p) => p.name ?? p.id).join(", ")
        ) : (
          <Badge variant="warning">No mobile access</Badge>
        ),
    },
    { key: "status", header: "Status", render: (u) => <Badge variant={statusOf(u).tone}>{statusOf(u).label}</Badge> },
    {
      key: "actions",
      header: "",
      className: "text-right",
      render: (u) => (
        <div className="flex justify-end gap-2">
          {/* Roles were settable only while inviting somebody, so every later
              change — a promotion, a supervisor covering another ward, an
              instance whose first admin was created by `createsuperuser` and
              therefore holds no role at all — needed a Django shell. The
              service has accepted `role_ids` on update since it was written
              (UserService.update_user); nothing in the UI ever sent it. */}
          <Button variant="secondary" size="sm" onClick={() => setEditRoles(u)}>
            Roles
          </Button>
          <Button variant="secondary" size="sm" onClick={() => setEditProjects(u)}>
            Projects
          </Button>
          {u.is_locked ? (
            <Button variant="secondary" size="sm" onClick={() => unlock.mutate(u.id)}>
              Unlock
            </Button>
          ) : null}
          {u.is_active ? (
            <Button variant="ghost" size="sm" className="text-destructive hover:bg-destructive/10 hover:text-destructive" onClick={() => deactivate.mutate(u.id)}>
              Deactivate
            </Button>
          ) : (
            <Button variant="secondary" size="sm" onClick={() => reactivate.mutate(u.id)} disabled={reactivate.isPending}>
              Reactivate
            </Button>
          )}
          <Button variant="ghost" size="sm" className="text-destructive hover:bg-destructive/10 hover:text-destructive" onClick={() => setConfirmDelete(u)}>
            Delete
          </Button>
        </div>
      ),
    },
  ];

  return (
    <div className="space-y-6">
      <PageHeader title="Users" description="People with access to this instance." actions={<Button onClick={() => setShowCreate(true)}>Invite user</Button>} />

      <SearchFilterBar
        values={filters}
        onChange={setFilters}
        onClear={clearFilters}
        placeholder="Search name, email or phone…"
        filters={[
          { key: "role", label: "Role", allLabel: "All roles", options: (rolesQuery.data ?? []).map((r) => ({ value: r.id, label: r.name })) },
          { key: "project", label: "Project", allLabel: "All projects", options: (projectsQuery.data ?? []).map((p) => ({ value: p.id, label: p.name })) },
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
        rows={usersQuery.data ?? []}
        loading={usersQuery.isLoading}
        error={usersQuery.isError ? "We couldn't load the user list." : null}
        onRetry={() => usersQuery.refetch()}
        empty={filtering ? "No users match these filters." : "No users yet."}
      />

      <CreateUserDialog
        open={showCreate}
        onOpenChange={setShowCreate}
        roles={rolesQuery.data ?? []}
        projects={projectsQuery.data ?? []}
        onCreated={() => {
          setShowCreate(false);
          invalidate();
        }}
      />

      <EditProjectsDialog
        user={editProjects}
        projects={projectsQuery.data ?? []}
        onClose={() => setEditProjects(null)}
        onSaved={() => {
          setEditProjects(null);
          invalidate();
        }}
      />

      <EditRolesDialog
        user={editRoles}
        roles={rolesQuery.data ?? []}
        onClose={() => setEditRoles(null)}
        onSaved={() => {
          setEditRoles(null);
          invalidate();
        }}
      />

      {/* Confirmed rather than fired from the row: removing an account is the one action
          here a misplaced click cannot walk back, and the copy has to be honest that the
          person's authored records and audit trail deliberately survive it. */}
      <Dialog open={!!confirmDelete} onOpenChange={(open) => !open && setConfirmDelete(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete {confirmDelete?.email}?</DialogTitle>
          </DialogHeader>
          <div className="space-y-2 text-body text-muted-foreground">
            <p>This removes the account from the platform. They will no longer appear in this list and can never sign in again.</p>
            <p>
              Records they created and their entries in the audit trail are kept, as the trail is append-only. If you only want to suspend access for now, use{" "}
              <span className="text-foreground">Deactivate</span> instead — that is reversible from this page.
            </p>
          </div>
          <DialogFooter>
            <Button variant="ghost" onClick={() => setConfirmDelete(null)}>
              Cancel
            </Button>
            <Button
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              onClick={() => confirmDelete && remove.mutate(confirmDelete.id)}
              disabled={remove.isPending}
            >
              {remove.isPending ? <Spinner /> : "Delete user"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

/** Change an existing user's roles (W-SYS-012).
 *
 * Sends the whole set, not a delta, because that is what `update_user` applies:
 * it deletes the user's `UserRole` rows and recreates them from `role_ids`. So
 * the checkboxes must open pre-filled with what the user already holds —
 * submitting a partial set would silently revoke the rest.
 *
 * Nothing here decides authorisation. `MANAGE_USERS` is enforced by the service
 * on every request; this dialog only renders for someone the route already let
 * in, and a request it should not have made is refused server-side. */
export function EditRolesDialog({
  user,
  roles,
  onClose,
  onSaved,
}: {
  user: UserRow | null;
  roles: { id: string; name: string }[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const [selected, setSelected] = useState<string[]>([]);
  const [pending, setPending] = useState(false);

  // Keyed on the user id so re-opening the dialog for somebody else starts from
  // *their* roles rather than the last person's.
  const key = user?.id ?? "";
  const [loadedFor, setLoadedFor] = useState("");
  if (key && key !== loadedFor) {
    setLoadedFor(key);
    setSelected(user?.roles.map((r) => r.id) ?? []);
  }

  const save = async () => {
    if (!user) return;
    setPending(true);
    const res = await updateUser(user.id, { role_ids: selected });
    setPending(false);
    if (!res.status) {
      toast.error(res.message);
      return;
    }
    toast.success(selected.length === 0 ? "Roles cleared" : "Roles updated");
    onSaved();
  };

  return (
    <Dialog open={!!user} onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Roles for {user?.email}</DialogTitle>
        </DialogHeader>
        <div className="space-y-1.5">
          <div className="max-h-56 space-y-2 overflow-y-auto rounded-md border border-border p-3">
            {roles.length === 0 ? (
              <p className="text-caption text-muted-foreground">No roles defined yet.</p>
            ) : (
              roles.map((role) => (
                <label key={role.id} className="flex items-center gap-2 text-body text-foreground">
                  <Checkbox
                    checked={selected.includes(role.id)}
                    onCheckedChange={(v) => setSelected((s) => (v ? [...s, role.id] : s.filter((r) => r !== role.id)))}
                  />
                  {role.name}
                </label>
              ))
            )}
          </div>
          {/* Said plainly, because the effect is invisible until they next sign in:
              permissions are issued with the session at login. */}
          <p className="text-caption text-muted-foreground">
            A change takes effect the next time this person signs in.
          </p>
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={save} disabled={pending}>
            {pending ? <Spinner /> : "Save roles"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Change which projects a user is assigned to (W-SYS-024).
 *
 * A near-twin of EditRolesDialog, and for the same reason: `PUT …/projects`
 * replaces the whole set, so the boxes must open pre-filled with what the
 * person already holds or saving would silently revoke the rest.
 *
 * What makes this dialog different from the roles one is the consequence of
 * emptying it. No roles means a web user who can see very little; no projects
 * means a field worker whose handset refuses to sign in at all — so the empty
 * case says so rather than leaving it to be discovered in the field. */
export function EditProjectsDialog({
  user,
  projects,
  onClose,
  onSaved,
}: {
  user: UserRow | null;
  projects: { id: string; name: string }[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const [selected, setSelected] = useState<string[]>([]);
  const [pending, setPending] = useState(false);

  const key = user?.id ?? "";
  const [loadedFor, setLoadedFor] = useState("");
  if (key && key !== loadedFor) {
    setLoadedFor(key);
    setSelected(user?.projects.map((p) => p.id) ?? []);
  }

  const save = async () => {
    if (!user) return;
    setPending(true);
    const res = await setUserProjects(user.id, selected);
    setPending(false);
    if (!res.status) {
      toast.error(res.message);
      return;
    }
    toast.success(selected.length === 0 ? "Projects cleared" : "Projects updated");
    onSaved();
  };

  return (
    <Dialog open={!!user} onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Projects for {user?.email}</DialogTitle>
        </DialogHeader>
        <div className="space-y-1.5">
          <CheckboxList
            ariaLabel="Assigned projects"
            filterable
            filterPlaceholder="Search projects…"
            emptyText="No projects created yet."
            options={projects.map((p) => ({ id: p.id, label: p.name }))}
            selected={selected}
            onChange={setSelected}
          />
          {selected.length === 0 ? (
            <p role="status" className="text-caption text-warning-foreground">
              With no project assigned, this person cannot sign in on the mobile app.
            </p>
          ) : (
            <p className="text-caption text-muted-foreground">
              The mobile app lists only these projects, and captures are stamped with the one in use.
            </p>
          )}
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={save} disabled={pending}>
            {pending ? <Spinner /> : "Save projects"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

const schema = z.object({
  email: z.string().email("Enter a valid email address."),
  password: z.string().min(8, "Use at least 8 characters."),
  first_name: z.string().optional(),
  last_name: z.string().optional(),
  role_ids: z.array(z.string()).default([]),
  // Assigned at invite time, because a field worker invited without one is a
  // half-provisioned account that fails at the handset (W-SYS-025).
  project_ids: z.array(z.string()).default([]),
});
type FormValues = z.infer<typeof schema>;

function CreateUserDialog({
  open,
  onOpenChange,
  roles,
  projects,
  onCreated,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  roles: { id: string; name: string }[];
  projects: { id: string; name: string }[];
  onCreated: () => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    control,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({ resolver: zodResolver(schema), defaultValues: { email: "", password: "", first_name: "", last_name: "", role_ids: [], project_ids: [] } });

  const create = useMutation({
    mutationFn: (values: FormValues) => createUser(values as CreateUserInput),
    onSuccess: (res) => {
      if (res.status) {
        toast.success("User invited");
        reset();
        onCreated();
      } else {
        setError(res.message);
      }
    },
  });

  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) reset(); onOpenChange(o); }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Invite user</DialogTitle>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={handleSubmit((values) => {
            setError(null);
            return create.mutateAsync(values);
          })}
          noValidate
        >
          <Field label="Email" htmlFor="c-email" error={errors.email?.message}>
            <Input id="c-email" type="email" {...register("email")} />
          </Field>
          <Field label="Temporary password" htmlFor="c-password" error={errors.password?.message}>
            <Input id="c-password" type="password" {...register("password")} />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="First name" htmlFor="c-first">
              <Input id="c-first" {...register("first_name")} />
            </Field>
            <Field label="Last name" htmlFor="c-last">
              <Input id="c-last" {...register("last_name")} />
            </Field>
          </div>
          <div className="space-y-1.5">
            <span className="text-small font-medium text-foreground">Roles</span>
            <Controller
              control={control}
              name="role_ids"
              render={({ field }) => (
                <div className="max-h-40 space-y-2 overflow-y-auto rounded-md border border-border p-3">
                  {roles.length === 0 ? (
                    <p className="text-caption text-muted-foreground">No roles defined yet.</p>
                  ) : (
                    roles.map((role) => {
                      const checked = field.value?.includes(role.id) ?? false;
                      return (
                        <label key={role.id} className="flex items-center gap-2 text-body text-foreground">
                          <Checkbox
                            checked={checked}
                            onCheckedChange={(v) =>
                              field.onChange(v ? [...(field.value ?? []), role.id] : (field.value ?? []).filter((r) => r !== role.id))
                            }
                          />
                          {role.name}
                        </label>
                      );
                    })
                  )}
                </div>
              )}
            />
          </div>

          <div className="space-y-1.5">
            <span className="text-small font-medium text-foreground">Projects</span>
            <Controller
              control={control}
              name="project_ids"
              render={({ field }) => (
                <CheckboxList
                  ariaLabel="Assigned projects"
                  filterable
                  filterPlaceholder="Search projects…"
                  emptyText="No projects created yet."
                  options={projects.map((p) => ({ id: p.id, label: p.name }))}
                  selected={field.value ?? []}
                  onChange={field.onChange}
                />
              )}
            />
            <p className="text-caption text-muted-foreground">
              Someone who will capture on the mobile app needs at least one project — without it, the app will not let them sign in.
            </p>
          </div>

          {error ? <p role="alert" className="rounded-md border border-destructive/20 bg-destructive/10 px-3 py-2 text-small text-destructive">{error}</p> : null}

          <DialogFooter>
            <Button type="button" variant="secondary" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={isSubmitting}>
              {isSubmitting ? <Spinner /> : "Invite user"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
