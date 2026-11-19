import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import { GeoScopeSelect } from "@/components/geo-scope-select";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DataTable, type Column } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { SearchFilterBar } from "@/components/ui/search-filter-bar";
import { useAuth } from "@/features/auth/context";
import { queryKeys } from "@/lib/query-keys";
import { useListFilters } from "@/lib/use-list-filters";

import { createDip, listDips, ROUND_TYPES, type DIP, type DIPRoundType } from "./api";

const statusTone = (s: string) => (s === "approved" ? "success" : s === "submitted" ? "warning" : "outline");

export function DipListPage() {
  const { projectId = "" } = useParams();
  const navigate = useNavigate();
  const { hasPermission } = useAuth();
  const canEdit = hasPermission("edit_community_mapping");
  const [creating, setCreating] = useState(false);

  const { filters, set: setFilters, clear: clearFilters, active: filtering } = useListFilters(["search", "status", "round_type", "state", "lga", "ward"]);
  const query = useQuery({ queryKey: [...queryKeys.dips(projectId), filters], queryFn: async () => (await listDips(projectId, filters)).data ?? [], placeholderData: keepPreviousData });

  const columns: Column<DIP>[] = [
    { key: "round", header: "Round", render: (d) => `${ROUND_TYPES.find((r) => r.value === d.round_type)?.label ?? d.round_type} ${d.year}` },
    { key: "team_code", header: "Team", render: (d) => d.team_code || "—" },
    { key: "days", header: "Days", render: (d) => String(d.day_count ?? d.days?.length ?? "—") },
    { key: "status", header: "Status", render: (d) => <Badge variant={statusTone(d.status)}>{d.status}</Badge> },
    { key: "signoffs", header: "Sign-offs", render: (d) => String(d.sign_offs?.length ?? 0) },
  ];

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h2 className="text-h3 text-foreground">Detailed Implementation Plans</h2>
        {canEdit ? (
          <Button size="sm" onClick={() => setCreating(true)}>
            <Plus className="h-4 w-4" /> New DIP
          </Button>
        ) : null}
      </div>

      <SearchFilterBar
        values={filters}
        onChange={setFilters}
        onClear={clearFilters}
        placeholder="Search team, settlement head, LGA or ward…"
        geo
        filters={[
          { key: "round_type", label: "Round", allLabel: "All rounds", options: ROUND_TYPES.map((r) => ({ value: r.value, label: r.label })) },
          {
            key: "status",
            label: "Status",
            allLabel: "Any status",
            options: [
              { value: "draft", label: "Draft" },
              { value: "submitted", label: "Submitted" },
              { value: "approved", label: "Approved" },
            ],
          },
        ]}
      />

      <DataTable
        columns={columns}
        rows={query.data ?? []}
        loading={query.isLoading}
        error={query.isError ? "Couldn't load DIPs" : null}
        onRetry={() => query.refetch()}
        onRowClick={(d) => navigate(`/projects/${projectId}/monitoring/dip/${d.id}`)}
        emptyState={filtering ? <EmptyState title="No DIPs match these filters" description="Change or clear the search and filters." /> : <EmptyState title="No DIPs yet" description={canEdit ? "Create a micro-plan to get started." : "No plans have been created for this project."} />}
      />

      {creating ? <CreateDipModal projectId={projectId} onClose={() => setCreating(false)} onCreated={(d) => navigate(`/projects/${projectId}/monitoring/dip/${d.id}`)} /> : null}
    </div>
  );
}

function CreateDipModal({ projectId, onClose, onCreated }: { projectId: string; onClose: () => void; onCreated: (dip: DIP) => void }) {
  const queryClient = useQueryClient();
  const [form, setForm] = useState({ round_type: "ipd" as DIPRoundType, year: new Date().getFullYear(), state: "", lga: "", ward: "", team_code: "", settlement_head: "" });

  const save = useMutation({
    mutationFn: async () => {
      const res = await createDip({ project: projectId, round_type: form.round_type, year: form.year, state: form.state, lga: form.lga, ward: form.ward || null, team_code: form.team_code, settlement_head: form.settlement_head });
      if (!res.status || !res.data) throw new Error(res.message || "Create failed");
      return res.data;
    },
    onSuccess: (dip) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.dips(projectId) });
      onCreated(dip);
    },
    onError: (e: Error) => toast.error(e.message),
  });

  return (
    <Modal onClose={onClose} title="New DIP">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Round type" htmlFor="d-round">
          <Select value={form.round_type} onValueChange={(v) => setForm((f) => ({ ...f, round_type: v as DIPRoundType }))}>
            <SelectTrigger id="d-round"><SelectValue /></SelectTrigger>
            <SelectContent>{ROUND_TYPES.map((r) => <SelectItem key={r.value} value={r.value}>{r.label}</SelectItem>)}</SelectContent>
          </Select>
        </Field>
        <Field label="Year" htmlFor="d-year"><Input id="d-year" type="number" value={form.year} onChange={(e) => setForm((f) => ({ ...f, year: Number(e.target.value) }))} /></Field>
        {/* The shared cascade clears children with their parent and re-keys each child
            select, so a stale LGA/ward can neither survive nor keep being displayed. */}
        <GeoScopeSelect
          idPrefix="d-geo"
          allowAll={false}
          labels={{ ward: "Ward (optional)" }}
          value={{ state: form.state || undefined, lga: form.lga || undefined, ward: form.ward || undefined }}
          onChange={(g) => setForm((f) => ({ ...f, state: g.state ?? "", lga: g.lga ?? "", ward: g.ward ?? "" }))}
        />
        <Field label="Team code" htmlFor="d-team"><Input id="d-team" value={form.team_code} onChange={(e) => setForm((f) => ({ ...f, team_code: e.target.value }))} /></Field>
        <Field label="Settlement head" htmlFor="d-head"><Input id="d-head" value={form.settlement_head} onChange={(e) => setForm((f) => ({ ...f, settlement_head: e.target.value }))} /></Field>
      </div>
      <div className="mt-4 flex justify-end gap-2">
        <Button variant="secondary" onClick={onClose}>Cancel</Button>
        <Button disabled={!form.state || !form.lga || save.isPending} onClick={() => save.mutate()}>Create</Button>
      </div>
    </Modal>
  );
}
