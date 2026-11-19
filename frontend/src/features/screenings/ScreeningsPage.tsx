import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ClipboardCheck, Smartphone } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { DataTable, type Column } from "@/components/ui/data-table";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { useAuth } from "@/features/auth/context";
import { ExportMenu } from "@/features/projects/ExportMenu";
import { listLgas, listStates, listWards, type GeoNode } from "@/features/refdata/api";
import { errorText, listPhrase } from "@/lib/api/errors";
import { isNgPhone, NG_PHONE_LENGTH, toPhoneDigits } from "@/lib/phone";
import { queryKeys } from "@/lib/query-keys";

import { useOptionLabels, useOptionSets } from "@/features/refdata/useOptionItems";

import { createScreening, listScreenings, type Screening, type ScreeningFilters, type ScreeningInput } from "./api";
import { SCREENING_OPTION_LISTS, type Option } from "./constants";

// A function of the label maps rather than a module constant: the labels come from
// refdata now, so they are not known until the query resolves — and they include
// retired codes, so a screening captured against an option since retired still reads
// as its label instead of a raw code.
const columnsFor = (labels: Record<string, Record<string, string>>): Column<Screening>[] => [
  { key: "name", header: "Name", render: (s) => <span className="font-medium text-foreground">{s.name}</span> },
  { key: "phone", header: "Phone", render: (s) => <span className="tabular-nums">{s.phone}</span> },
  { key: "experience_band", header: "Experience", render: (s) => labels.experience_band?.[s.experience_band] ?? s.experience_band },
  { key: "qualifications", header: "Qualifications", render: (s) => (s.qualifications.length ? s.qualifications.map((q) => labels.qualifications?.[q] ?? q).join(", ") : "—") },
  { key: "discipline", header: "Discipline", render: (s) => (s.discipline ? labels.disciplines?.[s.discipline] ?? s.discipline : "—") },
  { key: "from_mobile", header: "Source", render: (s) => (s.from_mobile ? <Badge variant="outline"><Smartphone className="mr-1 h-3 w-3" />Mobile</Badge> : <Badge variant="default">Web</Badge>) },
];

export function ScreeningsPage() {
  const navigate = useNavigate();
  // Labels for the coded columns, including retired codes so an older screening
  // still reads as words rather than as slugs.
  const labels = useOptionLabels(SCREENING_OPTION_LISTS).data ?? {};
  const { hasPermission } = useAuth();
  const canCapture = hasPermission("edit_community_mapping");
  const [showCreate, setShowCreate] = useState(false);
  const [filters, setFilters] = useState<ScreeningFilters>({});
  // Present when mounted under the project hub, absent at the unlisted top-level
  // path. The same page either way: inside a project it is that project's pool,
  // outside it is the whole register.
  const { projectId } = useParams();

  const scoped: ScreeningFilters = { ...filters, ...(projectId ? { project: projectId } : {}) };
  const key = JSON.stringify(scoped);
  const query = useQuery({ queryKey: queryKeys.screenings(key), queryFn: async () => (await listScreenings(scoped)).data });
  const results = query.data?.results ?? [];
  const summary = query.data?.summary;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Competency Screenings"
        description="Core competency screenings captured on the web or synced and approved from mobile."
        actions={
          <div className="flex items-center gap-2">
            <ExportMenu resource="screenings" filters={scoped as Record<string, string>} />
            {canCapture ? <Button onClick={() => setShowCreate(true)}>New screening</Button> : null}
          </div>
        }
      />

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
        <Card>
          <CardContent className="pt-6">
            <div className="text-eyebrow uppercase text-muted-foreground">Total screened</div>
            <div className="mt-1 text-display tabular-nums text-foreground">{summary?.total ?? 0}</div>
          </CardContent>
        </Card>
        <BreakdownCard title="By qualification" data={summary?.by_qualification} />
        <BreakdownCard title="By discipline" data={summary?.by_discipline} />
        <BreakdownCard title="By LGA" data={summary?.by_lga} />
        <BreakdownCard title="By experience" data={summary?.by_experience} />
      </div>

      <FilterBar filters={filters} onChange={setFilters} />

      <DataTable
        columns={columnsFor(labels)}
        rows={results}
        loading={query.isLoading}
        error={query.isError ? "We couldn't load screenings." : null}
        onRetry={() => query.refetch()}
        onRowClick={(s) => navigate(projectId ? `/projects/${projectId}/mobilization/screenings/${s.id}` : `/screenings/${s.id}`)}
        emptyState={
          <EmptyState
            icon={ClipboardCheck}
            title="No screenings yet"
            description="Capture a competency screening on the web, or approve one synced from a mobile device."
            action={canCapture ? <Button onClick={() => setShowCreate(true)}>New screening</Button> : undefined}
          />
        }
      />

      {/* Captured inside a project? Then that project screened them. */}
      <CaptureDialog open={showCreate} onOpenChange={setShowCreate} projectId={projectId} />
    </div>
  );
}

