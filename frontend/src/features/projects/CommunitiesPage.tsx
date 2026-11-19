import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileUp, MapPin, Users } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import { ImportWizard } from "@/components/import-wizard";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { DataTable, type Column } from "@/components/ui/data-table";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NumberInput } from "@/components/ui/number-input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { SearchFilterBar } from "@/components/ui/search-filter-bar";
import { SummaryCards } from "@/components/ui/summary-cards";
import { useAuth } from "@/features/auth/context";
import { listLgas, listOptionLists, listStates, listWards, type GeoNode } from "@/features/refdata/api";
import { useI18n } from "@/lib/i18n";
import { queryKeys } from "@/lib/query-keys";
import { useListFilters } from "@/lib/use-list-filters";

import { createCommunity, downloadCommunityImportTemplate, importCommunityFile, listCommunities, type Community, type CommunityInput } from "./api";
import { ExportMenu } from "./ExportMenu";
import { projectQueryOptions } from "@/features/projects/queries";

const COLUMNS: Column<Community>[] = [
  { key: "settlement_name", header: "Community", render: (c) => <span className="font-medium text-foreground">{c.settlement_name}</span> },
  { key: "estimated_population", header: "Population", render: (c) => <span className="tabular-nums">{c.estimated_population?.toLocaleString() ?? "—"}</span> },
  { key: "accessibility_status", header: "Accessibility", render: (c) => c.accessibility_status || "—" },
  { key: "volunteer_count", header: "Volunteers", render: (c) => <span className="tabular-nums">{c.volunteer_count}</span> },
];

export function CommunitiesPage() {
  const { projectId = "" } = useParams();
  const navigate = useNavigate();
  const { hasPermission } = useAuth();
  const [showCreate, setShowCreate] = useState(false);
  const canMap = hasPermission("edit_community_mapping");

  const [showImport, setShowImport] = useState(false);
  const queryClient = useQueryClient();
  const { filters, set: setFilters, clear: clearFilters, active: filtering } = useListFilters(["search", "state", "lga", "ward"]);
  const communitiesQuery = useQuery({
    queryKey: [...queryKeys.communities(projectId), filters],
    queryFn: async () => (await listCommunities(projectId, filters)).data ?? [],
    placeholderData: keepPreviousData,
  });
  const communities = communitiesQuery.data ?? [];

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-end gap-2">
        <ExportMenu resource="communities" filters={{ project: projectId }} />
        {canMap ? (
          <Button variant="secondary" onClick={() => setShowImport(true)}>
            <FileUp className="mr-1.5 h-4 w-4" /> Import from Excel
          </Button>
        ) : null}
        {canMap ? <Button onClick={() => setShowCreate(true)}>Map community</Button> : null}
      </div>

      <SummaryCards
        loading={communitiesQuery.isLoading}
        stats={[
          { label: "Communities", value: communities.length, icon: MapPin },
          { label: "Population (est.)", value: communities.reduce((n, c) => n + (c.estimated_population ?? 0), 0).toLocaleString() },
          { label: "Volunteers", value: communities.reduce((n, c) => n + c.volunteer_count, 0), icon: Users },
        ]}
      />

      <SearchFilterBar values={filters} onChange={setFilters} onClear={clearFilters} placeholder="Search communities…" geo />

      <DataTable
        columns={COLUMNS}
        rows={communities}
        loading={communitiesQuery.isLoading}
        error={communitiesQuery.isError ? "We couldn't load communities for this project." : null}
        onRetry={() => communitiesQuery.refetch()}
        onRowClick={(c) => navigate(`/communities/${c.id}`)}
        emptyState={
          <EmptyState
            icon={MapPin}
            title={filtering ? "No communities match these filters" : "No communities mapped yet"}
            description={filtering ? "Change or clear the search and filters." : "Map a settlement to begin capturing screening, stakeholders, needs, and plans."}
            action={canMap ? <Button onClick={() => setShowCreate(true)}>Map community</Button> : undefined}
          />
        }
      />

      <MapCommunityDialog projectId={projectId} open={showCreate} onOpenChange={setShowCreate} />
      {showImport ? (
        <ImportWizard
          title="Import communities from Excel"
          slug="communities"
          noun="communities"
          hint="Download the template, add one row per community, then upload it. A community already mapped in the same ward of this project — or listed twice in the file — is refused, and nothing is written until every row is valid."
          onDownloadTemplate={() => downloadCommunityImportTemplate(projectId)}
          onUpload={(file, commit) => importCommunityFile(projectId, file, commit)}
          onClose={() => setShowImport(false)}
          onImported={() => queryClient.invalidateQueries({ queryKey: queryKeys.communities(projectId) })}
        />
      ) : null}
    </div>
  );
}

