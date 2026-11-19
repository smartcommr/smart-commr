import { zodResolver } from "@hookform/resolvers/zod";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FolderKanban } from "lucide-react";
import { useEffect, useState } from "react";
import { Controller, useForm, type Control } from "react-hook-form";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { z } from "zod";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CheckboxList } from "@/components/ui/checkbox-list";
import { DataTable, type Column } from "@/components/ui/data-table";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { SummaryCards } from "@/components/ui/summary-cards";
import { SearchFilterBar } from "@/components/ui/search-filter-bar";
import { useAuth } from "@/features/auth/context";
import { listStates } from "@/features/refdata/api";
import { queryKeys } from "@/lib/query-keys";
import { useListFilters } from "@/lib/use-list-filters";

import { createProject, listProjects, PROJECT_STATUSES, updateProject, type Project, type ProjectInput } from "./api";
import { projectQueryOptions } from "@/features/projects/queries";

// The vocabulary is active | inactive | paused (projects.enums.ProjectStatus).
// This used to test for "closed", a value the enum has never had, so a paused
// project rendered as the default tone — and the hub header, which does know
// about paused, disagreed with the list about the same project.
const statusTone = (status?: string) => (status === "active" ? "success" : status === "paused" ? "warning" : "outline");

export function ProjectsPage() {
  const navigate = useNavigate();
  const { hasPermission } = useAuth();
  const [showCreate, setShowCreate] = useState(false);
  const [editing, setEditing] = useState<Project | null>(null);
  const { filters, set: setFilters, clear: clearFilters, active: filtering } = useListFilters(["search", "status", "state"]);
  const projectsQuery = useQuery({ queryKey: [...queryKeys.projects, filters], queryFn: async () => (await listProjects(filters)).data ?? [], placeholderData: keepPreviousData });
  const statesQuery = useQuery({ queryKey: queryKeys.states, queryFn: async () => (await listStates()).data ?? [] });
  const projects = projectsQuery.data ?? [];
  const canManage = hasPermission("manage_projects");

  const totalCommunities = projects.reduce((n, p) => n + p.community_count, 0);

  const columns: Column<Project>[] = [
    { key: "name", header: "Project", render: (p) => <span className="font-medium text-foreground">{p.name}</span> },
    { key: "status", header: "Status", render: (p) => <Badge variant={statusTone(p.status)}>{p.status}</Badge> },
    // The list shape carries a count, not the names — the full state list is a
    // detail-read key, so that a project row stays a row (W-SYS-023).
    {
      key: "state_count",
      header: "States",
      render: (p) => <span className="tabular-nums">{p.state_count === 1 ? "1 state" : `${p.state_count ?? 0} states`}</span>,
    },
    { key: "community_count", header: "Communities", render: (p) => <span className="tabular-nums">{p.community_count}</span> },
    ...(canManage
      ? [
          {
            key: "actions",
            header: "",
            className: "text-right",
            // stopPropagation because the row itself navigates into the hub —
            // without it, Edit would open the dialog and change the page under it.
            render: (p: Project) => (
              <Button
                variant="secondary"
                size="sm"
                onClick={(e) => {
                  e.stopPropagation();
                  setEditing(p);
                }}
              >
                Edit
              </Button>
            ),
          } satisfies Column<Project>,
        ]
      : []),
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        title="Projects"
        description="Programmes that organize communities, tools, and reviews."
        actions={canManage ? <Button onClick={() => setShowCreate(true)}>Create project</Button> : null}
      />

      <SummaryCards
        loading={projectsQuery.isLoading}
        stats={[
          { label: "Projects", value: projects.length, icon: FolderKanban },
          { label: "Active", value: projects.filter((p) => p.status === "active").length },
          { label: "Communities mapped", value: totalCommunities, highlight: true },
        ]}
      />

      <SearchFilterBar
        values={filters}
        onChange={setFilters}
        onClear={clearFilters}
        placeholder="Search projects…"
        filters={[
          {
            key: "status",
            label: "Status",
            allLabel: "Any status",
            options: [
              { value: "active", label: "Active" },
              { value: "paused", label: "Paused" },
              { value: "inactive", label: "Inactive" },
            ],
          },
          { key: "state", label: "State", allLabel: "All states", options: (statesQuery.data ?? []).map((st) => ({ value: st.id, label: st.name_en })) },
        ]}
      />

      <DataTable
        columns={columns}
        rows={projects}
        loading={projectsQuery.isLoading}
        error={projectsQuery.isError ? "We couldn't reach the projects service." : null}
        onRetry={() => projectsQuery.refetch()}
        onRowClick={(p) => navigate(`/projects/${p.id}`)}
        emptyState={
          <EmptyState
            icon={FolderKanban}
            title={filtering ? "No projects match these filters" : "No projects yet"}
            description={filtering ? "Change or clear the search and filters." : "Create your first project to start mapping communities and capturing tools."}
            action={canManage ? <Button onClick={() => setShowCreate(true)}>Create project</Button> : undefined}
          />
        }
      />

      <CreateProjectDialog open={showCreate} onOpenChange={setShowCreate} />
      <EditProjectDialog projectId={editing?.id ?? null} onClose={() => setEditing(null)} />
    </div>
  );
}

