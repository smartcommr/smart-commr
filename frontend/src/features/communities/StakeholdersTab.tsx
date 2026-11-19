import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Trash2, Users } from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router-dom";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { DataTable, type Column } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { Tabs } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { SearchFilterBar } from "@/components/ui/search-filter-bar";
import { useAuth } from "@/features/auth/context";
import { ExportMenu } from "@/features/projects/ExportMenu";
import { useI18n } from "@/lib/i18n";
import { queryKeys } from "@/lib/query-keys";

import {
  createStakeholder,
  deleteStakeholder,
  downloadStakeholderReport,
  listStakeholders,
  updateStakeholder,
  type Stakeholder,
  type StakeholderInput,
} from "@/features/stakeholders/api";
import { useOptionItems, useOptionLabels, choicesOf } from "@/features/refdata/useOptionItems";
import { QUADRANTS, REASON_PROMPTS } from "@/features/stakeholders/constants";
import { NG_PHONE_LENGTH, toPhoneDigits } from "@/lib/phone";

const QUADRANT_FILTERS = [{ key: "", label: "All" }, ...QUADRANTS.map((q) => ({ key: q.key, label: q.label }))];

export function StakeholdersTab() {
  const { communityId = "" } = useParams();
  const { hasPermission } = useAuth();
  const canEdit = hasPermission("edit_community_mapping");
  const [quadrant, setQuadrant] = useState("");
  const [editing, setEditing] = useState<Stakeholder | null>(null);
  const [creating, setCreating] = useState(false);
  const [downloading, setDownloading] = useState(false);

  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const filters = { ...(quadrant ? { quadrant } : {}), ...(search ? { search } : {}) };
  const query = useQuery({
    queryKey: [...queryKeys.stakeholders(communityId, quadrant), search],
    queryFn: async () => (await listStakeholders(communityId, filters)).data ?? [],
    placeholderData: keepPreviousData,
  });
  const rows = query.data ?? [];

  const remove = useMutation({
    mutationFn: (id: string) => deleteStakeholder(communityId, id),
    onSuccess: (res) => {
      if (res.status) {
        toast.success("Stakeholder removed");
        invalidate(queryClient, communityId);
      } else {
        toast.error(res.message);
      }
    },
  });

  const levelLabels = useOptionLabels(["influence_level"]).data?.influence_level ?? {};

  const columns: Column<Stakeholder>[] = [
    { key: "name", header: "Name", render: (s) => <span className="font-medium text-foreground">{s.name}</span> },
    { key: "role_in_community", header: "Role", render: (s) => s.role_in_community || s.title_designation || "—" },
    // Labelled from refdata, and from the map that *includes retired items*: a
    // stakeholder captured against an option since retired must still read as its
    // label rather than as a raw code.
    { key: "influence_level", header: "Influence", render: (s) => levelLabels[s.influence_level] ?? s.influence_level },
    { key: "interest_level", header: "Interest", render: (s) => levelLabels[s.interest_level] ?? s.interest_level },
    { key: "quadrant", header: "Quadrant", render: (s) => <Badge variant="outline">{s.quadrant_label}</Badge> },
    {
      key: "actions",
      header: "",
      className: "text-right",
      render: (s) =>
        canEdit ? (
          <div className="flex justify-end gap-1">
            <Button size="sm" variant="ghost" onClick={(e) => { e.stopPropagation(); setEditing(s); }}>Edit</Button>
            <Button size="sm" variant="ghost" onClick={(e) => { e.stopPropagation(); remove.mutate(s.id); }} aria-label="Remove">
              <Trash2 className="h-4 w-4 text-destructive" />
            </Button>
          </div>
        ) : null,
    },
  ];

  const exportReport = async () => {
    setDownloading(true);
    try {
      await downloadStakeholderReport(communityId);
    } catch {
      toast.error("Export failed");
    } finally {
      setDownloading(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Tabs tabs={QUADRANT_FILTERS} active={quadrant} onChange={setQuadrant} />
        <div className="flex gap-2">
          <ExportMenu resource="stakeholders" filters={{ community: communityId }} />
          <Button variant="secondary" onClick={exportReport} disabled={downloading || rows.length === 0}>
            <Download className="h-4 w-4" /> {downloading ? "Preparing…" : "Analysis PDF"}
          </Button>
          {canEdit ? <Button onClick={() => setCreating(true)}>Add stakeholder</Button> : null}
        </div>
      </div>

      <SearchFilterBar values={search ? { search } : {}} onChange={(patch) => setSearch(patch.search ?? "")} onClear={() => setSearch("")} placeholder="Search stakeholders…" />

      <DataTable
        columns={columns}
        rows={rows}
        loading={query.isLoading}
        error={query.isError ? "We couldn't load stakeholders." : null}
        onRetry={() => query.refetch()}
        emptyState={
          <EmptyState
            icon={Users}
            title="No stakeholders mapped"
            description="Add stakeholders here, or approve mobile-captured ones in the review queue — each is plotted on the Influence–Interest matrix."
            action={canEdit ? <Button onClick={() => setCreating(true)}>Add stakeholder</Button> : undefined}
          />
        }
      />

      {(creating || editing) && (
        <StakeholderSheet
          communityId={communityId}
          stakeholder={editing}
          onClose={() => {
            setCreating(false);
            setEditing(null);
          }}
        />
      )}
    </div>
  );
}

function invalidate(queryClient: ReturnType<typeof useQueryClient>, communityId: string) {
  queryClient.invalidateQueries({ queryKey: ["communities", communityId, "stakeholders"] });
  queryClient.invalidateQueries({ queryKey: queryKeys.stakeholderMatrix(communityId) });
}

const EMPTY: StakeholderInput = { name: "", influence_level: "high", interest_level: "high", engagement_strategy: [] };

function StakeholderSheet({ communityId, stakeholder, onClose }: { communityId: string; stakeholder: Stakeholder | null; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [form, setForm] = useState<StakeholderInput>(
    stakeholder
      ? {
          name: stakeholder.name,
          sex: stakeholder.sex,
          age_category: stakeholder.age_category,
          title_designation: stakeholder.title_designation,
          role_in_community: stakeholder.role_in_community,
          contact: stakeholder.contact,
          is_primary: stakeholder.is_primary,
          is_secondary: stakeholder.is_secondary,
          is_key: stakeholder.is_key,
          influence_level: stakeholder.influence_level,
          interest_level: stakeholder.interest_level,
          reason: stakeholder.reason,
          engagement_strategy: stakeholder.engagement_strategy,
          notes: stakeholder.notes,
        }
      : EMPTY,
  );
  const [error, setError] = useState<string | null>(null);
  const patch = (p: Partial<StakeholderInput>) => setForm((f) => ({ ...f, ...p }));

  const quadrantKey = deriveQuadrant(form.influence_level, form.interest_level);
  const reasonPrompt = REASON_PROMPTS[quadrantKey] ?? "Reason";
  // Read from reference data, so a strategy an admin adds is offered here without a
  // release — and the retired legacy spellings (`awareness`, `media`) are not.
  const engagementStrategies = choicesOf(useOptionItems("engagement_strategy").data);

  const save = useMutation({
    mutationFn: () => (stakeholder ? updateStakeholder(communityId, stakeholder.id, form) : createStakeholder(communityId, form)),
    onSuccess: (res) => {
      if (res.status) {
        toast.success(stakeholder ? "Stakeholder updated" : "Stakeholder added");
        invalidate(queryClient, communityId);
        onClose();
      } else {
        setError(res.message);
      }
    },
  });

  return (
    <Sheet open onOpenChange={(o) => (!o ? onClose() : undefined)}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-lg">
        <h2 className="text-h3 text-foreground">{stakeholder ? "Edit stakeholder" : "Add stakeholder"}</h2>
        <form
          className="mt-4 space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            setError(null);
            save.mutate();
          }}
        >
          <Field label="Name" htmlFor="sh-name"><Input id="sh-name" required value={form.name} onChange={(e) => patch({ name: e.target.value })} /></Field>
          <div className="grid grid-cols-2 gap-3">
            <OptionListSelect label="Sex" listCode="sex" value={form.sex} onChange={(v) => patch({ sex: v })} />
            <OptionListSelect label="Age category" listCode="age_category" value={form.age_category} onChange={(v) => patch({ age_category: v })} />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Title / designation" htmlFor="sh-title"><Input id="sh-title" value={form.title_designation ?? ""} onChange={(e) => patch({ title_designation: e.target.value })} /></Field>
            <Field label="Role in community" htmlFor="sh-role"><Input id="sh-role" value={form.role_in_community ?? ""} onChange={(e) => patch({ role_in_community: e.target.value })} /></Field>
          </div>
          {/* A phone number, and now typed like one. The rendering contract has
              always declared this field `type="phone", keyboard="phone"` — the
              handset shows a keypad — while the web offered a free text box and
              nothing validated either. Every value on the instance is a bare
              11-digit number; the SRD's "optional email" clause described
              something no surface ever offered and was dropped on 2026-08-21. */}
          <Field label="Contact (phone)" htmlFor="sh-contact" hint="11 digits, optional">
            <Input
              id="sh-contact"
              inputMode="numeric"
              autoComplete="tel"
              maxLength={NG_PHONE_LENGTH}
              value={form.contact ?? ""}
              onChange={(e) => patch({ contact: toPhoneDigits(e.target.value) })}
            />
          </Field>

          <div className="flex flex-wrap gap-4">
            <label className="flex items-center gap-2 text-small"><Checkbox checked={form.is_primary} onCheckedChange={(v) => patch({ is_primary: !!v })} /> Primary</label>
            <label className="flex items-center gap-2 text-small"><Checkbox checked={form.is_secondary} onCheckedChange={(v) => patch({ is_secondary: !!v })} /> Secondary</label>
            <label className="flex items-center gap-2 text-small"><Checkbox checked={form.is_key} onCheckedChange={(v) => patch({ is_key: !!v })} /> Key</label>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <OptionListSelect label="Influence" listCode="influence_level" value={form.influence_level} onChange={(v) => patch({ influence_level: v })} />
            <OptionListSelect label="Interest" listCode="interest_level" value={form.interest_level} onChange={(v) => patch({ interest_level: v })} />
          </div>
          <p className="text-caption text-muted-foreground">
            Quadrant: <span className="font-medium text-foreground">{QUADRANTS.find((q) => q.key === quadrantKey)?.label}</span> (derived)
          </p>

          <Field label={reasonPrompt} htmlFor="sh-reason"><Textarea id="sh-reason" value={form.reason ?? ""} onChange={(e) => patch({ reason: e.target.value })} /></Field>

          <div>
            <div className="mb-1.5 text-small font-medium text-foreground">Engagement strategy</div>
            <div className="grid grid-cols-2 gap-2">
              {engagementStrategies.map((o) => {
                const selected = (form.engagement_strategy ?? []).includes(o.value);
                return (
                  <label key={o.value} className="flex items-center gap-2 text-small text-foreground">
                    <Checkbox
                      checked={selected}
                      onCheckedChange={() =>
                        patch({ engagement_strategy: selected ? (form.engagement_strategy ?? []).filter((c) => c !== o.value) : [...(form.engagement_strategy ?? []), o.value] })
                      }
                    />
                    {o.label}
                  </label>
                );
              })}
            </div>
          </div>

          <Field label="Notes" htmlFor="sh-notes"><Textarea id="sh-notes" value={form.notes ?? ""} onChange={(e) => patch({ notes: e.target.value })} /></Field>

          {error ? <p role="alert" className="rounded-md border border-destructive/20 bg-destructive/10 px-3 py-2 text-small text-destructive">{error}</p> : null}
          <div className="flex justify-end gap-2 pb-4">
            <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
            <Button type="submit" disabled={save.isPending || !form.name.trim()}>{save.isPending ? <Spinner /> : stakeholder ? "Save changes" : "Add stakeholder"}</Button>
          </div>
        </form>
      </SheetContent>
    </Sheet>
  );
}

function deriveQuadrant(influence: string, interest: string): string {
  if (influence === "high" && interest === "high") return "q1_key_players";
  if (influence === "high" && interest === "low") return "q2_keep_satisfied";
  if (influence === "low" && interest === "high") return "q3_keep_informed";
  return "q4_monitor";
}

/**
 * A coded answer whose vocabulary is reference data, not a constant in this repo.
 *
 * Age category used to be a hardcoded list here mirroring `mobilization/enums.py`
 * — a third spelling of a vocabulary that already existed twice, and the one the
 * form on a handset never used. The three drifted, and the handset's `65_plus_years`
 * met a column built for this file's `65+`: an approval that 500'd instead of
 * landing (W-SYS-013 — a submission stores the item code).
 *
 * Stores the item `code`; labels come from the list, so Hausa is read where it is
 * seeded (W-NFR-005) and an age band an admin adds shows up without a release.
 */
function OptionListSelect({ label, listCode, value, onChange }: { label: string; listCode: string; value?: string; onChange: (v: string) => void }) {
  const { localizedName } = useI18n();
  // Shares `queryKeys.optionLists` with every other caller, so this is the same one
  // request the page already makes; `select` narrows the cached entry.
  const items = useOptionItems(listCode);
  return (
    <Field label={label} htmlFor={`sh-sel-${label}`}>
      <Select value={value || undefined} onValueChange={onChange}>
        <SelectTrigger id={`sh-sel-${label}`}>
          <SelectValue placeholder="Select…" />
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