/**
 * The active items of one seeded option list.
 *
 * Every caller shares `queryKeys.optionLists`, so asking for four lists is one
 * request; `select` narrows the shared cache entry per caller. Codes are never
 * hardcoded in this file — the mob04 document pins the same ones in its `enum`,
 * and a copy here is how the two drift with only the mobile side testing for it.
 */
function useOptionItems(code: string) {
  return useQuery({
    queryKey: queryKeys.optionLists,
    queryFn: async () => (await listOptionLists()).data ?? [],
    select: (lists) => lists.find((l) => l.code === code)?.items?.filter((i) => i.active) ?? [],
  });
}

/** A single coded answer. Stores the item `code`, never the label (W-SYS-013). */
function OptionSelect({ label, id, listCode, value, onChange }: { label: string; id: string; listCode: string; value: string | undefined; onChange: (v: string) => void }) {
  // Option labels are reference data, same as geo names: the Hausa label is in
  // the database and the active locale decides which one is read (W-NFR-005).
  const { localizedName } = useI18n();
  const items = useOptionItems(listCode);
  return (
    <Field label={label} htmlFor={id}>
      <Select value={value || undefined} onValueChange={onChange}>
        <SelectTrigger id={id}>
          <SelectValue placeholder="Select" />
        </SelectTrigger>
        <SelectContent>
          {(items.data ?? []).map((item) => (
            <SelectItem key={item.code} value={item.code}>
              {localizedName(item)}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </Field>
  );
}

/**
 * Several coded answers at once — the web half of a `select_multi` field.
 *
 * Reports which code was hit rather than the next array, so the caller can build
 * it from current state. A component that hands back `[...value, code]` forces
 * every caller to apply a list computed one render ago.
 */
function OptionCheckboxes({ label, listCode, value, onToggle }: { label: string; listCode: string; value: string[]; onToggle: (code: string) => void }) {
  const { localizedName } = useI18n();
  const items = useOptionItems(listCode);
  return (
    <Field label={label}>
      <div className="flex flex-wrap gap-x-4 gap-y-2">
        {(items.data ?? []).map((item) => (
          <label key={item.code} className="flex items-center gap-2 text-small text-foreground">
            <Checkbox checked={value.includes(item.code)} onCheckedChange={() => onToggle(item.code)} />
            {localizedName(item)}
          </label>
        ))}
      </div>
    </Field>
  );
}

function GeoSelect({ label, value, options, disabled, onChange }: { label: string; value: string; options: GeoNode[]; disabled?: boolean; onChange: (v: string) => void }) {
  // Geo names are reference *data*, not UI copy: the Hausa label lives in the
  // database (`name_ha`) and is editable without a redeploy (W-SYS-012). The active
  // locale decides which one a mobilizer reads (W-NFR-005).
  const { localizedName } = useI18n();
  return (
    <Field label={label} htmlFor={`geo-${label}`}>
      <Select value={value || undefined} disabled={disabled} onValueChange={onChange}>
        <SelectTrigger id={`geo-${label}`}>
          <SelectValue placeholder="Select…" />
        </SelectTrigger>
        <SelectContent>
          {options.map((o) => (
            <SelectItem key={o.id} value={o.id}>
              {localizedName(o)}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </Field>
  );
}

export function MapCommunityDialog({ projectId, open, onOpenChange }: { projectId: string; open: boolean; onOpenChange: (open: boolean) => void }) {
  const queryClient = useQueryClient();
  const [form, setForm] = useState<CommunityInput>({ state: "", lga: "", ward: "", settlement_name: "", volunteer_count: 0 });
  const [error, setError] = useState<string | null>(null);

  const allStates = useQuery({ queryKey: queryKeys.states, queryFn: async () => (await listStates()).data ?? [] });
  const project = useQuery(projectQueryOptions(projectId));
  const lgas = useQuery({ queryKey: ["refdata", "lgas", form.state], queryFn: async () => (await listLgas(form.state)).data ?? [], enabled: !!form.state });
  const wards = useQuery({ queryKey: ["refdata", "wards", form.lga], queryFn: async () => (await listWards(form.lga)).data ?? [], enabled: !!form.lga });

  /* Only the states this project covers (W-SYS-023). The server refuses the rest
     anyway, so this is not the enforcement — it is not offering somebody a choice
     that is going to be rejected after they have filled in the whole form. Falls
     back to the full list while the project is still loading, which is the one
     moment the constraint is unknown rather than absent. */
  const covered = project.data?.states;
  const states = {
    ...allStates,
    data: covered ? (allStates.data ?? []).filter((s) => covered.some((c) => c.id === s.id)) : allStates.data,
  };

  /* Accessibility, security, road access and transport are all coded answers — the
     mob04 document pins the same codes in its `enum` — so each is read from its
     option list rather than copied here. A hardcoded list in the web form is how
     the two drift, and only the mobile side has a test that would notice. An
     unseeded instance renders no choices, which is honest: all four are optional in
     web CRUD, and Reference Data → Option Lists is where it gets fixed. */

  const close = () => {
    setForm({ state: "", lga: "", ward: "", settlement_name: "", volunteer_count: 0 });
    setError(null);
    onOpenChange(false);
  };

  /**
   * Every field edit goes through here so it can retract a stale server error.
   *
   * An error is a verdict on the values as they were when the form was sent, and
   * it used to survive every subsequent change: it *replaced* the dialog footer and
   * was cleared only by `close()`, so a user who tripped it once was left with a
   * filled-in form, no "Map community" button, and no way back — the button was
   * reported as simply not working.
   */
  const update = (patch: Partial<CommunityInput>) => {
    setError(null);
    setForm((f) => ({ ...f, ...patch }));
  };

  /* road_accessibility and transport_means are not columns — they live in the
     `profile` blob the mobile materializer fills, so both capture paths write the
     same place. `CommunityService` normalizes on the way in, which is why this
     form can send a plain code and a plain array. */
  const profile = (form.profile ?? {}) as { road_accessibility?: string; transport_means?: string[] };

  /* Derived from `f`, not from the `profile` above, for the same reason `update`
     is: transport is a checkbox group, so two boxes ticked in one render window
     is the *ordinary* interaction here, not an edge case — reading the render-time
     array would compute both next-states from the same stale list and silently
     drop the first tick. */
  const patchProfile = (next: (current: Record<string, unknown>) => Record<string, unknown>) => {
    setError(null);
    setForm((f) => ({ ...f, profile: next((f.profile ?? {}) as Record<string, unknown>) }));
  };

  const toggleTransport = (code: string) =>
    patchProfile((current) => {
      const means = (current.transport_means ?? []) as string[];
      return { ...current, transport_means: means.includes(code) ? means.filter((c) => c !== code) : [...means, code] };
    });

  const save = useMutation({
    mutationFn: () => createCommunity(projectId, form),
    onSuccess: (res) => {
      if (res.status) {
        toast.success("Community mapped");
        queryClient.invalidateQueries({ queryKey: queryKeys.communities(projectId) });
        close();
      } else {
        // A duplicate (same state, LGA, ward and name) is refused outright since
        // phase 52, so it is an ordinary error with the server's explanation.
        setError(res.message);
      }
    },
    // `api()` resolves for any HTTP response, but a fetch that never got one (offline,
    // DNS, CSP) rejects straight through it. Without this the mutation failed in
    // silence and the button looked dead — the same symptom as the latch above, from a
    // completely different cause, which is what made the original report ambiguous.
    onError: () => setError("Couldn't reach the server. Check your connection and try again."),
  });

  const useMyLocation = () => {
    navigator.geolocation?.getCurrentPosition((pos) =>
      setForm((f) => ({ ...f, geo_latitude: pos.coords.latitude, geo_longitude: pos.coords.longitude, geo_accuracy_m: pos.coords.accuracy })),
    );
  };

  return (
    <Dialog open={open} onOpenChange={(o) => (o ? onOpenChange(true) : close())}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Map community</DialogTitle>
        </DialogHeader>
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            setError(null);
            save.mutate();
          }}
        >
          {/* `update` wraps `setForm(f => …)` rather than `setForm({...form, …})`: two
              changes landing before React re-renders (select a ward, immediately type
              the settlement name) both read the same stale `form`, and the second
              silently drops the first. Found by the e2e suite in phase 25 — the ward
              was lost while the trigger still displayed it, leaving the user with a
              filled-in form and a disabled button. */}
          <GeoSelect label="State" value={form.state} options={states.data ?? []} onChange={(v) => update({ state: v, lga: "", ward: "" })} />
          {covered && covered.length > 0 ? (
            <p className="-mt-2 text-caption text-muted-foreground">
              This project covers {covered.map((s) => s.name).join(", ")}.
            </p>
          ) : null}
          {/* Keyed on the parent: choosing a different state must visibly clear the
              child, and a Radix Select given `undefined` falls back to uncontrolled,
              which would otherwise keep showing the old LGA/ward. */}
          <GeoSelect
            key={`lga-${form.state}`}
            label="LGA"
            value={form.lga}
            options={lgas.data ?? []}
            disabled={!form.state}
            onChange={(v) => update({ lga: v, ward: "" })}
          />
          <GeoSelect key={`ward-${form.lga}`} label="Ward" value={form.ward} options={wards.data ?? []} disabled={!form.lga} onChange={(v) => update({ ward: v })} />
          {/* A ward is required to submit, so an LGA with none seeded leaves the primary
              button permanently disabled with nothing on screen to explain it. Wards
              arrive by CSV import rather than with the geo seed, so this is the normal
              state of a fresh instance, not an edge case. */}
          {form.lga && wards.isSuccess && (wards.data?.length ?? 0) === 0 ? (
            <p className="text-caption text-muted-foreground">
              This LGA has no wards yet, so a community cannot be mapped under it. Add them under Reference Data → Geography (or import them), then come back.
            </p>
          ) : null}
          {/* "Community name", not "Settlement name": this is the community's own name
              — what `Community.__str__` returns and what the duplicate check keys on
              with the ward. The settlement is a separate, optional link into registered
              geography. Property and column unchanged; only the word people read. */}
          <Field label="Community name" htmlFor="c-settlement">
            <Input id="c-settlement" required value={form.settlement_name} onChange={(e) => update({ settlement_name: e.target.value })} />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Estimated population" htmlFor="c-pop">
              {/* Controlled: uncontrolled, `close()`'s reset left the old number on screen
                  while the state behind it was empty. */}
              <NumberInput id="c-pop" value={form.estimated_population} onValueChange={(v) => update({ estimated_population: v })} />
            </Field>
            {/* Was a free-text box until the mob04 document coded the field: a
                worker typing "Hard to reach", "hard-to-reach" and "HTR" produced
                three answers a dashboard reads as three different communities. */}
            <OptionSelect
              label="Accessibility"
              id="c-acc"
              listCode="accessibility_status"
              value={form.accessibility_status}
              onChange={(v) => update({ accessibility_status: v })}
            />
          </div>
          <OptionSelect
            label="Security situation"
            id="c-sec"
            listCode="security_situation"
            value={form.security_situation}
            onChange={(v) => update({ security_situation: v })}
          />
          {/* mob04 v2: whether the community is reachable by road at all. v1's five
              codes described *how*, and still label every answer captured under it. */}
          <OptionSelect
            label="Road accessibility"
            id="c-road"
            listCode="yes_no"
            value={profile.road_accessibility}
            onChange={(v) => patchProfile((current) => ({ ...current, road_accessibility: v }))}
          />
          <OptionCheckboxes
            label="Means of transport"
            listCode="transport_type"
            value={profile.transport_means ?? []}
            onToggle={toggleTransport}
          />
          <div className="flex items-center gap-2 text-caption text-muted-foreground">
            <Button type="button" variant="link" size="sm" onClick={useMyLocation} className="h-auto px-0">
              Use my location
            </Button>
            {form.geo_latitude != null ? (
              <span className="tabular-nums">
                {form.geo_latitude.toFixed(4)}, {form.geo_longitude?.toFixed(4)} (±{Math.round(form.geo_accuracy_m ?? 0)}m)
              </span>
            ) : (
              <span>No GPS captured</span>
            )}
          </div>

          {error ? <p role="alert" className="rounded-md border border-destructive/20 bg-destructive/10 px-3 py-2 text-small text-destructive">{error}</p> : null}
          <DialogFooter>
            <Button type="button" variant="secondary" onClick={close}>
              Cancel
            </Button>
            <Button type="submit" disabled={save.isPending || !form.ward || !form.settlement_name}>
              {save.isPending ? <Spinner /> : "Map community"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