function BreakdownCard({ title, data }: { title: string; data?: Record<string, number> }) {
  const entries = Object.entries(data ?? {}).sort((a, b) => b[1] - a[1]).slice(0, 4);
  return (
    <Card>
      <CardContent className="pt-6">
        <div className="text-eyebrow uppercase text-muted-foreground">{title}</div>
        {entries.length ? (
          <ul className="mt-2 space-y-1">
            {entries.map(([label, count]) => (
              <li key={label} className="flex justify-between gap-2 text-small text-foreground">
                <span className="truncate">{label}</span>
                <span className="tabular-nums text-muted-foreground">{count}</span>
              </li>
            ))}
          </ul>
        ) : (
          <div className="mt-2 text-small text-muted-foreground">—</div>
        )}
      </CardContent>
    </Card>
  );
}

function FilterBar({ filters, onChange }: { filters: ScreeningFilters; onChange: (f: ScreeningFilters) => void }) {
  const sets = useOptionSets(SCREENING_OPTION_LISTS).data ?? {};
  const states = useQuery({ queryKey: queryKeys.states, queryFn: async () => (await listStates()).data ?? [] });
  const lgas = useQuery({ queryKey: ["refdata", "lgas", filters.state], queryFn: async () => (await listLgas(filters.state!)).data ?? [], enabled: !!filters.state });
  const wards = useQuery({ queryKey: ["refdata", "wards", filters.lga], queryFn: async () => (await listWards(filters.lga!)).data ?? [], enabled: !!filters.lga });

  const set = (patch: ScreeningFilters) => onChange({ ...filters, ...patch });

  return (
    <Card>
      <CardContent className="grid gap-3 pt-6 md:grid-cols-3 lg:grid-cols-4">
        <FilterSelect label="State" value={filters.state} placeholder="All states" options={(states.data ?? []).map(geoOpt)} onChange={(v) => set({ state: v, lga: undefined, ward: undefined })} />
        <FilterSelect label="LGA" value={filters.lga} placeholder="All LGAs" disabled={!filters.state} options={(lgas.data ?? []).map(geoOpt)} onChange={(v) => set({ lga: v, ward: undefined })} />
        <FilterSelect label="Ward" value={filters.ward} placeholder="All wards" disabled={!filters.lga} options={(wards.data ?? []).map(geoOpt)} onChange={(v) => set({ ward: v })} />
        <FilterSelect label="Qualification" value={filters.qualification} placeholder="Any" options={sets.qualifications ?? []} onChange={(v) => set({ qualification: v })} />
        <FilterSelect label="Discipline" value={filters.discipline} placeholder="Any" options={sets.disciplines ?? []} onChange={(v) => set({ discipline: v })} />
        <FilterSelect label="Language" value={filters.language} placeholder="Any" options={sets.languages_spoken ?? []} onChange={(v) => set({ language: v })} />
        <FilterSelect label="Experience" value={filters.experience_band} placeholder="Any" options={sets.experience_band ?? []} onChange={(v) => set({ experience_band: v })} />
        <Field label="Search (name / phone)" htmlFor="scr-search">
          <Input id="scr-search" value={filters.search ?? ""} placeholder="Type to search…" onChange={(e) => set({ search: e.target.value || undefined })} />
        </Field>
      </CardContent>
    </Card>
  );
}

const geoOpt = (g: GeoNode): Option => ({ value: g.id, label: g.name_en });