const schema = z.object({
  name: z.string().min(1, "Give the project a name."),
  programme_type: z.string().optional(),
  status: z.string(),
  // W-SYS-020 has listed dates since v1.0; the create form never collected them,
  // so the overview card had two fields nothing could ever fill.
  start_date: z.string().optional(),
  end_date: z.string().optional(),
  // W-SYS-023: a project declares the states it covers, and every community
  // mapped into it must sit in one of them. Required, because a programme
  // covering nowhere can have nothing mapped into it at all.
  state_ids: z.array(z.string()).min(1, "Choose at least one state this project covers."),
}).superRefine((v, ctx) => {
  // Only when both are given — either may legitimately be blank.
  if (v.start_date && v.end_date && v.end_date < v.start_date) {
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["end_date"], message: "The end date cannot be before the start date." });
  }
});
type FormValues = z.infer<typeof schema>;

const EMPTY: FormValues = { name: "", programme_type: "", status: "active", start_date: "", end_date: "", state_ids: [] };

/** An `<input type="date">` sends "" when cleared, and DateField refuses that — send null. */
const toPayload = (values: FormValues): ProjectInput => ({
  ...values,
  start_date: values.start_date || null,
  end_date: values.end_date || null,
});

/**
 * The fields, shared by create and edit.
 *
 * Shared rather than duplicated because they drifted the moment there were two:
 * the reason dates were missing from create is that nothing was holding the form
 * and the requirement in the same place. A field added here appears in both.
 */
function ProjectFormFields({
  register,
  control,
  errors,
  idPrefix,
}: {
  register: ReturnType<typeof useForm<FormValues>>["register"];
  control: Control<FormValues>;
  errors: Record<string, { message?: string } | undefined>;
  idPrefix: string;
}) {
  const statesQuery = useQuery({ queryKey: queryKeys.states, queryFn: async () => (await listStates()).data ?? [] });

  return (
    <>
      <Field label="Name" htmlFor={`${idPrefix}-name`} error={errors.name?.message}>
        <Input id={`${idPrefix}-name`} {...register("name")} />
      </Field>
      <Field label="Programme type" htmlFor={`${idPrefix}-type`}>
        <Input id={`${idPrefix}-type`} {...register("programme_type")} />
      </Field>
      <SelectField control={control} name="status" label="Status" options={PROJECT_STATUSES} idPrefix={idPrefix} />
      <div className="grid grid-cols-2 gap-3">
        <Field label="Start date" htmlFor={`${idPrefix}-start`}>
          <Input id={`${idPrefix}-start`} type="date" {...register("start_date")} />
        </Field>
        <Field label="End date" htmlFor={`${idPrefix}-end`} error={errors.end_date?.message}>
          <Input id={`${idPrefix}-end`} type="date" {...register("end_date")} />
        </Field>
      </div>
      <Field label="States covered" htmlFor={`${idPrefix}-states`} error={errors.state_ids?.message}>
        <Controller
          control={control}
          name="state_ids"
          render={({ field }) => (
            <CheckboxList
              ariaLabel="States covered"
              filterable
              filterPlaceholder="Search states…"
              emptyText="No states in the reference data yet."
              loading={statesQuery.isLoading}
              options={(statesQuery.data ?? []).map((s) => ({ id: s.id, label: s.name_en }))}
              selected={field.value}
              onChange={field.onChange}
            />
          )}
        />
      </Field>
    </>
  );
}

function CreateProjectDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    control,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({ resolver: zodResolver(schema), defaultValues: EMPTY });

  const create = useMutation({
    mutationFn: (values: FormValues) => createProject(toPayload(values)),
    onSuccess: (res) => {
      if (res.status) {
        toast.success("Project created");
        queryClient.invalidateQueries({ queryKey: queryKeys.projects });
        reset();
        onOpenChange(false);
      } else {
        setError(res.message);
      }
    },
  });

  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) reset(); onOpenChange(o); }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Create project</DialogTitle>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={handleSubmit((values) => {
            setError(null);
            return create.mutateAsync(values);
          })}
          noValidate
        >
          <ProjectFormFields register={register} control={control} errors={errors} idPrefix="p" />
          <p className="text-caption text-muted-foreground">Communities can only be mapped into this project inside these states.</p>
          {error ? <p role="alert" className="rounded-md border border-destructive/20 bg-destructive/10 px-3 py-2 text-small text-destructive">{error}</p> : null}
          <DialogFooter>
            <Button type="button" variant="secondary" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={isSubmitting}>
              {isSubmitting ? <Spinner /> : "Create project"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/**
 * Edit an existing project (W-SYS-020, W-SYS-023).
 *
 * `update_project` has accepted every one of these fields since it was written;
 * there was simply no way to send them, so a typo in a project's name was
 * permanent and its states were fixed at creation. Same shape of gap as roles
 * on the Users page.
 *
 * It fetches the project itself rather than taking the list row, because the
 * list shape carries `state_count` and not `states` — prefilling the checklist
 * needs the detail read. The query shares the hub's cache key, so opening this
 * from a project you were already looking at costs nothing.
 *
 * Narrowing the states is allowed even under existing communities: the service
 * returns how many now fall outside scope, and this reports that number rather
 * than pretending the edit was inconsequential.
 */
export function EditProjectDialog({ projectId, onClose }: { projectId: string | null; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    control,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({ resolver: zodResolver(schema), defaultValues: EMPTY });

  const detail = useQuery({ ...projectQueryOptions(projectId ?? ""), enabled: !!projectId });
  const project = detail.data;

  // Prefill exactly once per project, tracked by id rather than by watching the
  // query data.
  //
  // Depending on `project` looks equivalent and is not: TanStack Query hands back
  // a fresh object on every refetch — on window focus, on invalidation, on
  // remount — and each new reference re-ran this effect and reset the form to the
  // server's values, discarding whatever the user had changed. It cost me a
  // failing e2e run to see it: the spec unticked every state, a refetch put them
  // back, and the save succeeded with the coverage untouched, which read as a
  // missing validation message rather than as edits being eaten.
  const [loadedFor, setLoadedFor] = useState<string | null>(null);
  useEffect(() => {
    if (!projectId) {
      if (loadedFor) setLoadedFor(null); // dialog closed — arm the next open
      return;
    }
    if (!project || loadedFor === projectId) return;
    setLoadedFor(projectId);
    reset({
      name: project.name ?? "",
      programme_type: project.programme_type ?? "",
      status: project.status ?? "active",
      start_date: project.start_date ?? "",
      end_date: project.end_date ?? "",
      state_ids: (project.states ?? []).map((s) => s.id),
    });
  }, [projectId, project, loadedFor, reset]);

  const save = useMutation({
    mutationFn: (values: FormValues) => updateProject(projectId as string, toPayload(values)),
    onSuccess: (res) => {
      if (!res.status) {
        setError(res.message);
        return;
      }
      toast.success("Project updated");
      const stranded = res.data?.communities_outside_scope ?? 0;
      if (stranded > 0) {
        toast(
          stranded === 1
            ? "1 mapped community now falls outside this project's states. It is still there — only new mapping is restricted."
            : `${stranded} mapped communities now fall outside this project's states. They are still there — only new mapping is restricted.`,
          { duration: 9000 },
        );
      }
      queryClient.invalidateQueries({ queryKey: queryKeys.projects });
      queryClient.invalidateQueries({ queryKey: queryKeys.project(projectId as string) });
      onClose();
    },
  });

  return (
    <Dialog open={!!projectId} onOpenChange={(o) => { if (!o) { setError(null); onClose(); } }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Edit project</DialogTitle>
        </DialogHeader>
        {detail.isLoading ? (
          <div className="py-8 text-center">
            <Spinner />
          </div>
        ) : detail.isError || !project ? (
          <p role="alert" className="rounded-md border border-destructive/20 bg-destructive/10 px-3 py-2 text-small text-destructive">
            We couldn't load this project.
          </p>
        ) : (
          <form
            className="space-y-4"
            onSubmit={handleSubmit((values) => {
              setError(null);
              return save.mutateAsync(values);
            })}
            noValidate
          >
            <ProjectFormFields register={register} control={control} errors={errors} idPrefix="ep" />
            <p className="text-caption text-muted-foreground">
              Unticking a state does not remove communities already mapped in it — it only stops new ones being added there.
            </p>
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
        )}
      </DialogContent>
    </Dialog>
  );
}

/** RHF-controlled Radix Select bound to a Field. */
function SelectField({
  control,
  name,
  label,
  options,
  idPrefix,
}: {
  control: Control<FormValues>;
  name: "status";
  label: string;
  options: { value: string; label: string }[];
  idPrefix: string;
}) {
  return (
    <Field label={label} htmlFor={`${idPrefix}-${name}`}>
      <Controller
        control={control}
        name={name}
        render={({ field }) => (
          <Select value={field.value} onValueChange={field.onChange}>
            <SelectTrigger id={`${idPrefix}-${name}`}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {options.map((o) => (
                <SelectItem key={o.value} value={o.value}>
                  {o.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
      />
    </Field>
  );
}
