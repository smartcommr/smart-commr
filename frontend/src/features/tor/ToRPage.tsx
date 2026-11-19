import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { FullScreenSpinner, Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { useAuth } from "@/features/auth/context";
import { exportToRPdf } from "@/features/media/upload";
import { getToR, patchToR, type ToR } from "@/features/organization/api";
import { queryKeys } from "@/lib/query-keys";

export function ToRPage() {
  const { hasPermission } = useAuth();
  const canEdit = hasPermission("manage_tor");
  const [editing, setEditing] = useState(false);
  const [exporting, setExporting] = useState(false);

  const torQuery = useQuery({ queryKey: queryKeys.tor, queryFn: async () => (await getToR()).data });

  const downloadPdf = async () => {
    setExporting(true);
    const res = await exportToRPdf();
    setExporting(false);
    if (res.blob) {
      const url = URL.createObjectURL(res.blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "terms-of-reference.pdf";
      a.click();
      URL.revokeObjectURL(url);
    } else {
      toast.error(res.error || "Export failed");
    }
  };

  if (torQuery.isLoading) return <FullScreenSpinner />;
  const tor = torQuery.data;
  if (!tor) return <ErrorState title="No Terms of Reference available" onRetry={() => torQuery.refetch()} />;

  return (
    <div className="max-w-3xl space-y-6">
      <PageHeader
        title="Terms of Reference"
        description={tor.version ? `Version ${tor.version}` : "Not yet saved"}
        actions={
          <>
            <Button variant="secondary" onClick={() => void downloadPdf()} disabled={exporting || !tor.version}>
              {exporting ? <Spinner /> : "Export PDF"}
            </Button>
            {canEdit ? <Button onClick={() => setEditing((v) => !v)}>{editing ? "Cancel" : "Edit"}</Button> : null}
          </>
        }
      />

      {editing ? <ToREditor tor={tor} onDone={() => setEditing(false)} /> : <ToRDisplay tor={tor} />}
    </div>
  );
}

function ToRDisplay({ tor }: { tor: ToR }) {
  return (
    <Card>
      <CardContent className="space-y-5 pt-6">
        <Row label="Position title" value={tor.position_title} />
        <Row label="Employment type" value={tor.employment_type} />
        <Row label="Reports to" value={tor.reports_to || "—"} />
        {tor.job_summary ? (
          <Section title="Job summary">
            <p className="whitespace-pre-wrap text-body text-foreground">{tor.job_summary}</p>
          </Section>
        ) : null}
        <Section title="Key responsibilities">
          <ul className="list-disc space-y-1 pl-5 text-body text-foreground">
            {tor.key_responsibilities.map((r, i) => (
              <li key={i}>{r}</li>
            ))}
          </ul>
        </Section>
        {tor.skill_requirements ? (
          <Section title="Skill requirements">
            <p className="whitespace-pre-wrap text-body text-foreground">{tor.skill_requirements}</p>
          </Section>
        ) : null}
      </CardContent>
    </Card>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex gap-4 text-body">
      <span className="w-40 shrink-0 font-medium text-muted-foreground">{label}</span>
      <span className="capitalize text-foreground">{value}</span>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1.5">
      <h2 className="text-h3 text-foreground">{title}</h2>
      {children}
    </div>
  );
}

function ToREditor({ tor, onDone }: { tor: ToR; onDone: () => void }) {
  const queryClient = useQueryClient();
  const [form, setForm] = useState<ToR>(tor);
  const [responsibilities, setResponsibilities] = useState<string[]>(tor.key_responsibilities);

  const save = useMutation({
    mutationFn: () =>
      patchToR({
        position_title: form.position_title,
        employment_type: form.employment_type,
        reports_to: form.reports_to,
        job_summary: form.job_summary,
        skill_requirements: form.skill_requirements,
        key_responsibilities: responsibilities.filter((r) => r.trim()),
      }),
    onSuccess: (res) => {
      if (res.status) {
        queryClient.invalidateQueries({ queryKey: queryKeys.tor });
        toast.success(res.message);
        onDone();
      } else {
        toast.error(res.message);
      }
    },
  });

  return (
    <Card>
      <CardContent className="pt-6">
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <Field label="Position title" htmlFor="t-title">
            <Input id="t-title" value={form.position_title} onChange={(e) => setForm((f) => ({ ...f, position_title: e.target.value }))} />
          </Field>
          <Field label="Employment type" htmlFor="t-emp">
            <Select value={form.employment_type} onValueChange={(v) => setForm((f) => ({ ...f, employment_type: v }))}>
              <SelectTrigger id="t-emp">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="full_time">Full-Time</SelectItem>
                <SelectItem value="contract">Contract</SelectItem>
              </SelectContent>
            </Select>
          </Field>
          <Field label="Reports to" htmlFor="t-reports">
            <Input id="t-reports" value={form.reports_to} onChange={(e) => setForm((f) => ({ ...f, reports_to: e.target.value }))} />
          </Field>
          <Field label="Job summary" htmlFor="t-summary">
            <Textarea id="t-summary" className="h-24" value={form.job_summary} onChange={(e) => setForm((f) => ({ ...f, job_summary: e.target.value }))} />
          </Field>

          <div className="space-y-2">
            <span className="text-small font-medium text-foreground">Key responsibilities</span>
            {responsibilities.map((r, i) => (
              <div key={i} className="flex gap-2">
                <Input value={r} onChange={(e) => setResponsibilities(responsibilities.map((x, j) => (j === i ? e.target.value : x)))} />
                <Button variant="ghost" size="icon" aria-label="Remove responsibility" className="text-destructive hover:bg-destructive/10 hover:text-destructive" onClick={() => setResponsibilities(responsibilities.filter((_, j) => j !== i))}>
                  <X className="h-4 w-4" />
                </Button>
              </div>
            ))}
            <Button variant="link" size="sm" className="h-auto px-0" onClick={() => setResponsibilities([...responsibilities, ""])}>
              <Plus className="h-3.5 w-3.5" /> Add responsibility
            </Button>
          </div>

          <Field label="Skill requirements" htmlFor="t-skills">
            <Textarea id="t-skills" className="h-20" value={form.skill_requirements} onChange={(e) => setForm((f) => ({ ...f, skill_requirements: e.target.value }))} />
          </Field>

          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={onDone}>
              Cancel
            </Button>
            <Button type="submit" disabled={save.isPending}>
              {save.isPending ? <Spinner /> : "Save version"}
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