function FilterSelect({ label, value, placeholder, options, disabled, onChange }: { label: string; value?: string; placeholder: string; options: Option[]; disabled?: boolean; onChange: (v: string | undefined) => void }) {
  const ALL = "__all__";
  return (
    <Field label={label} htmlFor={`f-${label}`}>
      <Select value={value ?? ALL} disabled={disabled} onValueChange={(v) => onChange(v === ALL ? undefined : v)}>
        <SelectTrigger id={`f-${label}`}>
          <SelectValue placeholder={placeholder} />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={ALL}>{placeholder}</SelectItem>
          {options.map((o) => (
            <SelectItem key={o.value} value={o.value}>
              {o.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </Field>
  );
}

// ---- Capture dialog (sectioned web form) ---------------------------------- //

const EMPTY: ScreeningInput = { name: "", phone: "", qualifications: [], languages: [] };

/** Exported for tests, as EditRolesDialog and EditProjectDialog are. */
export function CaptureDialog({ open, onOpenChange, projectId }: { open: boolean; onOpenChange: (o: boolean) => void; projectId?: string }) {
  // The seven MOB-02 vocabularies, from reference data — so an option an admin adds
  // is offered here, and the codes match what the backend will accept.
  const sets = useOptionSets(SCREENING_OPTION_LISTS).data ?? {};
  const queryClient = useQueryClient();
  const [form, setForm] = useState<ScreeningInput>(EMPTY);
  const [error, setError] = useState<string | null>(null);

  const states = useQuery({ queryKey: queryKeys.states, queryFn: async () => (await listStates()).data ?? [] });
  const lgas = useQuery({ queryKey: ["refdata", "lgas", form.state], queryFn: async () => (await listLgas(form.state!)).data ?? [], enabled: !!form.state });
  const wards = useQuery({ queryKey: ["refdata", "wards", form.lga], queryFn: async () => (await listWards(form.lga!)).data ?? [], enabled: !!form.lga });

  const close = () => {
    setForm(EMPTY);
    setError(null);
    onOpenChange(false);
  };

  const save = useMutation({
    mutationFn: () => createScreening({ ...form, ...(projectId ? { project: projectId } : {}) }),
    onSuccess: (res) => {
      if (res.status) {
        toast.success("Screening recorded");
        queryClient.invalidateQueries({ queryKey: ["screenings"] });
        close();
      } else {
        // Field-level detail, not a bare "Validation failed" — the phone rule lives
        // server-side, so its message has to reach the person typing.
        setError(errorText(res));
      }
    },
  });

  const patch = (p: Partial<ScreeningInput>) => setForm((f) => ({ ...f, ...p }));

  // The five fields the published mob02_screening schema marks required. Naming them
  // is the whole point: Save used to sit disabled with nothing on screen explaining why.
  const missing = [
    !form.name.trim() && "a name",
    // The 11-digit rule is stated here as well as server-side: the input already
    // refuses letters, so the only way to be wrong now is length, and Save saying
    // so beats a round trip that comes back with the same sentence.
    !isNgPhone(form.phone) && (form.phone.trim() ? "a valid 11-digit phone number" : "a phone number"),
    (form.qualifications?.length ?? 0) === 0 && "at least one qualification",
    (form.languages?.length ?? 0) === 0 && "at least one language",
    !form.experience_band && "an experience band",
  ].filter((m): m is string => Boolean(m));
  const valid = missing.length === 0;

  return (
    <Dialog open={open} onOpenChange={(o) => (o ? onOpenChange(true) : close())}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>New competency screening</DialogTitle>
        </DialogHeader>
        <form
          className="space-y-6"
          onSubmit={(e) => {
            e.preventDefault();
            setError(null);
            save.mutate();
          }}
        >
          <Section title="A · Bio-data">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Name" htmlFor="sc-name"><Input id="sc-name" required value={form.name} onChange={(e) => patch({ name: e.target.value })} /></Field>
              <Field label="Phone (NG)" htmlFor="sc-phone" hint="11 digits, starting 070/080/081/090/091 — digits only">
                <Input
                  id="sc-phone"
                  required
                  inputMode="numeric"
                  autoComplete="tel"
                  maxLength={NG_PHONE_LENGTH}
                  value={form.phone}
                  /* Digits in, digits only. Deliberately NOT `type="number"`: that
                     control drops a leading zero on some browsers and offers a
                     spinner and an exponent, and every Nigerian number begins 0.
                     So it stays a text field and non-digits are dropped as they
                     are typed — including on paste, which is how a number copied
                     out of WhatsApp arrives with spaces and a +234 in front. */
                  onChange={(e) => patch({ phone: toPhoneDigits(e.target.value) })}
                /></Field>
              <Field label="Email" htmlFor="sc-email"><Input id="sc-email" type="email" value={form.email ?? ""} onChange={(e) => patch({ email: e.target.value })} /></Field>
              <Field label="Date of birth" htmlFor="sc-dob"><Input id="sc-dob" type="date" value={form.date_of_birth ?? ""} onChange={(e) => patch({ date_of_birth: e.target.value || null })} /></Field>
            </div>
            <Field label="Residential address" htmlFor="sc-addr"><Input id="sc-addr" value={form.residential_address ?? ""} onChange={(e) => patch({ residential_address: e.target.value })} /></Field>
          </Section>

          <Section title="B · Location / Base">
            <div className="grid gap-3 sm:grid-cols-3">
              <GeoSelect label="State" value={form.state} options={states.data ?? []} onChange={(v) => patch({ state: v, lga: null, ward: null })} />
              <GeoSelect label="LGA" value={form.lga} options={lgas.data ?? []} disabled={!form.state} onChange={(v) => patch({ lga: v, ward: null })} />
              <GeoSelect label="Ward" value={form.ward} options={wards.data ?? []} disabled={!form.lga} onChange={(v) => patch({ ward: v })} />
            </div>
            <Field label="Settlement name" htmlFor="sc-settle"><Input id="sc-settle" value={form.settlement_name ?? ""} onChange={(e) => patch({ settlement_name: e.target.value })} /></Field>
          </Section>

          <Section title="C · Qualification">
            <CheckGroup options={sets.qualifications ?? []} value={form.qualifications ?? []} onChange={(v) => patch({ qualifications: v })} />
            <div className="mt-4 max-w-xs">
              <FilterSelect label="Discipline" value={form.discipline} placeholder="Select…" options={sets.disciplines ?? []} onChange={(v) => patch({ discipline: v })} />
            </div>
          </Section>
          <Section title="D · Trainings attended">
            <CheckGroup options={sets.trainings ?? []} value={form.trainings ?? []} onChange={(v) => patch({ trainings: v })} />
          </Section>
          <Section title="E · Languages">
            <CheckGroup options={sets.languages_spoken ?? []} value={form.languages ?? []} onChange={(v) => patch({ languages: v })} />
          </Section>
          <Section title="F · Core skills">
            <CheckGroup options={sets.core_skills ?? []} value={form.core_skills ?? []} onChange={(v) => patch({ core_skills: v })} />
          </Section>
          <Section title="G · IT skills">
            <CheckGroup options={sets.it_skills ?? []} value={form.it_skills ?? []} onChange={(v) => patch({ it_skills: v })} />
          </Section>
          <Section title="H · Applications">
            <CheckGroup options={sets.data_applications ?? []} value={form.applications ?? []} onChange={(v) => patch({ applications: v })} />
          </Section>
          <Section title="I · Years of experience">
            <div className="max-w-xs">
              <FilterSelect label="Experience band" value={form.experience_band} placeholder="Select…" options={sets.experience_band ?? []} onChange={(v) => patch({ experience_band: v })} />
            </div>
          </Section>

          {error ? <p role="alert" className="rounded-md border border-destructive/20 bg-destructive/10 px-3 py-2 text-small text-destructive">{error}</p> : null}
          <DialogFooter className="sm:items-center">
            {missing.length ? <p className="text-caption text-muted-foreground sm:mr-auto">Still needs {listPhrase(missing)}.</p> : null}
            <Button type="button" variant="secondary" onClick={close}>Cancel</Button>
            <Button type="submit" disabled={save.isPending || !valid}>{save.isPending ? <Spinner /> : "Save screening"}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <fieldset className="space-y-3">
      <legend className="text-eyebrow uppercase text-muted-foreground">{title}</legend>
      {children}
    </fieldset>
  );
}

function GeoSelect({ label, value, options, disabled, onChange }: { label: string; value?: string | null; options: GeoNode[]; disabled?: boolean; onChange: (v: string) => void }) {
  return (
    <Field label={label} htmlFor={`sc-geo-${label}`}>
      <Select value={value || undefined} disabled={disabled} onValueChange={onChange}>
        <SelectTrigger id={`sc-geo-${label}`}>
          <SelectValue placeholder="Select…" />
        </SelectTrigger>
        <SelectContent>
          {options.map((o) => (
            <SelectItem key={o.id} value={o.id}>
              {o.name_en}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </Field>
  );
}

function CheckGroup({ options, value, onChange }: { options: Option[]; value: string[]; onChange: (v: string[]) => void }) {
  const toggle = (code: string) => onChange(value.includes(code) ? value.filter((c) => c !== code) : [...value, code]);
  return (
    <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
      {options.map((o) => (
        <label key={o.value} className="flex items-center gap-2 text-small text-foreground">
          <Checkbox checked={value.includes(o.value)} onCheckedChange={() => toggle(o.value)} />
          <span>{o.label}</span>
        </label>
      ))}
    </div>
  );
}
