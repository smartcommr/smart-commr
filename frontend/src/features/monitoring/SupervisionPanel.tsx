import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ClipboardCheck, Plus } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { useOptionItems } from "@/features/refdata/useOptionItems";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetBody, SheetContent, SheetFooter, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { queryKeys } from "@/lib/query-keys";

import { createSupervisionVisit, getSupervisionVisit, listSupervisionVisits, reviewSupervisionVisit, type FocusArea } from "./api";

const STATUS = [
  { value: "done", label: "Done" },
  { value: "not_done", label: "Not done" },
  { value: "not_applicable", label: "N/A" },
];

export function SupervisionPanel({ communityId }: { communityId: string }) {
  const queryClient = useQueryClient();
  const [creating, setCreating] = useState(false);
  const [openVisit, setOpenVisit] = useState<string | null>(null);
  const key = queryKeys.supervisionVisits(communityId);
  const query = useQuery({ queryKey: key, queryFn: async () => (await listSupervisionVisits(communityId)).data ?? [] });

  if (query.isLoading) return <Spinner />;
  const visits = query.data ?? [];

  return (
    <div className="space-y-4">
      <div className="flex justify-end">
        <Button size="sm" onClick={() => setCreating(true)}>
          <Plus className="mr-1.5 h-4 w-4" /> New visit
        </Button>
      </div>
      {visits.length === 0 ? (
        <EmptyState icon={ClipboardCheck} title="No supervision visits" description="Record a monitoring & supervision visit against this community's 13 focus areas." />
      ) : (
        <div className="overflow-x-auto rounded-lg border">
          <table className="w-full text-sm">
            <thead className="bg-muted/50 text-left text-xs uppercase text-muted-foreground">
              <tr>
                <th className="px-3 py-2">Visit date</th>
                <th className="px-3 py-2">Supervisors</th>
                <th className="px-3 py-2">Compliance</th>
                <th className="px-3 py-2">Reviewed</th>
              </tr>
            </thead>
            <tbody>
              {visits.map((v) => (
                <tr key={v.id} className="cursor-pointer border-t hover:bg-muted/30" onClick={() => setOpenVisit(v.id)}>
                  <td className="px-3 py-2 font-medium text-foreground">{v.visit_date ?? "—"}</td>
                  <td className="px-3 py-2 text-muted-foreground">{v.supervisors || "—"}</td>
                  <td className="px-3 py-2">
                    <span className="text-emerald-600">{v.compliance.done} done</span> · <span className="text-amber-600">{v.compliance.not_done} not</span> · {v.compliance.not_applicable} n/a
                  </td>
                  <td className="px-3 py-2">{v.reviewed_by?.name ? <Badge variant="outline">{v.reviewed_by.name}</Badge> : <span className="text-muted-foreground">—</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Sheet open={creating} onOpenChange={setCreating}>
        <SheetContent className="sm:max-w-2xl">
          <SheetHeader>
            <SheetTitle>New supervision visit</SheetTitle>
          </SheetHeader>
          <VisitForm
            communityId={communityId}
            onDone={() => {
              setCreating(false);
              queryClient.invalidateQueries({ queryKey: key });
            }}
          />
        </SheetContent>
      </Sheet>

      <Sheet open={openVisit !== null} onOpenChange={(o) => !o && setOpenVisit(null)}>
        <SheetContent className="sm:max-w-2xl">
          <SheetHeader>
            <SheetTitle>Visit report</SheetTitle>
          </SheetHeader>
          <SheetBody>{openVisit && <VisitReport visitId={openVisit} onReviewed={() => queryClient.invalidateQueries({ queryKey: key })} />}</SheetBody>
        </SheetContent>
      </Sheet>
    </div>
  );
}

function VisitForm({ communityId, onDone }: { communityId: string; onDone: () => void }) {
  // The 13 MON-02 focus areas, from reference data. `supervision_focus_areas` is a
  // `closed` list — the checklist's shape is fixed by the workbook — but reading it
  // here means an admin's relabel shows up, and this file cannot drift from the
  // codes the server stores.
  const focusAreas = (useOptionItems("supervision_focus_areas").data ?? []).map((i) => [i.code, i.label_en] as [string, string]);
  const [visitDate, setVisitDate] = useState("");
  const [supervisors, setSupervisors] = useState("");
  const [generalComments, setGeneralComments] = useState("");
  const [preparedName, setPreparedName] = useState("");
  const [preparedDesignation, setPreparedDesignation] = useState("");
  const [areas, setAreas] = useState<Record<string, { status: string; observations: string; follow_up_action: string }>>(
    Object.fromEntries(focusAreas.map(([code]) => [code, { status: "", observations: "", follow_up_action: "" }])),
  );

  const save = useMutation({
    mutationFn: () =>
      createSupervisionVisit(communityId, {
        visit_date: visitDate,
        supervisors,
        general_comments: generalComments,
        prepared_by: { name: preparedName, designation: preparedDesignation },
        focus_areas: focusAreas.map(([code]) => ({ area: code, ...areas[code] })),
      }),
    onSuccess: (res) => {
      if (res.status) {
        toast.success("Visit recorded");
        onDone();
      } else toast.error(res.message);
    },
  });

  return (
    <>
      <SheetBody className="space-y-4">
        <div className="grid grid-cols-2 gap-3">
          <Field label="Visit date" htmlFor="v-date">
            <Input id="v-date" type="date" value={visitDate} onChange={(e) => setVisitDate(e.target.value)} />
          </Field>
          <Field label="Supervisors" htmlFor="v-sup">
            <Input id="v-sup" value={supervisors} onChange={(e) => setSupervisors(e.target.value)} placeholder="Names" />
          </Field>
        </div>
        <div className="space-y-3">
          {focusAreas.map(([code, label]) => (
            <div key={code} className="rounded-md border p-3">
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-medium">{label}</span>
                <div className="w-32">
                  <Select value={areas[code].status || undefined} onValueChange={(val) => setAreas((a) => ({ ...a, [code]: { ...a[code], status: val } }))}>
                    <SelectTrigger>
                      <SelectValue placeholder="Status" />
                    </SelectTrigger>
                    <SelectContent>
                      {STATUS.map((s) => (
                        <SelectItem key={s.value} value={s.value}>
                          {s.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              </div>
              <Input className="mt-2" value={areas[code].observations} onChange={(e) => setAreas((a) => ({ ...a, [code]: { ...a[code], observations: e.target.value } }))} placeholder="Observations / comments (optional)" />
              <Input className="mt-2" value={areas[code].follow_up_action} onChange={(e) => setAreas((a) => ({ ...a, [code]: { ...a[code], follow_up_action: e.target.value } }))} placeholder="Follow-up action (optional)" />
            </div>
          ))}
        </div>
        <Field label="General comments" htmlFor="v-gc">
          <Textarea id="v-gc" value={generalComments} onChange={(e) => setGeneralComments(e.target.value)} placeholder="Overall comments (optional)" />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Prepared by" htmlFor="v-pb">
            <Input id="v-pb" value={preparedName} onChange={(e) => setPreparedName(e.target.value)} placeholder="Name" />
          </Field>
          <Field label="Designation" htmlFor="v-pd">
            <Input id="v-pd" value={preparedDesignation} onChange={(e) => setPreparedDesignation(e.target.value)} placeholder="Designation" />
          </Field>
        </div>
      </SheetBody>
      <SheetFooter>
        <Button onClick={() => save.mutate()} disabled={!visitDate || save.isPending}>
          {save.isPending ? "Saving…" : "Record visit"}
        </Button>
      </SheetFooter>
    </>
  );
}

function VisitReport({ visitId, onReviewed }: { visitId: string; onReviewed: () => void }) {
  const [reviewerName, setReviewerName] = useState("");
  const query = useQuery({ queryKey: ["supervision-visit", visitId], queryFn: async () => (await getSupervisionVisit(visitId)).data });
  const queryClient = useQueryClient();
  const review = useMutation({
    mutationFn: () => reviewSupervisionVisit(visitId, { name: reviewerName, date: new Date().toISOString().slice(0, 10) }),
    onSuccess: (res) => {
      if (res.status) {
        toast.success("Visit reviewed");
        queryClient.invalidateQueries({ queryKey: ["supervision-visit", visitId] });
        onReviewed();
      } else toast.error(res.message);
    },
  });

  if (query.isLoading) return <Spinner />;
  const v = query.data;
  if (!v) return <p className="text-sm text-muted-foreground">Visit not found.</p>;
  const total = v.compliance.done + v.compliance.not_done + v.compliance.not_applicable || 1;

  return (
    <div className="space-y-4">
      <div className="text-sm text-muted-foreground">
        {v.project_title && <span className="font-medium text-foreground">{v.project_title}</span>}
        {v.project_title && " · "}
        {v.visit_date} · {v.supervisors}
      </div>
      {/* Compliance strip */}
      <div className="flex h-3 w-full overflow-hidden rounded-full">
        <div className="bg-emerald-500" style={{ width: `${(v.compliance.done / total) * 100}%` }} />
        <div className="bg-amber-500" style={{ width: `${(v.compliance.not_done / total) * 100}%` }} />
        <div className="bg-muted-foreground/40" style={{ width: `${(v.compliance.not_applicable / total) * 100}%` }} />
      </div>
      <div className="space-y-2">
        {v.focus_areas.map((fa: FocusArea) => (
          <div key={fa.area} className="rounded-md border p-2 text-sm">
            <div className="flex items-center justify-between">
              <span className="font-medium">{fa.label}</span>
              <StatusBadge status={fa.status} />
            </div>
            {fa.observations && <p className="mt-1 text-muted-foreground">{fa.observations}</p>}
            {fa.follow_up_action && <p className="mt-1 text-amber-700">↳ {fa.follow_up_action}</p>}
          </div>
        ))}
      </div>
      {v.general_comments && (
        <div className="rounded-md border p-3 text-sm">
          <p className="mb-1 font-medium">General comments</p>
          <p className="text-muted-foreground">{v.general_comments}</p>
        </div>
      )}
      {v.prepared_by?.name && (
        <div className="text-sm text-muted-foreground">
          Prepared by {v.prepared_by.name}
          {v.prepared_by.designation ? ` · ${v.prepared_by.designation}` : ""}
        </div>
      )}
      <div className="rounded-md border p-3">
        <p className="mb-2 text-sm font-medium">Reviewed by</p>
        {v.reviewed_by?.name ? (
          <p className="text-sm text-muted-foreground">
            {v.reviewed_by.name} · {v.reviewed_by.date}
          </p>
        ) : (
          <div className="flex gap-2">
            <Input value={reviewerName} onChange={(e) => setReviewerName(e.target.value)} placeholder="Reviewer name" />
            <Button size="sm" onClick={() => review.mutate()} disabled={!reviewerName || review.isPending}>
              Mark reviewed
            </Button>
          </div>
        )}
      </div>
    </div>
  );
}

function StatusBadge({ status }: { status: string }) {
  if (status === "done") return <Badge variant="outline">Done</Badge>;
  if (status === "not_done") return <Badge variant="destructive">Not done</Badge>;
  if (status === "not_applicable") return <Badge variant="default">N/A</Badge>;
  return <span className="text-xs text-muted-foreground">—</span>;
}
